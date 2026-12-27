"""Synthetic assigned resources, waiting lists, custody and QR browser scenarios."""

from datetime import timedelta
import secrets
from unittest.mock import patch

import frappe
from frappe.utils.password import update_password

from dinext_booking import assignments, equipment, jobs, reservations, waitlist
from dinext_booking.core import iso, now
from dinext_booking.tests import ui_test_helpers
from dinext_booking.tests.factories import grant, make_calendar_slot, make_location, make_policy, make_resource, make_user, request


def _slot(start, end):
    return {"starts_at": iso(start), "ends_at": iso(end)}


def _reserve(user, resources, start, end):
    frappe.set_user(user)
    try:
        with patch.object(reservations, "now", return_value=start - timedelta(minutes=15)):
            result = reservations.create(request(*resources, start=start, end=end), frappe.generate_hash(length=22))
    finally:
        frappe.set_user("Administrator")
    booking = result["bookings"][0]
    version = frappe.db.get_value("DN Booking", booking, "active_version")
    return {"booking": booking, "positions": {item.resource: item.name for item in reservations.version_items(version)}}


def _run_due_jobs(resource, clock, *, waiting_entry=None):
    get_all = frappe.get_all

    def scoped(doctype, *args, **kwargs):
        if doctype == "DN Booking Item":
            kwargs["filters"] = {**kwargs.get("filters", {}), "resource": resource}
        if doctype == "DN Waitlist Entry":
            kwargs["filters"] = {**kwargs.get("filters", {}), "name": waiting_entry}
        return get_all(doctype, *args, **kwargs)

    with (patch.object(frappe, "get_all", side_effect=scoped), patch.object(jobs, "now", return_value=clock),
          patch.object(waitlist, "now", return_value=clock)):
        jobs.reconcile_use()
        if waiting_entry:
            waitlist.process()


