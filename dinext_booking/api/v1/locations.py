import frappe

from dinext_booking.access import Access
from dinext_booking.catalog import allowed_locations
from dinext_booking.core import actor


@frappe.whitelist(methods=["GET"])
def list_allowed():
    return allowed_locations(Access(actor()))
