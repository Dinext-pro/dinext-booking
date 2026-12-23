"""Physical custody events are linked to the original allocation."""

from datetime import timedelta

import frappe
from dinext_booking.i18n import _

from .access import Access
from .availability import CUSTODY, ASSET_UNAVAILABLE
from .catalog import capabilities
from .core import change, fail, insert, iso, json_value, now, row
from .reservations import log_booking, status_from_items


def handover(name, operator, action, *, beneficiary=None, location=None, place=None, note=None):
    pointer = frappe.db.get_value("DN Booking Item", name, ["booking", "resource"], as_dict=True)
    if not pointer:
        frappe.throw(_("The selected booking position is unavailable."), frappe.PermissionError)
    booking = row("DN Booking", pointer.booking)
    resource = row("DN Resource", pointer.resource)
    item = row("DN Booking Item", name)
    scope = Access(operator)
    scope.require("Operate", resource.booking_location, resource)
    flags = capabilities(resource.resource_type)
    clock = now()
    if "Handover" not in flags and item.status not in CUSTODY:
        fail("HANDOVER_DISABLED", _("Equipment handover is unavailable for this resource."))
    if place:
        destination = frappe.get_doc("DN Resource", place)
        if location and destination.booking_location != location:
            fail("DESTINATION", _("The destination does not belong to the selected location."))
        location = destination.booking_location
    location = location or resource.current_location or resource.pickup_location or resource.booking_location
    if location != resource.booking_location:
        scope.require("Operate", location)
    holder = resource.current_holder or item.beneficiary
    custody = item.status in CUSTODY
    status, checked_in, completed, busy_until = item.status, item.checked_in_at, item.completed_at, item.busy_until
    if action == "Issue":
        if item.version != booking.active_version or item.status != "Confirmed" or resource.current_holder or (
            clock < item.busy_from or clock >= item.ends_at
        ) or resource.operational_status != "Active":
            fail("ISSUE_STATE", _("This item is not available for issue."))
        if resource.asset and frappe.db.get_value("Asset", resource.asset, "status") in ASSET_UNAVAILABLE:
            fail("ISSUE_STATE", _("The linked asset is unavailable."))
        beneficiary = beneficiary or item.beneficiary
        if beneficiary != item.beneficiary:
            fail("RECIPIENT", _("Issue the equipment to the designated recipient."))
        recipients = Access(beneficiary)
        recipients.require("View", resource.booking_location, resource)
        recipients.require("Book", resource.booking_location, resource)
        status, holder, checked_in = "Issued", beneficiary, clock
    elif action in {"Transfer", "Move"}:
        if not custody or not resource.current_holder:
            fail("CUSTODY", _("This item has not been issued."))
        if action == "Transfer":
            if "Transfer" not in flags or not beneficiary or not frappe.db.exists("User", {
                "name": beneficiary, "enabled": 1,
            }):
                fail("RECIPIENT", _("Choose an authorized recipient for the transfer."))
            Access(beneficiary).require("Book", resource.booking_location, resource)
            holder = beneficiary
        elif "Relocation" not in flags:
            fail("DESTINATION", _("This resource cannot be moved."))
    elif action in {"Return", "Damage", "Lost"}:
        if item.status == "Returned":
            return {"item": name, "status": "Returned", "custodian": None}
        if not custody or not resource.current_holder:
            fail("CUSTODY", _("This item has not been issued."))
        from .extensions import abandon_if_pending

        abandon_if_pending(booking, operator)
        if action == "Lost":
            change("DN Resource", resource.name, operational_status="Maintenance")
            status = "Overdue"
        else:
            policy = json_value(item.policy_snapshot, expected=dict)
            status, completed, busy_until = "Returned", clock, clock + timedelta(minutes=policy["buffer_after"])
            if action == "Damage":
                change("DN Resource", resource.name, operational_status="Maintenance")
    else:
        frappe.throw(_("Choose a valid equipment operation."))
    insert("DN Equipment Handover", item=name, resource=resource.name, action=action, operator=operator,
           beneficiary=holder, booking_location=location, at_resource=place, occurred_at=clock,
           condition_note=(note or "")[:1000])
    current = None if status == "Returned" else holder
    change("DN Resource", resource.name, current_holder=current, current_location=location)
    change("DN Booking Item", name, status=status, checked_in_at=checked_in,
           completed_at=completed, busy_until=busy_until)
    status_from_items(item.booking)
    log_booking(item.booking, action, operator, resource=resource.name, details={"item": name})
    frappe.publish_realtime("dinext_booking_availability_changed", {}, after_commit=True)
    return {"item": name, "status": status, "custodian": current, "recorded_at": iso(clock)}
