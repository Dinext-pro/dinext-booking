"""The optional ticket workflow remains in Helpdesk."""

import frappe
from frappe.utils import escape_html

from dinext_booking.core import change, settings
from dinext_booking.i18n import _


def enabled():
    return settings().enable_helpdesk and "helpdesk" in frappe.get_installed_apps()


def create_ticket(incident):
    if not enabled():
        return None
    frappe.db.savepoint("dn_incident_ticket")
    try:
        from helpdesk.helpdesk.doctype.hd_ticket.api import new
        name = new({"subject": _("Resource issue"), "description": escape_html(incident.description)})["name"]
        change("DN Resource Incident", incident.name, ticket=name)
        return name
    except Exception:
        frappe.db.rollback(save_point="dn_incident_ticket")
        frappe.log_error(title=_("Booking issue could not be sent to Helpdesk."))
        return None
