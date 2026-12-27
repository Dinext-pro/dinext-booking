import frappe
from frappe.utils import cint
from dinext_booking.core import actor, command

from dinext_booking.assignments import close_scope
from dinext_booking.access import Access
from dinext_booking.core import change, row

@frappe.whitelist(methods=["POST"])
def create(location: str, starts_at: str, ends_at: str, reason: str, request_id: str, resource=None, emergency: int = 0):
    who = actor()
    return command("close_scope", who, request_id, [location, starts_at, ends_at, reason, resource, emergency],
                   lambda: close_scope(who, location, resource, starts_at, ends_at, reason, bool(cint(emergency))))

@frappe.whitelist(methods=["POST"])
def reopen(closure: str, request_id: str):
    who = actor()
    def perform():
        doc = row("DN Closure", closure)
        resource = row("DN Resource", doc.resource) if doc.resource else None
        Access(who).require("Manage Resources", doc.booking_location, resource)
        change("DN Closure", closure, enabled=0)
        return {"closure": closure, "enabled": False}
    return command("reopen", who, request_id, closure, perform)
