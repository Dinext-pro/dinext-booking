"""An Event link owned by Booking, with guarded bidirectional time changes."""

from contextlib import contextmanager

import frappe
from dinext_booking.i18n import _
from frappe.utils import get_system_timezone

from dinext_booking.catalog import capabilities
from dinext_booking.core import as_local, change, fail, from_input, iso, json_value, settings

FLAG = "dinext_booking_event_sync"


@contextmanager
def suppress_event_hooks():
    previous = frappe.flags.get(FLAG)
    frappe.flags[FLAG] = True
    try:
        yield
    finally:
        frappe.flags[FLAG] = previous


def require_event(name, user, permission="write"):
    if not settings().enable_calendar or not frappe.has_permission("Event", permission, doc=name, user=user):
        frappe.throw(_("The requested calendar event is unavailable."), frappe.PermissionError)


def validate_link(name, user):
    require_event(name, user)
    event = frappe.get_doc("Event", name)
    if event.status != "Open" or event.repeat_this_event or event.all_day:
        fail("CALENDAR_MOVE", _("Use the booking to change this calendar event."))
    return event


def event_position(version):
    from dinext_booking.reservations import version_items
    return [frappe.get_cached_doc("DN Resource", item.resource) for item in version_items(version)
            if item.status not in {"Cancelled", "No Show", "Released"} and
            "Calendar" in capabilities(frappe.db.get_value("DN Resource", item.resource, "resource_type"))]


def sync_from_booking(booking, version, user):
    from dinext_booking.extensions import effective_end

    if frappe.flags.get(FLAG) or not settings().enable_calendar:
        return
    b = frappe.get_doc("DN Booking", booking)
    intent = json_value(b.event_intent or "{}", expected=dict)
    if not (b.event or intent.get("create_event")):
        return
    rooms = event_position(version)
    if not rooms:
        fail("CALENDAR_RESOURCE", _("Select a resource configured for calendar events."))
    times = frappe.get_doc("DN Booking Version", version)
    zone = get_system_timezone()
    start = as_local(times.starts_at, zone).replace(tzinfo=None)
    end = as_local(effective_end(times), zone).replace(tzinfo=None)
    if b.event:
        event = validate_link(b.event, user)
    else:
        if not frappe.has_permission("Event", "create", user=user):
            frappe.throw(_("You do not have permission to create a calendar event."), frappe.PermissionError)
        event = frappe.new_doc("Event")
        event.owner = user
        event.subject = intent.get("subject") or _("Resource booking")
        event.event_type = "Private"
        event.event_category = "Meeting"
        for participant in intent.get("participants", []):
            if isinstance(participant, str) and frappe.db.exists("User", {"name": participant, "enabled": 1}):
                event.append("event_participants", {"reference_doctype": "User", "reference_docname": participant,
                                                     "email": participant})
    event.update({"starts_on": start, "ends_on": end,
                  "location": ", ".join(r.display_name for r in rooms), "repeat_this_event": 0})
    with suppress_event_hooks():
        event.save(ignore_permissions=True)
    change("DN Booking", booking, event=event.name)


def reconcile_cancelled_items(booking, current_version, user):
    if not booking.event:
        return
    if event_position(current_version):
        sync_from_booking(booking.name, current_version, user)
    else:
        cancel_event(booking, user, keep_event=True)


def cancel_event(booking, user, *, keep_event=False):
    if not booking.event:
        return
    if not keep_event and not settings().enable_calendar:
        return
    frappe.has_permission("Event", "write", doc=booking.event, user=user, throw=True)
    event = frappe.get_doc("Event", booking.event)
    if keep_event:
        if booking.active_version:
            event.location = json_value(booking.event_intent or "{}", expected=dict).get("original_location")
        change("DN Booking", booking.name, event=None, event_intent=None)
        if not booking.active_version:
            return
    else:
        event.status = "Cancelled"
    with suppress_event_hooks():
        event.save(ignore_permissions=True)


def update_event(doc, method=None):
    if frappe.flags.get(FLAG) or doc.is_new():
        return
    booking = frappe.db.get_value("DN Booking", {"event": doc.name}, "name")
    if not booking:
        return
    config = settings()
    if not config.enabled or not config.enable_calendar:
        return
    before = doc.get_doc_before_save()
    if not before:
        return
    from dinext_booking.reservations import apply, cancel_booking, normalized, require_booking
    from dinext_booking.core import actor, lock_many
    if doc.status == "Cancelled" and before.status != "Cancelled":
        with suppress_event_hooks():
            cancel_booking(actor(), booking, from_event=True)
        return
    if doc.has_value_changed("location") or before.status == "Cancelled" and doc.status != before.status:
        fail("CALENDAR_MOVE", _("Use the booking to change this calendar event."))
    changed = any(doc.has_value_changed(key) for key in ("starts_on", "ends_on", "repeat_this_event", "all_day"))
    if not changed:
        return
    user = actor()
    b, items, _is_manager = require_booking(user, booking, mutate=True, lock=True)
    if not b.active_version or doc.status != "Open" or not doc.ends_on or doc.repeat_this_event or doc.all_day:
        fail("CALENDAR_MOVE", _("Use the booking to change this calendar event."))
    from dinext_booking.extensions import effective_end

    previous = frappe.get_doc("DN Booking Version", b.active_version)
    previous_end = effective_end(previous)
    zone = get_system_timezone()
    start, end = [from_input(doc.get(field), zone) for field in ("starts_on", "ends_on")]
    lock_many("User", {b.organizer, *(i.beneficiary for i in items)})
    data = normalized({
        "starts_at": iso(start), "ends_at": iso(end), "timezone": previous.timezone,
        "purpose": previous.purpose, "project": b.project, "participant_count": previous.participant_count,
        "items": [{"resource": i.resource, "beneficiary": i.beneficiary, "destination": i.destination,
                   "starts_at": iso(start + (i.starts_at - previous.starts_at)),
                   "ends_at": iso(end + (i.ends_at - previous_end))}
                  for i in items if i.status == "Confirmed"],
    }, b.organizer)
    with suppress_event_hooks():
        result = apply(b.organizer, [data], bookings=[booking], series=b.series)
        if result["status"] == "Pending Approval":
            fail("CALENDAR_APPROVAL", _("Open the linked booking to request a move that needs approval."))


def block_event_delete(doc, method=None):
    if frappe.db.exists("DN Booking", {"event": doc.name}):
        frappe.throw(_("Release the linked booking before deleting this event."))


@frappe.whitelist(methods=["GET"])
def event_context(event: str):
    from dinext_booking.core import actor
    user = actor()
    require_event(event, user)
    doc = frappe.get_doc("Event", event)
    return {"event": doc.name, "subject": doc.subject, "starts_at": iso(from_input(doc.starts_on, get_system_timezone())),
            "ends_at": iso(from_input(doc.ends_on, get_system_timezone())) if doc.ends_on else None,
            "booking": frappe.db.get_value("DN Booking", {"event": doc.name}, "name")}
