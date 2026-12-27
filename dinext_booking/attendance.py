from datetime import timedelta

import frappe
from dinext_booking.i18n import _

from .access import Access
from .catalog import resource_label
from .policies import location_timezone
from .core import change, fail, iso, json_value, now, row
from .reservations import log_booking, status_from_items


def _context(name, user):
    pointer = frappe.db.get_value("DN Booking Item", name, ["booking", "resource"], as_dict=True)
    if not pointer:
        frappe.throw(_("The requested booking position is unavailable."), frappe.PermissionError)
    booking = row("DN Booking", pointer.booking)
    resource = row("DN Resource", pointer.resource)
    item = row("DN Booking Item", name)
    if item.version != booking.active_version:
        fail("BOOKING_STATE", _("This booking position is no longer active."))
    scope = Access(user)
    if user != item.beneficiary and not scope.can("Manage Bookings", resource.booking_location, resource):
        frappe.throw(_("You cannot record attendance for this booking."), frappe.PermissionError)
    scope.require("View", resource.booking_location, resource)
    return booking, item, resource


def _check_in_window(item, policy):
    return (item.starts_at - timedelta(minutes=policy["early_minutes"]),
            min(item.ends_at, item.starts_at + timedelta(minutes=policy["late_minutes"])))


def _allows_checkout(item, policy, clock):
    if not policy["allow_checkout"] or policy["handover"]:
        return False
    return item.status == "Checked In" or (
        item.status == "Confirmed" and clock >= item.starts_at and not policy["requires_check_in"]
    )


def available_actions(item, *, qr=False):
    if item.status not in ("Confirmed", "Checked In"):
        return {}
    policy = json_value(item.policy_snapshot, expected=dict)
    clock = now()
    first, last = _check_in_window(item, policy)
    return {
        "can_check_in": bool(item.status == "Confirmed" and policy["requires_check_in"] and not policy["handover"]
                             and (qr or not policy["requires_qr"]) and first <= clock < last),
        "can_check_out": clock < item.ends_at and _allows_checkout(item, policy, clock),
    }


def check_in(name, user, token=None):
    _booking, item, resource = _context(name, user)
    if token and resource.qr_token != token:
        frappe.throw(_("The code does not match the reserved resource."), frappe.PermissionError)
    if item.status == "Checked In":
        return {"item": name, "status": item.status, "checked_in_at": iso(item.checked_in_at)}
    policy = json_value(item.policy_snapshot, expected=dict)
    if item.status != "Confirmed" or policy["handover"] or not policy["requires_check_in"]:
        fail("BOOKING_STATE", _("This booking position is not available for check-in."))
    if policy["requires_qr"] and not token:
        fail("QR_REQUIRED", _("Scan the code on the resource before checking in."))
    clock = now()
    first, last = _check_in_window(item, policy)
    if clock < first:
        fail("CHECK_IN_EARLY", _("It is too early to check in."))
    if clock >= last:
        fail("CHECK_IN_LATE", _("The check-in window has closed."))
    change("DN Booking Item", name, status="Checked In", checked_in_at=clock)
    status_from_items(item.booking)
    log_booking(item.booking, "Checked In", user, resource=item.resource)
    return {"item": name, "status": "Checked In", "checked_in_at": iso(clock)}


def check_out(name, user):
    from .extensions import abandon_if_pending

    booking, item, _resource = _context(name, user)
    if item.status == "Released":
        return {"item": name, "status": item.status}
    policy = json_value(item.policy_snapshot, expected=dict)
    clock = now()
    if not _allows_checkout(item, policy, clock):
        fail("BOOKING_STATE", _("This position cannot be released from the attendance screen."))
    abandon_if_pending(booking, user)
    change("DN Booking Item", name, status="Released", completed_at=clock,
           busy_until=min(item.busy_until, clock + timedelta(minutes=policy["buffer_after"])))
    status_from_items(item.booking)
    log_booking(item.booking, "Released", user, resource=item.resource)
    frappe.publish_realtime("dinext_booking_availability_changed", {}, after_commit=True)
    return {"item": name, "status": "Released"}


def qr_lookup(user, token):
    if not isinstance(token, str) or len(token) != 32:
        frappe.throw(_("The requested resource is unavailable."), frappe.PermissionError)
    item = frappe.db.get_value("DN Resource", {"qr_token": token, "enabled": 1},
                               ["name", "booking_location", "resource_type", "display_name"], as_dict=True)
    if not item or not Access(user).can("View", item.booking_location, item):
        frappe.throw(_("The requested resource is unavailable."), frappe.PermissionError)
    rows = frappe.get_all("DN Booking Item", filters={
        "resource": item.name, "beneficiary": user, "status": ("in", ("Confirmed", "Checked In")),
        "ends_at": (">", now()),
    }, fields=["name", "booking", "starts_at", "ends_at", "status", "policy_snapshot"], order_by="starts_at asc", limit=20)
    return {"resource": item.name, "label": resource_label(item.name, item.display_name),
            "timezone": location_timezone(item.booking_location),
            "items": [{"id": r.name, "booking": r.booking, "starts_at": iso(r.starts_at),
                       "status": r.status, **available_actions(r, qr=True)} for r in rows]}
