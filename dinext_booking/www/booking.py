from urllib.parse import urlencode

import frappe
from frappe.sessions import get_csrf_token

from dinext_booking.api.v1.configuration import portal_context
from dinext_booking.core import actor
from dinext_booking.i18n import _

no_cache = 1


def desk_route(path, args):
    """Carry only supported booking targets across the Website / Desk boundary."""
    params = {key: args[key] for key in ("location", "event", "project", "asset") if args.get(key)}
    section, _, identifier = path.strip("/").split("/", 1)[-1].partition("/")
    if section in {"reservation", "resource"} and identifier:
        params[section] = identifier
    elif section in {"my", "assignments", "equipment", "favorites", "waitlist"}:
        params["view"] = section
    return "/app/resource-booking" + ("?" + urlencode(params) if params else "")


def get_context(context):
    context.no_cache = 1
    context.title = _("My Bookings")
    if frappe.session.user == "Guest":
        target = frappe.request.full_path.removesuffix("?")
        frappe.local.flags.redirect_location = "/login?" + urlencode({"redirect-to": target})
        raise frappe.Redirect(302)
    user = actor()
    if frappe.get_cached_value("User", user, "user_type") == "System User":
        frappe.local.flags.redirect_location = desk_route(frappe.request.path, frappe.request.args)
        raise frappe.Redirect(302)
    context.booking_initial = portal_context(user)
    context.booking_csrf = get_csrf_token()
    context.no_breadcrumbs = 1
