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
from dinext_booking.tests.integration_fixtures import make_event, make_project, token


@whitelist_for_tests(methods=["POST"])
def seed():
    try:
        return _seed()
    except Exception:
        frappe.db.rollback()
        raise


def _seed():
    fixture = ui_test_helpers.seed()
    editor = frappe.get_doc("User", fixture["editor"])
    roles = []
    if not frappe.has_permission("Page", "read", user=editor.name):
        roles.append("System Manager")
    if not any(frappe.has_permission("Event", kind, user=editor.name, ignore_share_permissions=True)
               for kind in ("write", "create")):
        # Event can be hidden from native Desk routing for users with read-only permissions.
        event_role = next((
            row.role for row in frappe.get_meta("Event").permissions
            if not row.permlevel and row.read and (row.write or row.create)
            and frappe.db.exists("Role", {"name": row.role, "disabled": 0})
        ), None)
        if not event_role:
            frappe.throw("Native Event permissions are required for this browser fixture.")
        roles.append(event_role)
    if roles:
        editor.add_roles(*roles)
    location = fixture["location"]
    room = make_resource(location, capabilities=("Calendar", "Group Booking"))
    conflict = make_resource(location, category=room.resource_type)
    team_rooms = [make_resource(location, category=room.resource_type) for _ in range(2)]
    start, end = make_calendar_slot()
    project = role = notes = None
    project_booking = None
    workers = []
    if projects.enabled():
        role = frappe.get_doc({"doctype": "Project Role", "role_name": code("Project Role"), "enabled": 1}).insert()
        company = frappe.db.get_value("DN Booking Location", location, "company")
        project, workers = make_project(company, role=role.name,
                                        members=[(fixture[key], None) for key in ("portal", "restricted")])
        frappe.share.add("Project", project.name, fixture["editor"], read=1)
        notes = frappe.get_doc({"doctype": "Meeting Notes", "project": project.name}).insert(
            set_name=code("Meeting Notes"),
        )
        frappe.share.add("Meeting Notes", notes.name, fixture["editor"], read=1)
    meeting = make_event(start, end)
    move_meeting = make_event(start, end)
    for event in (meeting, move_meeting):
        frappe.share.add("Event", event.name, fixture["editor"], read=1, write=1)
    try:
        frappe.set_user(fixture["editor"])
        if "Event" not in frappe.get_user().get_can_read():
            frappe.throw("The synthetic editor cannot open the native Event route.")
        with (patch("frappe.enqueue"), patch.object(notifications, "channels", return_value=[])):
            linked = reservations.create(request(conflict.name, start=start, end=end, event=move_meeting.name),
                                         token())["bookings"][0]
            hour = timedelta(hours=1)
            reservations.create(request(conflict.name, start=start + hour, end=end + hour), token())
            if project:
                project_booking = reservations.create(
                    request(team_rooms[0].name, start=start + hour, end=end + hour, project=project.name), token(),
                )["bookings"][0]
                projects.link_meeting(project_booking, notes.name)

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
        "project_role": role.name if role else None, "workers": workers, "starts_at": iso(start),
        "notes": notes.name if notes else None, "project_booking": project_booking,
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
        if not event.subject.startswith("_Test Booking Event ") or event.owner != "Administrator" or not frappe.db.exists(
            "DocShare", {"share_doctype": "Event", "share_name": name, "user": fixture["editor"]},
        ):
            frappe.throw("The event does not belong to the synthetic booking fixture.", frappe.PermissionError)
        events.append(name)

    project = data.get("project")
    role = data.get("project_role")
    if project and not (frappe.db.get_value("Project", project, "project_name") or "").startswith("_Test Booking Project "):
        frappe.throw("The project does not belong to the synthetic booking fixture.", frappe.PermissionError)
    if role and not role.startswith("_Test Booking Project Role "):
        frappe.throw("The role does not belong to the synthetic booking fixture.", frappe.PermissionError)
    workers = data["workers"]
    for name in workers:
        user = frappe.db.get_value("Worker", name, "wuser")
        if user and (user not in users or not name.startswith("_Test Booking Worker ")):
            frappe.throw("The worker does not belong to the synthetic booking fixture.", frappe.PermissionError)
    notes = data.get("notes")
    booking = data.get("project_booking")
    meeting_link = False
    if notes:
        if not notes.startswith("_Test Booking Meeting Notes ") or not frappe.db.exists(
            "Meeting Notes", {"name": notes, "project": project},
        ):
            frappe.throw("These notes do not belong to the synthetic booking fixture.", frappe.PermissionError)
        meeting_link = booking and frappe.db.exists(
            "DN Booking", {"name": booking, "organizer": fixture["editor"], "project": project},
        )
    ui_test_helpers.cleanup(fixture)
    if frappe.db.exists("DN Booking Location", location):
        frappe.throw("The synthetic booking fixture could not be removed.")
    if meeting_link:
        frappe.db.delete("DN Booking Meeting Link", {"booking": booking, "meeting_notes": notes})
    if notes:
        frappe.delete_doc("Meeting Notes", notes, ignore_permissions=True)
    frappe.db.delete("DN Resource Incident", {"resource": fixture["resource"], "reported_by": ("in", users)})
    for name in events:
        if frappe.db.exists("Event", name):
            frappe.delete_doc("Event", name, ignore_permissions=True)
    for doctype, name in (("Project", project), ("Project Role", role)):
        if name and frappe.db.exists(doctype, name):
            frappe.delete_doc(doctype, name, ignore_permissions=True)
    for name in workers:
        if frappe.db.exists("Worker", name):
            frappe.delete_doc("Worker", name, ignore_permissions=True)
    return True
