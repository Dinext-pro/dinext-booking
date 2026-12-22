import frappe
from dinext_booking.i18n import _
from frappe.sessions import get_csrf_token

from dinext_booking.core import actor

no_cache = 1


def get_context(context):
    context.no_cache = 1
    context.title = _("Booking")
    actor()
    context.booking_csrf = get_csrf_token()
    context.no_breadcrumbs = 1
