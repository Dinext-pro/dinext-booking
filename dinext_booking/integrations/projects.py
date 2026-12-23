"""Project membership is provided by Dinext Projects when installed."""

import frappe
from dinext_booking.i18n import _

from dinext_booking.core import actor, insert, settings

TABLE = "Project Team Details"


def enabled():
    return settings().enable_projects and "dinext_projects" in frappe.get_installed_apps()


def _members(project):
    from dinext_projects.workflow_candidates import ACTIVE_PROJECT_PARTICIPANTS, resolve_approvers

    return resolve_approvers(frappe.get_doc("Project", project), None, ACTIVE_PROJECT_PARTICIPANTS)


def can_read(doctype, name, user):
    return bool(name and frappe.db.exists(doctype, name)
                and frappe.has_permission(doctype, "read", doc=name, user=user))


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
    if not enabled() or not can_read("Project", project, user):
        frappe.throw(_("The selected project is unavailable."), frappe.PermissionError)
    return [{"id": user, "label": frappe.db.get_value("User", user, "full_name")}
            for user in _members(project)]


@frappe.whitelist(methods=["POST"])
def link_meeting(booking: str, meeting_notes: str):
    from dinext_booking.api.v1.bookings import get
    from dinext_booking.reservations import require_booking

    user = actor()
    get(booking)
    b, _, _ = require_booking(user, booking, mutate=True, lock=True)
    if not enabled() or not can_read("Meeting Notes", meeting_notes, user):
        frappe.throw(_("The selected meeting notes are unavailable."), frappe.PermissionError)
    notes = frappe.get_doc("Meeting Notes", meeting_notes)
    if notes.project and not can_read("Project", notes.project, user):
        frappe.throw(_("The selected project is unavailable."), frappe.PermissionError)
    if b.project and notes.project != b.project:
        frappe.throw(_("The meeting notes must belong to the booking's project."))
    name = frappe.db.exists("DN Booking Meeting Link", {"booking": b.name, "meeting_notes": notes.name})
    return name or insert("DN Booking Meeting Link", booking=b.name, meeting_notes=notes.name).name


@frappe.whitelist(methods=["GET"])
def booking_materials(booking: str):
    from dinext_booking.api.v1.bookings import get

    user = actor()
    get(booking)
    result = {"meeting_notes": [], "documents": [], "can_link_meeting": False}
    if not enabled():
        return result
    record = frappe.get_doc("DN Booking", booking)
    contexts = []
    if can_read("Project", record.project, user):
        contexts.append(("Project", record.project))
    elif record.project:
        return result
    result["can_link_meeting"] = record.organizer == user and frappe.has_permission("Meeting Notes", "read")
    for name in frappe.get_all("DN Booking Meeting Link", filters={"booking": booking},
                               pluck="meeting_notes", order_by="creation"):
        if not can_read("Meeting Notes", name, user):
            continue
        project = frappe.db.get_value("Meeting Notes", name, "project")
        if (project and not can_read("Project", project, user)) or (record.project and project != record.project):
            continue
        result["meeting_notes"].append(name)
        contexts.append(("Meeting Notes", name))
    if contexts and "dinext_dms" in frappe.get_installed_apps():
        from dinext_dms.access import check_target
        from dinext_dms.api import list_documents

        documents = {}
        for doctype, name in contexts:
            if not check_target(doctype, name, user=user):
                continue
            for item in list_documents(scope="related", target_doctype=doctype, target_name=name)["items"]:
                documents[item["name"]] = {"document": item["document"], "revision": item["name"],
                                            "title": item["title"]}
        result["documents"] = list(documents.values())
    return result
