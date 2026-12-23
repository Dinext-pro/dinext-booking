"""Browser fixtures for native integration acceptance on the test site."""

from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.tests.ui_test_helpers import whitelist_for_tests

from dinext_booking import notifications, reservations
from dinext_booking.core import iso
from dinext_booking.integrations import projects
from dinext_booking.tests import ui_test_helpers
from dinext_booking.tests.factories import code, make_calendar_slot, make_resource, request
from dinext_booking.tests.test_integrations import make_event, token


@whitelist_for_tests(methods=["POST"])
def seed():
    fixture = ui_test_helpers.seed()
    location = fixture["location"]
    room = make_resource(location, capabilities=("Calendar", "Group Booking"))
    conflict = make_resource(location, category=room.resource_type)
    team_rooms = [make_resource(location, category=room.resource_type) for _ in range(2)]
    start, end = make_calendar_slot()
    project = role = None
    if projects.enabled():
        role = frappe.get_doc({"doctype": "Project Role", "role_name": code("Project Role"), "enabled": 1}).insert()
        name = code("Project")
        project = frappe.get_doc({
            "doctype": "Project", "project_name": name,
            "company": frappe.db.get_value("DN Booking Location", location, "company"),
            "custom_ts_details": [
                {"pt_role": role.name, "pt_participant": fixture[key]} for key in ("portal", "restricted")
            ],
        }).insert(set_name=name)
        frappe.share.add("Project", project.name, fixture["editor"], read=1)
    try:
        frappe.set_user(fixture["editor"])
        meeting = make_event(start, end)
        move_meeting = make_event(start, end)
        with (patch("frappe.enqueue"), patch.object(notifications, "channels", return_value=[])):
            linked = reservations.create(request(conflict.name, start=start, end=end, event=move_meeting.name),
                                         token())["bookings"][0]
            hour = timedelta(hours=1)
            reservations.create(request(conflict.name, start=start + hour, end=end + hour), token())

        frappe.set_user(fixture["portal"])
        with (patch("frappe.enqueue"), patch.object(notifications, "channels", return_value=[("Email", None)])):
            for_retry = reservations.create(request(fixture["resource"], start=start + timedelta(hours=2),
                                                    end=end + timedelta(hours=2)), token())["bookings"][0]
        delivery = frappe.db.get_value("DN Booking Outbox", {"booking": for_retry, "event": "Confirmed"}, "name")
        with (patch("frappe.sendmail", side_effect=ConnectionError("Synthetic transport unavailable")),
              patch("frappe.log_error")):
            notifications._deliver(delivery)
        pending = frappe.get_doc("DN Booking Outbox", delivery)
        assert pending.status == "Pending" and pending.attempts == 1
        with (patch("frappe.sendmail") as send, patch.object(notifications, "now", return_value=pending.next_attempt_at)):
            notifications._deliver(delivery)
            notifications._deliver(delivery)
        send.assert_called_once()
    finally:
        frappe.set_user("Administrator")

    return {
        "fixture": fixture, "room": {"id": room.name, "label": room.display_name},
        "team_rooms": [resource.display_name for resource in team_rooms],
        "events": [meeting.name, move_meeting.name], "move_subject": move_meeting.subject,
        "linked_booking": linked, "retry_booking": for_retry, "project": project.name if project else None,
        "project_role": role.name if role else None, "starts_at": iso(start),
    }


@whitelist_for_tests(methods=["POST"])
def cleanup(data):
    ui_test_helpers._test_context()
    data = frappe.parse_json(data) if isinstance(data, str) else data
    fixture = data["fixture"]
    location = fixture["location"]
    users = [fixture[key] for key in ("portal", "restricted", "editor")]
    events = []
    for name in data["events"]:
        event = frappe.db.get_value("Event", name, ["subject", "owner"], as_dict=True)
        if not event:
            continue
        if not event.subject.startswith("_Test Booking Event ") or event.owner != fixture["editor"]:
            frappe.throw("The event does not belong to the synthetic booking fixture.", frappe.PermissionError)
        events.append(name)

    project = data.get("project")
    role = data.get("project_role")
    if project and not (frappe.db.get_value("Project", project, "project_name") or "").startswith("_Test Booking Project "):
        frappe.throw("The project does not belong to the synthetic booking fixture.", frappe.PermissionError)
    if role and not role.startswith("_Test Booking Project Role "):
        frappe.throw("The role does not belong to the synthetic booking fixture.", frappe.PermissionError)
    ui_test_helpers.cleanup(fixture)
    if frappe.db.exists("DN Booking Location", location):
        frappe.throw("The synthetic booking fixture could not be removed.")
    frappe.db.delete("DN Resource Incident", {"resource": fixture["resource"], "reported_by": ("in", users)})
    for name in events:
        if frappe.db.exists("Event", name):
            frappe.delete_doc("Event", name, ignore_permissions=True)
    for doctype, name in (("Project", project), ("Project Role", role)):
        if name and frappe.db.exists(doctype, name):
            frappe.delete_doc(doctype, name, ignore_permissions=True)
    return True
