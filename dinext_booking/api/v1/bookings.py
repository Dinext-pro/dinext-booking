import frappe
from dinext_booking.i18n import _
from frappe.utils import cint

from dinext_booking import attendance, reservations
from dinext_booking.access import Access
from dinext_booking.core import actor, command, fail, from_input, iso, json_value, now
from dinext_booking.reservations import version_items


def _view(user, booking, items):
    scope = Access(user)
    organizer = booking.organizer == user
    def visible(i):
        resource = frappe.get_doc("DN Resource", i.resource)
        return (organizer or i.beneficiary == user or scope.can("Manage Bookings", i.booking_location, resource)) and (
            scope.can("View", i.booking_location, resource) or i.beneficiary == user and i.status in ("Issued", "Overdue")
        )
    version_id = booking.active_version or booking.proposed_version
    version = frappe.get_doc("DN Booking Version", version_id) if version_id else None
    can_extend = bool(organizer and booking.active_version and not booking.proposed_version and version
                      and version.starts_at > now() and items and
                      all(i.status == "Confirmed" and json_value(i.policy_snapshot).get("allow_extend") for i in items))
    return {"booking": booking.name, "status": booking.status, "series": booking.series,
            "own": organizer, "has_move": bool(booking.active_version and booking.proposed_version),
            "can_extend": can_extend,
            "starts_at": iso(version.starts_at) if version else None, "ends_at": iso(version.ends_at) if version else None,
            "timezone": version.timezone if version else None, "participant_count": version.participant_count if version else 0,
            "purpose": version.purpose if version and organizer else None,
            "event": booking.event if booking.event and frappe.has_permission("Event", "read", doc=booking.event) else None,
            "items": [{"id": i.name, "resource": i.resource, "status": i.status, "mine": i.beneficiary == user,
                       "starts_at": iso(i.starts_at), "ends_at": iso(i.ends_at),
                       "location": i.booking_location,
                       "beneficiary": i.beneficiary if organizer else None,
                       "destination": i.destination if organizer else None,
                       "label": frappe.db.get_value("DN Resource", i.resource, "display_name")}
                      for i in items if visible(i)]}


@frappe.whitelist(methods=["GET"])
def get(booking: str):
    who = actor()
    doc, items, _ = reservations.require_booking(who, booking)
    result = _view(who, doc, items)
    if not result["items"] and items:
        frappe.throw(_("You no longer have access to this booking."), frappe.PermissionError)
    return result


@frappe.whitelist(methods=["GET"])
def list_my(offset: int = 0, limit: int = 50):
    who = actor()
    limit = max(1, min(limit, 100))
    owned = frappe.get_all("DN Booking", filters={"organizer": who}, fields=[
        "name", "organizer", "status", "series", "event", "active_version", "proposed_version",
    ], order_by="modified desc", limit=limit + offset)
    seen = {b.name for b in owned}
    received = frappe.get_all("DN Booking Item", filters={"beneficiary": who}, pluck="booking",
                              distinct=True, limit=limit + offset)
    for name in received:
        if name not in seen:
            owned.append(frappe.get_doc("DN Booking", name))
    projected = [_view(who, b, version_items(b.active_version or b.proposed_version)) for b in owned]
    visible = [item for item in projected if item["items"]]
    visible.sort(key=lambda item: item["starts_at"] or "", reverse=True)
    return visible[offset:offset + limit]


@frappe.whitelist(methods=["POST"])
def preview(data):
    who = actor()
    parsed = reservations.normalized(data, who)
    items, groups = reservations.prepare(who, [parsed], lock=False)
    return {"approval_required": bool(groups[0]), "items": [
        {"resource": i["resource"], "starts_at": iso(i["starts_at"]), "ends_at": iso(i["ends_at"])}
        for i in items
    ]}


@frappe.whitelist(methods=["POST"])
def create(data, request_id: str):
    return reservations.create(data, request_id)


@frappe.whitelist(methods=["POST"])
def reschedule(booking: str, data, request_id: str):
    return reservations.move(booking, data, request_id)


@frappe.whitelist(methods=["POST"])
def withdraw_move(booking: str, request_id: str):
    who = actor()
    return command("withdraw_move", who, request_id, booking, lambda: reservations.withdraw_move(who, booking))


@frappe.whitelist(methods=["POST"])
def extend(booking: str, ends_at: str, request_id: str):
    who = actor()
    doc, items, _ = reservations.require_booking(who, booking, mutate=True)
    if not doc.active_version:
        fail("BOOKING_STATE", _("Only a confirmed booking can be extended."))
    version = frappe.get_doc("DN Booking Version", doc.active_version)
    end = from_input(ends_at, version.timezone)
    if end <= version.ends_at or any(not json_value(i.policy_snapshot).get("allow_extend") for i in items):
        fail("EXTEND_DISABLED", _("This booking cannot be extended to the selected time."))
    difference = end - version.ends_at
    return reservations.move(booking, {
        "starts_at": iso(version.starts_at), "ends_at": iso(end), "timezone": version.timezone,
        "purpose": version.purpose, "project": doc.project, "participant_count": version.participant_count,
        "items": [{"resource": i.resource, "beneficiary": i.beneficiary, "destination": i.destination,
                   "starts_at": iso(i.starts_at), "ends_at": iso(i.ends_at + difference)}
                  for i in items if i.status not in reservations.TERMINAL],
    }, request_id)


@frappe.whitelist(methods=["POST"])
def cancel(booking: str, request_id: str, items=None, keep_event: int = 0):
    who = actor()
    selected = json_value(items, expected=list) if items is not None else None
    return command("cancel", who, request_id, [booking, selected, bool(cint(keep_event))],
                   lambda: reservations.cancel_booking(who, booking, selected=selected,
                                                       keep_event=bool(cint(keep_event))))


@frappe.whitelist(methods=["POST"])
def check_in(item: str, request_id: str, qr_token: str | None = None):
    who = actor()
    return command("check_in", who, request_id, [item, qr_token], lambda: attendance.check_in(item, who, qr_token))


@frappe.whitelist(methods=["POST"])
def check_out(item: str, request_id: str):
    who = actor()
    return command("check_out", who, request_id, item, lambda: attendance.check_out(item, who))


@frappe.whitelist(methods=["GET"])
def get_qr(qr_token: str):
    return attendance.qr_lookup(actor(), qr_token)
