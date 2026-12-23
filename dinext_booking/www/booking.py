from urllib.parse import urlencode

import frappe
from dinext_booking.i18n import _
from frappe.sessions import get_csrf_token

from dinext_booking.api.v1.configuration import portal_context
from dinext_booking.core import actor

no_cache = 1


def get_context(context):
    context.no_cache = 1
    context.title = _("Booking")
    if frappe.session.user == "Guest":
        frappe.local.flags.redirect_location = "/login?" + urlencode({"redirect-to":frappe.request.path})
        raise frappe.Redirect
    context.booking_initial = portal_context(actor())
    context.booking_csrf = get_csrf_token()
    context.no_breadcrumbs = 1
