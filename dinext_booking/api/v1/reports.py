import frappe
from dinext_booking.access import Access
from dinext_booking.core import actor
from dinext_booking.reporting import operations, utilization


@frappe.whitelist(methods=["GET"])
def summary(location: str, from_date: str, to_date: str, resource_type: str | None = None):
    return utilization(Access(actor()), location, from_date, to_date, resource_type)


@frappe.whitelist(methods=["GET"])
def operating(location: str, from_date: str, to_date: str, kind: str | None = None):
    return operations(Access(actor()), location, from_date, to_date, kind)
