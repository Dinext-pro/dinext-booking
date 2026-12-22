"""Project membership is provided by Dinext Projects when installed."""

import frappe
from dinext_booking.i18n import _

from dinext_booking.core import actor, insert, settings

TABLE = "Project Team Details"


def enabled():
    return settings().enable_projects and "dinext_projects" in frappe.get_installed_apps()


def _members(project):
    from dinext_projects.workflow_candidates import ACTIVE_PROJECT_PARTICIPANTS, resolve_approvers

    return resolve_approvers(frappe.get_doc("Project",project), None, ACTIVE_PROJECT_PARTICIPANTS)


def my_projects(user):
    if not enabled():
        return set()
    projects = frappe.get_all(TABLE, filters={"parenttype": "Project", "pt_participant": user},
                              pluck="parent", distinct=True)
    return {project for project in projects if frappe.has_permission("Project", "read", doc=project, user=user)
            and user in _members(project)}


@frappe.whitelist(methods=["GET"])
def team(project: str):
    user = actor()
    if not enabled() or not frappe.has_permission("Project", "read", doc=project, user=user):
        frappe.throw(_("The selected project is unavailable."), frappe.PermissionError)
    return [{"id": user, "label": frappe.db.get_value("User", user, "full_name")}
            for user in _members(project)]


@frappe.whitelist(methods=["POST"])
def link_meeting(booking: str, meeting_notes: str):
    from dinext_booking.reservations import require_booking
    user = actor()
    b, _, _ = require_booking(user, booking, mutate=True, lock=True)
    if not enabled() or not frappe.has_permission("Meeting Notes", "read", doc=meeting_notes, user=user):
        frappe.throw(_("The selected meeting notes are unavailable."), frappe.PermissionError)
    notes = frappe.get_doc("Meeting Notes", meeting_notes)
    if b.project and notes.project != b.project:
        frappe.throw(_("The meeting notes must belong to the booking's project."))
    name = frappe.db.exists("DN Booking Meeting Link", {"booking": b.name, "meeting_notes": notes.name})
    return name or insert("DN Booking Meeting Link", booking=b.name, meeting_notes=notes.name).name
