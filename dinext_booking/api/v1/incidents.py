import frappe

from dinext_booking.access import Access
from dinext_booking.core import actor, command, insert, row
from dinext_booking.i18n import _
from dinext_booking.integrations.helpdesk import create_ticket


@frappe.whitelist(methods=["POST"])
def create(resource: str, description: str, request_id: str):
    who = actor()

    def perform():
        current = row("DN Resource", resource)
        Access(who).require("View", current.booking_location, current)
        text = description.strip()[:2000]
        if not text:
            frappe.throw(_("Describe the problem before sending the report."))
        incident = insert("DN Resource Incident", resource=resource, reported_by=who, description=text, status="Open")
        return {"incident": incident.name, "ticket": create_ticket(incident)}
    return command("incident", who, request_id, [resource, description], perform)
