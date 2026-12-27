"""Fixtures for browser acceptance of reservation commands and approvals."""

from datetime import timedelta

import frappe

from dinext_booking.api.v1 import bookings
from dinext_booking.core import insert
from dinext_booking.tests import ui_test_helpers
from dinext_booking.tests.factories import code, grant, make_calendar_slot, make_resource, request
from dinext_booking.tests.workflow_fixtures import remove_review_records


def _place(user, *resources, **kwargs):
    try:
        frappe.set_user(user)
        return bookings.create(request(*resources, **kwargs), frappe.generate_hash(length=22))
    finally:
        frappe.set_user("Administrator")


def seed():
    data = ui_test_helpers.seed()
    location = data["location"]
    grant(data["restricted"], location, "View", "Book")
    frappe.get_doc("User", data["editor"]).add_roles("Booking Approver")
    grant(data["editor"], location, "Approve")
    desk_type = frappe.db.get_value("DN Resource", data["resource"], "resource_type")
    resources = {
        "replay": make_resource(location, category=desk_type),
        "kit": make_resource(location, capabilities=("Handover",)),
        "review": make_resource(location),
        "move": make_resource(location),
    }
    resources["spare"] = make_resource(location, category=resources["kit"].resource_type)
    move = _place(data["portal"], resources["move"].name)["bookings"][0]
    group = frappe.get_doc({"doctype": "User Group", "name": code("Commands reviewers"),
                            "user_group_members": [{"user": data["editor"]}]}).insert(ignore_permissions=True)
    policy = insert("DN Booking Policy", display_name=code("Commands approval"), approval_groups_mode="Set",
                    approval_groups=[{"user_group": group.name}],
                    rules=[{"setting": "approval_required", "mode": "Set", "value": "true"}])
    for name in ("move", "review"):
        resources[name].policy = policy.name
        resources[name].save(ignore_permissions=True)
    start, end = make_calendar_slot()
    _place(data["restricted"], data["resource"], start=start + timedelta(weeks=2), end=end + timedelta(weeks=2))
    data.update(command_resources={key: {"id": doc.name, "label": doc.display_name}
                                   for key, doc in resources.items()}, existing_move=move,
                moved_start=(start + timedelta(hours=2)).isoformat(timespec="minutes"),
                moved_end=(end + timedelta(hours=2)).isoformat(timespec="minutes"))
    return data


def occupy(user, resource):
    ui_test_helpers._test_context()
    ui_test_helpers._require_synthetic_users([user])
    location = frappe.db.get_value("DN Resource", resource, "booking_location")
    if not resource.startswith("Test Booking Resource ") or not (location or "").startswith("_Test Booking Location "):
        frappe.throw("Invalid synthetic Booking resource.", frappe.PermissionError)
    if not frappe.db.exists("DN Booking Grant", {"booking_location": location, "subject": user, "operation": "Book"}):
        frappe.throw("Invalid synthetic Booking grant.", frappe.PermissionError)
    return _place(user, resource)["status"]


def task(request_name, reviewer):
    ui_test_helpers._test_context()
    request_owner = frappe.db.get_value("DN Booking Request", request_name, "organizer")
    ui_test_helpers._require_synthetic_users([reviewer, request_owner or ""])
    review = frappe.db.get_value("DN Booking Review", {"request": request_name}, "name")
    return frappe.db.get_value("Workflow Task", {"reference_doctype": "DN Booking Review",
                                                "reference_name": review, "approver": reviewer}, "name")


def cleanup(data):
    ui_test_helpers._test_context()
    users = [data["portal"], data["restricted"], data["editor"]]
    ui_test_helpers._require_synthetic_users(users)
    location = data["location"]
    if not location.startswith("_Test Booking Location "):
        frappe.throw("Invalid synthetic Booking location.", frappe.PermissionError)
    policies = set(frappe.get_all("DN Resource", filters={"booking_location": location}, pluck="policy")) - {None, ""}
    groups = set()
    for name in policies:
        policy = frappe.get_doc("DN Booking Policy", name)
        if not policy.display_name.startswith("_Test Booking Commands approval "):
            frappe.throw("Invalid synthetic Booking policy.", frappe.PermissionError)
        groups.update(row.user_group for row in policy.approval_groups)
    requests = frappe.get_all("DN Booking Request", filters={"organizer": ("in", users)}, pluck="name")
    remove_review_records(requests)
    ui_test_helpers.cleanup(data)
    for policy in policies:
        frappe.delete_doc("DN Booking Policy", policy, ignore_permissions=True, force=True)
    for group in groups:
        if group.startswith("_Test Booking Commands reviewers "):
            frappe.delete_doc("User Group", group, ignore_permissions=True, force=True)
    return True
