"""Committed synthetic fixtures for the in-use extension browser flow."""

from datetime import timedelta
from unittest.mock import patch

import frappe

from dinext_booking.api.v1 import bookings
from dinext_booking.core import insert, iso, now
from dinext_booking.tests import ui_test_helpers
from dinext_booking.tests.factories import code, grant, make_policy, make_resource, request
from dinext_booking.tests.workflow_fixtures import remove_review_records


def seed():
    data = ui_test_helpers.seed()
    clock = now()
    start = clock.replace(minute=clock.minute // 15 * 15, second=0, microsecond=0)
    end = start + timedelta(minutes=90)
    extended_end = end + timedelta(minutes=30)
    policy = make_policy(requires_check_in=True, allow_cross_day=True)
    resources = {kind: make_resource(data["location"], policy=policy.name)
                 for kind in ("free", "occupied", "approval")}
    group = frappe.get_doc({"doctype": "User Group", "name": code("Extension browser reviewers"),
                            "user_group_members": [{"user": data["editor"]}]}).insert()
    editor = frappe.get_doc("User", data["editor"])
    editor.add_roles("Booking Approver")
    grant(data["editor"], data["location"], "View", "Approve")
    grant(data["restricted"], data["location"], "View", "Book")
    approval = insert("DN Booking Policy", display_name=code("Extension browser approval"),
                      approval_groups_mode="Set", approval_groups=[{"user_group": group.name}],
                      rules=[{"setting": "requires_check_in", "mode": "Set", "value": "true"},
                             {"setting": "approval_required", "mode": "Set", "value": "true"},
                             {"setting": "allow_cross_day", "mode": "Set", "value": "true"}])
    try:
        frappe.set_user(data["portal"])
        for kind, resource in resources.items():
            with patch("dinext_booking.reservations.now", return_value=start - timedelta(minutes=15)):
                result = bookings.create(request(resource.name, start=start, end=end), frappe.generate_hash(length=22))
            booking = bookings.get(result["bookings"][0])
            position = booking["items"][0]["id"]
            with patch("dinext_booking.attendance.now", return_value=start):
                bookings.check_in(position, frappe.generate_hash(length=22))
            data[kind] = {"booking": booking["booking"], "position": position, "resource": resource.name}
        frappe.set_user(data["restricted"])
        bookings.create(request(resources["occupied"].name, start=end, end=extended_end),
                        frappe.generate_hash(length=22))
    finally:
        frappe.set_user("Administrator")
    resource = resources["approval"]
    resource.policy = approval.name
    resource.save(ignore_permissions=True)
    data.update(end=iso(end), extended_end=iso(extended_end))
    return data


def cleanup(data):
    ui_test_helpers._test_context()
    location = data["location"]
    if not location.startswith("_Test Booking Location "):
        frappe.throw("Invalid synthetic extension fixture.", frappe.PermissionError)
    data = {key: data[key] for key in ("location", "resource", "portal", "restricted", "editor")}
    related = frappe.get_all("DN Resource", filters={"booking_location": location}, fields=["name", "policy"])
    policies = {line.policy for line in related if line.policy}
    groups = set()
    for policy in policies:
        record = frappe.get_doc("DN Booking Policy", policy)
        if not record.display_name.startswith("_Test Booking "):
            frappe.throw("Invalid synthetic extension policy.", frappe.PermissionError)
        groups.update(row.user_group for row in record.approval_groups)
    bookings_in_fixture = frappe.get_all("DN Booking Item", filters={"resource": ("in", [r.name for r in related])},
                                         pluck="request")
    remove_review_records(bookings_in_fixture)
    ui_test_helpers.cleanup(data)
    for policy in policies:
        frappe.delete_doc("DN Booking Policy", policy, ignore_permissions=True, force=True)
    for group in groups:
        if group.startswith("_Test Booking Extension browser reviewers "):
            frappe.delete_doc("User Group", group, ignore_permissions=True, force=True)
    return True
