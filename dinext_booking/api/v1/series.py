import frappe
from frappe.utils import cint
from dinext_booking.core import actor, command

from dinext_booking import recurrence

@frappe.whitelist(methods=["POST"])
def preview(data, rule: str, exceptions=None, skip_holidays: int = 0):
    return recurrence.preview(actor(), data, rule, exceptions, bool(cint(skip_holidays)))

@frappe.whitelist(methods=["POST"])
def create(data, rule: str, request_id: str, exceptions=None, skip_holidays: int = 0):
    return recurrence.create(actor(), request_id, data, rule, exceptions, bool(cint(skip_holidays)))

@frappe.whitelist(methods=["POST"])
def update(booking: str, mode: str, request_id: str, data=None, cancel: int = 0):
    return recurrence.update(actor(), request_id, booking, mode, data, bool(cint(cancel)))