def seed(scenario):
    ui_test_helpers._test_context()
    if scenario not in {"assignment", "no_show", "overdue", "partial_return", "qr"}:
        frappe.throw("Choose a synthetic booking lifecycle scenario.")
    location = make_location().name
    holder, guest = (make_user("Booking User").name for _ in range(2))
    password = secrets.token_urlsafe(24)
    for user in (holder, guest):
        update_password(user, password)
        grant(user, location, "View", "Book")
    data = {"location": location, "portal": holder, "restricted": guest, "password": password}

    if scenario in {"assignment", "no_show"}:
        start, end = make_calendar_slot()
        features = ("Map", "Assignment") if scenario == "assignment" else ("Map", "Waitlist", "Check In")
        policy = make_policy(allow_holidays=True, requires_check_in=scenario == "no_show", late_minutes=10,
                             offer_minutes=10)
        resource = make_resource(location, capabilities=features, policy=policy.name)
        data.update(resource=resource.name, label=resource.display_name, slot=_slot(start, end))
        if scenario == "assignment":
            before = start - timedelta(hours=1)
            assignments.assign("Administrator", resource.name, iso(before), iso(end), holder)
            data["unreleased"] = _slot(before, start)
        else:
            reservation = _reserve(holder, [resource.name], start, end)
            data.update(booking=reservation["booking"], position=reservation["positions"][resource.name])
        return data

    clock = now()
    quarter = clock.replace(minute=clock.minute // 15 * 15, second=0, microsecond=0)
    if scenario == "qr":
        policy = make_policy(allow_holidays=True, allow_cross_day=True, requires_check_in=True, requires_qr=True,
                             late_minutes=90)
        primary = make_resource(location, capabilities=("Map", "Check In", "QR"), policy=policy.name)
        other = make_resource(location, category=primary.resource_type, policy=policy.name)
        reservation = _reserve(holder, [primary.name, other.name], quarter - timedelta(minutes=15),
                               quarter + timedelta(minutes=75))
        return {**data, **reservation, "resource": primary.name, "label": primary.display_name, "qr": primary.qr_token,
                "other": other.name, "other_label": other.display_name}

    roles = ["Booking Operator"]
    if frappe.db.exists("Role", "Dinext_User"):
        roles.append("Dinext_User")
    operator = make_user(*roles).name
    update_password(operator, password)
    grant(operator, location, "View", "Operate")
    policy = make_policy(allow_cross_day=True, allow_holidays=True)
    primary = make_resource(location, capabilities=("Handover",), policy=policy.name)
    data.update(editor=operator, resource=primary.name, label=primary.display_name)
    if scenario == "overdue":
        start, end = quarter - timedelta(minutes=90), quarter - timedelta(minutes=30)
        next_end = quarter + timedelta(minutes=75)
        issued = _reserve(holder, [primary.name], start, end)
        next_use = _reserve(guest, [primary.name], end, next_end)
        with patch.object(equipment, "now", return_value=start):
            equipment.handover(issued["positions"][primary.name], operator, "Issue")
        _run_due_jobs(primary.name, end + timedelta(minutes=1))
        return {**data, **issued, "next_booking": next_use["booking"], "report": _slot(start, next_end)}

    start, end = quarter - timedelta(minutes=15), quarter + timedelta(minutes=75)
    other = make_resource(location, category=primary.resource_type, policy=policy.name)
    reservation = _reserve(holder, [primary.name, other.name], start, end)
    for item in reservation["positions"].values():
        equipment.handover(item, operator, "Issue")
    return {**data, **reservation, "other": other.name, "other_label": other.display_name, "report": _slot(start, end)}


def _synthetic_item(location, position):
    ui_test_helpers._test_context()
    item = frappe.db.get_value("DN Booking Item", position,
                               ["name", "booking", "booking_location", "resource", "beneficiary", "starts_at"],
                               as_dict=True)
    if not (location.startswith("_Test Booking Location ") and item and item.booking_location == location
            and item.resource.startswith("Test Booking Resource ")):
        frappe.throw("The position is outside the synthetic booking fixture.", frappe.PermissionError)
    ui_test_helpers._require_synthetic_users([item.beneficiary])
    return item


def offer_after_no_show(data):
    item = _synthetic_item(data["location"], data["position"])
    entry = frappe.db.get_value("DN Waitlist Entry", data["entry"],
                                ["name", "resource", "booking_location", "beneficiary", "status"], as_dict=True)
    if not (entry and entry.resource == item.resource and entry.booking_location == item.booking_location
            and entry.status == "Waiting" and entry.beneficiary != item.beneficiary):
        frappe.throw("The waiting entry is outside the synthetic booking fixture.", frappe.PermissionError)
    ui_test_helpers._require_synthetic_users([entry.beneficiary])
    _run_due_jobs(item.resource, item.starts_at + timedelta(minutes=10), waiting_entry=entry.name)
    return True


def count_arrivals(data):
    item = _synthetic_item(data["location"], data["position"])
    return {"count": frappe.db.count("DN Booking Log", {"booking": item.booking, "action": "Checked In"})}


def cleanup(data):
    ui_test_helpers._test_context()
    location = data["location"]
    if not location.startswith("_Test Booking Location "):
        frappe.throw("The location is outside the synthetic booking fixture.", frappe.PermissionError)
    related = frappe.get_all("DN Resource", filters={"booking_location": location}, fields=["name", "policy"])
    resources = [row.name for row in related]
    policies = {row.policy for row in related if row.policy}
    for policy in policies:
        label = frappe.db.get_value("DN Booking Policy", policy, "display_name") or ""
        if not label.startswith("_Test Booking Policy "):
            frappe.throw("The policy is outside the synthetic booking fixture.", frappe.PermissionError)
    assignment_ids = frappe.get_all("DN Assignment", filters={"resource": ("in", resources)}, pluck="name") if resources else []
    ui_test_helpers.cleanup(data)
    if resources:
        frappe.db.delete("DN Equipment Handover", {"resource": ("in", resources)})
    if assignment_ids:
        frappe.db.delete("DN Assignment Release", {"assignment": ("in", assignment_ids)})
        frappe.db.delete("DN Assignment", {"name": ("in", assignment_ids)})
    for policy in policies:
        frappe.delete_doc("DN Booking Policy", policy, ignore_permissions=True, force=True)
    return True
