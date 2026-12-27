import frappe
from dinext_booking.i18n import _
from frappe.utils import cint

from dinext_booking import attendance, extensions, reservations
from dinext_booking.access import Access
from dinext_booking.catalog import resource_label
from dinext_booking.core import actor, command, iso, json_value
from dinext_booking.integrations import projects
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
    pending_extension = False
    if organizer and booking.active_version and booking.proposed_version:
        proposal_request = frappe.db.get_value("DN Booking Version", booking.proposed_version, "request")
        pending_extension = frappe.db.get_value("DN Booking Request", proposal_request, "operation") == "Extend"
    return {"booking": booking.name, "status": booking.status, "series": booking.series,
            "own": organizer, "has_move": bool(booking.active_version and booking.proposed_version),
            "pending_extension": pending_extension,
            "can_extend": organizer and extensions.permitted(booking, items),
            "starts_at": iso(version.starts_at) if version else None,
            "ends_at": iso(extensions.effective_end(version)) if version else None,
            "timezone": version.timezone if version else None, "participant_count": version.participant_count if version else 0,
            "purpose": version.purpose if version and organizer else None,
            "event": booking.event if booking.event and frappe.has_permission("Event", "read", doc=booking.event) else None,
            "project": booking.project if (booking.project and projects.enabled() and
                                           projects.can_read("Project", booking.project, user)) else None,
            "items": [{"id": i.name, "resource": i.resource, "status": i.status, "mine": i.beneficiary == user,
                       "starts_at": iso(i.starts_at), "ends_at": iso(i.ends_at),
                       "location": i.booking_location,
                       "beneficiary": i.beneficiary if organizer else None,
                       "destination": i.destination if organizer else None,
                       "label": resource_label(i.resource, frappe.get_cached_value("DN Resource", i.resource, "display_name")),
                       **(attendance.available_actions(i) if i.beneficiary == user else {})}
                      for i in items if visible(i)]}


@frappe.whitelist(methods=["GET"])
def get(booking: str):
    who = actor()
    doc, items, _is_manager = reservations.require_booking(who, booking)
    result = _view(who, doc, items)
    if not result["items"] and items:
        frappe.throw(_("You no longer have access to this booking."), frappe.PermissionError)
    return result


@frappe.whitelist(methods=["GET"])
def list_my(offset: int = 0, limit: int = 50):
    who = actor()
    limit = max(1, min(limit, 100))
    owned = frappe.get_all("DN Booking", filters={"organizer": who}, fields=[
        "name", "organizer", "status", "series", "event", "project", "active_version", "proposed_version",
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
    return extensions.extend(actor(), booking, ends_at, request_id)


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
