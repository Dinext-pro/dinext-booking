import frappe
from dinext_booking.i18n import _

from dinext_booking.access import Access
from dinext_booking.core import actor, iso, now
from dinext_booking.reporting import operations, utilization


@frappe.whitelist(methods=["GET"])
def summary(location: str, from_date: str, to_date: str, resource_type: str | None = None):
    return utilization(Access(actor()), location, from_date, to_date, resource_type)


@frappe.whitelist(methods=["GET"])
def operating(location: str, from_date: str, to_date: str, kind: str | None = None):
    scope = Access(actor())
    if kind in ("queue", "assignments", "closures", "incidents"):
        scope.require("View Reports" if scope.can("View Reports", location) else "Manage Resources", location)
        if kind == "queue":
            rows = frappe.get_all("DN Waitlist Entry", filters={"booking_location": location}, fields=[
                "name", "resource", "status", "starts_at", "ends_at",
            ], order_by="creation asc", limit=200)
            return [{"item": r.name, "label": r.resource, "status": r.status,
                     "starts_at": iso(r.starts_at), "ends_at": iso(r.ends_at)} for r in rows]
        ids = frappe.get_all("DN Resource", filters={"booking_location": location}, pluck="name")
        ids = [name for name in ids if scope.can("View", location, frappe.get_doc("DN Resource", name))]
        if kind == "assignments" and ids:
            rows = frappe.get_all("DN Assignment", filters={"resource": ("in", ids), "enabled": 1},
                                  fields=["name", "resource", "valid_from", "valid_until"], limit=200)
            return [{"item": r.name, "label": r.resource, "status": "Assigned", "starts_at": iso(r.valid_from),
                     "ends_at": iso(r.valid_until)} for r in rows]
        if kind == "closures":
            rows = frappe.get_all("DN Closure", filters={"booking_location": location, "enabled": 1},
                                  fields=["name", "resource", "starts_at", "ends_at"], limit=200)
            return [{"item": r.name, "label": r.resource, "status": "Closed",
                     "starts_at": iso(r.starts_at), "ends_at": iso(r.ends_at)} for r in rows
                    if not r.resource or r.resource in ids]
        if kind == "incidents" and ids:
            rows = frappe.get_all("DN Resource Incident", filters={"resource": ("in", ids)},
                                  fields=["name", "resource", "status", "creation"], limit=200)
            return [{"item": r.name, "label": r.resource, "status": r.status,
                     "starts_at": iso(r.creation), "ends_at": None} for r in rows]
        return []
    return operations(scope, location, from_date, to_date, kind)
