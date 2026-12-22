import frappe
from frappe.utils import cint
from dinext_booking.core import actor, command

from dinext_booking import waitlist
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
        "name", "booking_location", "resource", "offered_resource", "status", "starts_at", "ends_at", "offer_until", "booking",
    ], order_by="creation desc", limit=100)
    from dinext_booking.access import Access
    access = Access(who)
    return [{"id": r.name, "location": r.booking_location, "resource": r.offered_resource or r.resource,
             "status": r.status, "starts_at": iso(r.starts_at), "ends_at": iso(r.ends_at),
             "offer_until": iso(r.offer_until), "booking": r.booking} for r in records if access.can("View", r.booking_location)]
