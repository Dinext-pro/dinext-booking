"""Schedule in-transaction delivery records and dispatch after commit."""

from datetime import timedelta
from functools import partial

import frappe
from dinext_common.email_localization import email_language, jinja_email_translator
from dinext_booking.i18n import CONTEXT, _
from frappe.translate import get_user_lang
from frappe.utils import escape_html, get_url
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from .core import change, digest, insert, json_value, now, row, settings, stable_json

EVENT_TEXT = {
    "Confirmed": "Your booking was confirmed.",
    "Rescheduled": "Your booking was moved.",
    "Extended": "Your booking was extended.",
    "Cancelled": "Your booking was cancelled.",
    "Rejected": "Your booking request was rejected.",
    "Expired": "Your booking hold expired.",
    "Reminder": "Your reservation starts soon.",
    "No Show": "A reservation was released after the check-in deadline.",
    "Waitlist Offer": "A resource is available for your waiting list request.",
    "Equipment Overdue": "A reserved item is overdue for return.",
    "Location Closed": "A resource in your booking has been closed.",
    "Access Review": "A confirmed booking needs attention after a change in permissions.",
}


def notify(recipients, event, key, *, booking=None, payload=None, due_at=None):
    ready = False
    for user in set(filter(None, recipients)):
        for channel, template in channels(event, user):
            dedupe = digest([key, event, user, channel])
            if frappe.db.exists("DN Booking Outbox", {"dedupe_key": dedupe}):
                continue
            insert("DN Booking Outbox", dedupe_key=dedupe, booking=booking, event=event,
                   recipient=user, channel=channel, status="Pending", next_attempt_at=due_at or now(),
                   payload=stable_json({**(payload or {}), "template": template}))
            ready = True
    if ready and (not due_at or due_at <= now()):
        frappe.db.after_commit.add(partial(_enqueue_drain, frappe.enqueue))


def _enqueue_drain(enqueue):
    try:
        enqueue("dinext_booking.notifications.drain", queue="short")
    except (RedisConnectionError, RedisTimeoutError, frappe.QueueOverloaded) as exc:
        if isinstance(exc, frappe.QueueOverloaded):
            frappe.clear_last_message()
        frappe.logger("dinext_booking").warning("Booking delivery will be retried by the scheduler.")


def channels(event, user):
    account = frappe.get_cached_value("User", user, ["enabled", "user_type"], as_dict=True)
    if not account or not account.enabled:
        return []
    rules = frappe.get_all("DN Booking Notification Rule", filters={"event": event},
                           fields=["channel", "email_template", "enabled"])
    if rules:
        return [(r.channel, r.email_template) for r in rules if r.enabled
                and (r.channel != "Desk" or account.user_type == "System User")
                and (r.channel != "Raven" or settings().enable_raven)]
    return [("Desk", None)] if account.user_type == "System User" else []


def publish(booking, event, key, *, version=None):
    from .reservations import version_items
    b = frappe.get_doc("DN Booking", booking)
    # An event carries no location, user or capacity information to other views.
    frappe.publish_realtime("dinext_booking_availability_changed", {}, after_commit=True)
    version = version or b.active_version or b.proposed_version
    items = version_items(version)
    recipients = {i.beneficiary for i in items} | {b.organizer}
    notify(recipients, event, key, booking=booking)
    if event in ("Confirmed", "Rescheduled") and version:
        for item in items:
            policy = json_value(item.policy_snapshot, expected=dict)
            minutes = policy.get("reminder_minutes",0)
            if minutes and item.starts_at > now():
                notify([item.beneficiary], "Reminder", item.name, booking=booking,
                       payload={"item":item.name,"version":version},
                       due_at=item.starts_at-timedelta(minutes=minutes))


def _send(delivery):
    user = delivery.recipient
    if not frappe.db.get_value("User", user, "enabled"):
        return
    key = EVENT_TEXT.get(delivery.event, "Your booking changed.")
    url = get_url("/booking/my")
    payload = json_value(delivery.payload or "{}", expected=dict)
    if delivery.event == "Reminder":
        item = frappe.db.get_value("DN Booking Item",payload.get("item"),["status","starts_at"],as_dict=True)
        if not item or item.status != "Confirmed" or item.starts_at <= now():
            return
    if delivery.channel == "Email":
        _send_email(delivery, payload.get("template"), user, key, url)
        return

    text = _(key, lang=get_user_lang(user))
    if delivery.channel == "Desk":
        insert("Notification Log", subject=text, for_user=user, type="Alert", email_content=escape_html(text))
    elif delivery.channel == "Raven":
        config = settings()
        if not config.raven_bot or "raven" not in frappe.get_installed_apps():
            raise RuntimeError("Raven Bot delivery is unavailable")
        frappe.get_doc("Raven Bot", config.raven_bot).send_direct_message(user, text=escape_html(text))


def _send_email(delivery, template, user, message_key, url):
    with email_language(user) as translate:
        title = translate("Booking update", context=CONTEXT)
        message = translate(message_key, context=CONTEXT)
        if template:
            from frappe.email.doctype.email_template.email_template import get_email_template

            rendered = get_email_template(
                template, {"booking_url": url, "message": message, "recipient": user, "_": jinja_email_translator(translate)}
            )
            title, message = rendered["subject"], rendered["message"]
        frappe.sendmail(recipients=[user], subject=title, message=message, delayed=True,
                        reference_doctype="DN Booking Outbox", reference_name=delivery.name)


def drain():
    config = settings()
    if not config.enabled:
        return
    filters = {
        "status": "Pending", "next_attempt_at": ("<=", now()),
    }
    if not config.enable_raven:
        filters["channel"] = ("!=", "Raven")
    pending = frappe.get_all("DN Booking Outbox", filters=filters, pluck="name",
                             order_by="next_attempt_at asc", limit=config.scheduler_batch)
    for name in pending:
        _deliver(name)


def _deliver(name):
    delivery = row("DN Booking Outbox", name)
    if delivery.status != "Pending" or delivery.next_attempt_at > now():
        return
    if delivery.channel == "Raven" and not settings().enable_raven:
        return
    point = "dn_delivery"
    frappe.db.savepoint(point)
    try:
        _send(delivery)
    except Exception:
        frappe.db.rollback(save_point=point)
        attempts = delivery.attempts + 1
        change("DN Booking Outbox", name, attempts=attempts,
               next_attempt_at=now() + timedelta(minutes=min(60, 2 ** min(attempts, 6))))
        frappe.log_error(title=_("Booking notification could not be sent."))
    else:
        change("DN Booking Outbox", name, status="Sent", sent_at=now())
