"""Synthetic records saved through the installed application controllers."""

from contextlib import nullcontext
from unittest.mock import patch

import frappe
from frappe.utils import add_days, get_system_timezone, nowdate

from dinext_booking.core import as_local
from dinext_booking.tests.factories import code


def token():
    return frappe.generate_hash(length=24)


def without_project_messages():
    if "dinext_raven" in frappe.get_installed_apps():
        return patch("dinext_raven.document_channels.project.ensure_project_channel", return_value=None)
    return nullcontext()


def make_event(start, end, *, location=None, reference=None):
    zone = get_system_timezone()
    event = frappe.get_doc({
        "doctype": "Event", "subject": code("Event"), "event_type": "Private",
        "event_category": "Meeting", "location": location, "send_reminder": 0,
        "starts_on": as_local(start, zone).replace(tzinfo=None),
        "ends_on": as_local(end, zone).replace(tzinfo=None),
    })
    if reference:
        event.reference_doctype, event.reference_docname = reference
    return event.insert()


def make_project(company, *, role=None, members=()):
    name = code("Project")
    project = frappe.get_doc({"doctype": "Project", "project_name": name, "company": company})
    for fieldname, preferred in (
        ("project_type", "Внутренний"), ("custom_payment_scheme", "Неоплачиваемый"),
    ):
        field = project.meta.get_field(fieldname)
        if field and field.reqd and field.fieldtype == "Link" and not project.get(fieldname):
            project.set(fieldname, frappe.db.exists(field.options, preferred) or
                        frappe.db.get_value(field.options, {}, "name"))
    workers = []
    valid_from = add_days(nowdate(), -7)
    for user, until in members:
        participant = project.append("custom_ts_details", {
            "pt_role": role, "pt_participant_type": "User", "pt_participant": user,
            "pt_valid_from": valid_from, "pt_valid_for": until,
        })
        if participant.meta.has_field("pt_worker"):
            worker = frappe.get_doc({
                "doctype": "Worker", "wuser": user, "wvalid_from": valid_from,
                "wuser_group": frappe.db.get_value("User Group", {}, "name"),
                "wtimesheet_template": frappe.db.get_value("Timesheet Template", {}, "name"),
                "wholiday_list": frappe.db.get_value("Holiday List", {}, "name"),
            }).insert(set_name=code("Worker"))
            participant.pt_worker = worker.name
            workers.append(worker.name)
    with without_project_messages():
        return project.insert(set_name=name), workers
