import frappe
from frappe.utils import cint
from dinext_booking.core import actor, command

from dinext_booking import waitlist
from dinext_booking.catalog import resource_label
from dinext_booking.i18n import _
from dinext_booking.policies import location_timezone
from dinext_booking.core import iso

@frappe.whitelist(methods=["POST"])
def join(location: str, starts_at: str, ends_at: str, request_id: str, resource=None, resource_type=None):
    who = actor()
    return command("join_waitlist", who, request_id, [location, starts_at, ends_at, resource, resource_type],
                   lambda: waitlist.join(who, location, starts_at, ends_at, resource, resource_type))

@frappe.whitelist(methods=["POST"])
def respond(entry: str, accept: int, request_id: str):
    who = actor()
    return command("respond_waitlist", who, request_id, [entry, accept],
                   lambda: waitlist.respond(who, entry, bool(cint(accept))))

@frappe.whitelist(methods=["GET"])
def list_my():
    who = actor()
    records = frappe.get_all("DN Waitlist Entry", filters={"beneficiary": who}, fields=[
        "name", "booking_location", "resource", "offered_resource", "status", "starts_at", "ends_at",
        "offered_start", "offer_until", "booking",
    ], order_by="creation desc", limit=100)
    from dinext_booking.access import Access
    access = Access(who)
    visible = []
    for record in records:
        resource = record.offered_resource or record.resource
        doc = frappe.get_cached_doc("DN Resource", resource) if resource else None
        if not access.can("View", doc.booking_location if doc else record.booking_location, doc):
            continue
        visible.append({"id": record.name, "location": record.booking_location, "resource": resource,
                        "label": resource_label(resource, doc.display_name) if doc else _(
                            record.booking_location, context="Dinext Booking location"),
                        "timezone": location_timezone(record.booking_location, ancestors=access.ancestors(record.booking_location)),
                        "status": record.status, "starts_at": iso(record.offered_start or record.starts_at),
                        "ends_at": iso(record.ends_at), "offer_until": iso(record.offer_until), "booking": record.booking})
    return visible
