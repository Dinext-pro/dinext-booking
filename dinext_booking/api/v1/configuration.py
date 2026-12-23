import frappe

from dinext_booking.access import Access
from dinext_booking.catalog import allowed_locations, favorites, policy_for
from dinext_booking.core import actor, settings
from dinext_booking.i18n import client_dictionary


@frappe.whitelist(methods=["GET"])
def get_capabilities():
    return _capabilities(Access(actor()))


def _capabilities(access):
    config = settings()
    return {"operations": sorted(access.operations) if access.operations else [],
            "administrator": bool(access.is_config_admin), "calendar": bool(config.enable_calendar),
            "projects": bool(config.enable_projects and "dinext_projects" in frappe.get_installed_apps())}


def portal_context(user):
    access = Access(user)
    return {"locations": allowed_locations(access), "preferences": favorites(access),
            "capabilities": _capabilities(access), "messages": client_dictionary()}


@frappe.whitelist(methods=["GET"])
def get_effective_policy(resource: str):
    return policy_for(Access(actor()), resource)


@frappe.whitelist(methods=["GET"])
def get_preferences():
    return favorites(Access(actor()))


@frappe.whitelist(methods=["POST"])
def save_preferences(values):
    return favorites(Access(actor()), values=values)


@frappe.whitelist(methods=["GET"])
def get_client_messages():
    actor()
    return client_dictionary()
