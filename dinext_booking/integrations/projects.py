"""Project membership is provided by Dinext Projects when installed."""

import frappe
from dinext_booking.i18n import _
from frappe.utils import getdate

from dinext_booking.core import actor, insert, settings

TABLE = "Project Team Details"


def enabled():
    return settings().enable_projects and "dinext_projects" in frappe.get_installed_apps()


def _project_rows(projects=None, member=None):
    fields = ["parent", "pt_participant", "pt_participant_type"]
    meta = frappe.get_meta(TABLE)
    date_fields = [k for k in ("pt_from_date", "pt_to_date") if meta.has_field(k)]
    filters = {"parenttype": "Project"}
    if projects:
        filters["parent"] = ("in", projects)
    if member:
        filters["pt_participant"] = member
    data = frappe.get_all(TABLE, filters=filters, fields=fields + date_fields)
    day = getdate()
    return [r for r in data if r.pt_participant_type in (None, "", "User") and (
        not r.get("pt_from_date") or r.pt_from_date <= day
    ) and (not r.get("pt_to_date") or r.pt_to_date >= day)]


def my_projects(user):
    if not enabled():
        return set()
    return {r.parent for r in _project_rows(member=user)
            if frappe.has_permission("Project", "read", doc=r.parent, user=user)}


@frappe.whitelist(methods=["GET"])
def team(project: str):
    user = actor()
    if not enabled() or not frappe.has_permission("Project", "read", doc=project, user=user):
        frappe.throw(_("The selected project is unavailable."), frappe.PermissionError)
    return [{"id": u, "label": frappe.db.get_value("User", u, "full_name")} for u in sorted({
        row.pt_participant for row in _project_rows([project])
        if row.pt_participant and frappe.db.exists("User", {"name": row.pt_participant, "enabled": 1})
    })]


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
