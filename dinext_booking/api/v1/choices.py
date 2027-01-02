"""Choice queries for native Desk controls and the booking portal."""

from html import escape

import frappe

from dinext_booking.access import Access
from dinext_booking.availability import CUSTODY
from dinext_booking.catalog import capabilities, resource_label, type_features, visible_resources
from dinext_booking.core import actor
from dinext_booking.i18n import _
from dinext_booking.policies import defaults, effective, location_timezone
from dinext_booking.reporting import can_open_report


def _page(rows, txt, start, page_len):
    term = (txt or "").strip().casefold()
    matches = [row for row in rows if any(term in str(value).casefold() for value in row)]
    return [(name, escape(label)) for name, label in matches[max(0, start):max(0, start) + min(100, page_len)]]


def _custody_resource(scope, item, capability):
    position = frappe.db.get_value("DN Booking Item", item, ["resource", "status"], as_dict=True)
    if not position or position.status not in CUSTODY:
        return None
    resource = frappe.get_cached_doc("DN Resource", position.resource)
    if resource.current_holder and scope.can("Operate", resource.booking_location, resource) and (
        capability in capabilities(resource.resource_type)
    ):
        return resource
    return None


def _locations(scope, kind=None, editor=False, item=None):
    resource = _custody_resource(scope, item, "Relocation") if item else None
    if item and not resource:
        return []
    profiles = frappe.get_all("DN Booking Location", filters={"enabled": 1},
                              fields=["name", "location"], order_by="location asc")
    result = []
    for profile in profiles:
        name = profile.name
        if editor:
            allowed = scope.can("Edit Map", name)
        elif resource:
            allowed = resource.booking_location == name or scope.can("Operate", name)
        else:
            allowed = can_open_report(scope, name, kind)
        if allowed:
            result.append((name, _(profile.location, context="Dinext Booking location")))
    return result


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def locations(doctype, txt, searchfield, start, page_len, filters=None, **kwargs):
    if doctype != "DN Booking Location":
        return []
    scope = Access(actor())
    filters = frappe._dict(filters or {})
    if filters.context == "move" and not filters.item:
        return []
    return _page(_locations(scope, kind=filters.kind, editor=filters.context == "editor",
                            item=filters.item if filters.context == "move" else None), txt, start, page_len)


@frappe.whitelist(methods=["GET"])
def location_options(context: str, kind: str | None = None):
    if context not in ("editor", "reports"):
        return []
    return [{"id": name, "label": label, "timezone": location_timezone(name)}
            for name, label in _locations(Access(actor()), kind=kind, editor=context == "editor")]


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def resource_types(doctype, txt, searchfield, start, page_len, filters=None, **kwargs):
    scope = Access(actor())
    location = (filters or {}).get("location")
    if doctype != "DN Resource Type" or not location or not scope.can("View Reports", location):
        return []
    resources = visible_resources(scope, location)
    permitted = scope.permitted_resources("View Reports", resources)
    names = {r.resource_type for r in resources if r.name in permitted}
    if not names:
        return []
    types = frappe.get_all(doctype, filters={"name": ("in", names)}, fields=["name", "display_name"],
                           order_by="display_name asc")
    return _page([(row.name, _(row.display_name, context="Dinext Booking resource types")) for row in types],
                 txt, start, page_len)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def mapped_resources(doctype, txt, searchfield, start, page_len, filters=None, **kwargs):
    scope = Access(actor())
    location = (filters or {}).get("location")
    if doctype != "DN Resource" or not location or not scope.can("Edit Map", location):
        return []
    return _page([
        (row.name, resource_label(row.name, row.display_name)) for row in visible_resources(scope, location)
        if "Map" in capabilities(row.resource_type)
    ], txt, start, page_len)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def map_resource_types(doctype, txt, searchfield, start, page_len, filters=None, **kwargs):
    scope = Access(actor())
    location = (filters or {}).get("location")
    if doctype != "DN Resource Type" or not location or not scope.can("Edit Map", location):
        return []
    types = frappe.get_all(doctype, filters={"enabled": 1}, fields=["name", "display_name"],
                           order_by="display_name asc")
    return _page([(row.name, _(row.display_name, context="Dinext Booking resource types"))
                  for row in types if "Map" in capabilities(row.name)], txt, start, page_len)


def _recipients(resource, txt, start=0, limit=10, *, booking=False, project_members=None):
    term = (txt or "").strip()
    if len(term) < 2 and not project_members:
        return []
    if booking and (
        "Group Booking" not in capabilities(resource.resource_type) or not effective(resource)["allow_group"]
    ):
        return []
    place = resource.booking_location
    # Match names in the database, then apply the functional eligibility checks
    # before paging, since only a subset of users can receive a given resource.
    pattern = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    filters = [["enabled", "=", 1], ["name", "!=", "Guest"]]
    if project_members:
        filters.append(["name", "in", project_members])
    name_match = {"name": ("like", pattern), "full_name": ("like", pattern)} if term else None
    users = frappe.get_all("User", filters=filters, or_filters=name_match,
                           fields=["name", "full_name"], order_by="full_name asc, name asc")
    matches = []
    for user in users:
        other = Access(user.name)
        if other.can("Book", place, resource) and (not booking or other.can("View", place, resource)):
            matches.append((user.name, user.full_name))
            if len(matches) >= start + limit:
                break
    return matches[start:start + limit]


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def equipment_recipients(doctype, txt, searchfield, start, page_len, filters=None, **kwargs):
    scope = Access(actor())
    item = (filters or {}).get("item")
    if doctype != "User" or not item:
        return []
    resource = _custody_resource(scope, item, "Transfer")
    if not resource:
        return []
    current = resource.current_location or resource.pickup_location or resource.booking_location
    if current != resource.booking_location and not scope.can("Operate", current):
        return []
    return [(name, escape(label or "")) for name, label in
            _recipients(resource, txt, max(0, start), min(30, page_len))]


@frappe.whitelist(methods=["GET"])
def booking_recipients(resource: str, q: str = "", project: str | None = None):
    scope = Access(actor())
    doc = frappe.get_cached_doc("DN Resource", resource)
    if not doc.enabled or not all(scope.can(action, doc.booking_location, doc)
                                  for action in ("View", "Book for Others")):
        return []
    members = None
    if project and not q.strip():
        from dinext_booking.integrations.projects import team
        members = [member["id"] for member in team(project)]
    return [{"id": name, "label": label} for name, label in
            _recipients(doc, q, booking=True, project_members=members)]


def _booleans():
    return [{"value": "1", "label": _("Yes")}, {"value": "0", "label": _("No")}]


@frappe.whitelist(methods=["GET", "POST"])
def policy_values(setting: str | None = None, mode: str | None = None):
    frappe.has_permission("DN Booking Policy", "write", throw=True)
    return _booleans() if mode != "Disable" and isinstance(defaults().get(setting), bool) else []


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def resource_features(doctype, txt, searchfield, start, page_len, filters=None, **kwargs):
    frappe.has_permission("DN Resource", "write", throw=True)
    resource_type = (filters or {}).get("resource_type")
    if doctype != "DN Resource Feature" or not resource_type:
        return []
    return _page([(name, _(feature.display_name, context="Dinext Booking characteristics"))
                  for name, feature in type_features(resource_type).items()], txt, start, page_len)


@frappe.whitelist(methods=["GET", "POST"])
def feature_values(resource_type: str | None = None, feature: str | None = None):
    frappe.has_permission("DN Resource", "write", throw=True)
    definition = type_features(resource_type).get(feature) if resource_type and feature else None
    if not definition:
        return {"type": None, "options": []}
    if definition.value_type == "Boolean":
        options = _booleans()
    elif definition.value_type in ("Choice", "Multiple Choice"):
        options = [{"value": option["value"], "label": escape(option["label"])} for option in definition.options]
    else:
        options = []
    return {"type": definition.value_type, "options": options}


@frappe.whitelist(methods=["POST"])
def feature_value_options(resource_type: str | None = None, feature: str | None = None):
    definition = feature_values(resource_type, feature)
    return [] if definition["type"] == "Multiple Choice" else definition["options"]


@frappe.whitelist(methods=["GET", "POST"])
def raven_bots(txt: str = ""):
    frappe.has_permission("DN Booking Settings", "write", throw=True)
    if "raven" not in frappe.get_installed_apps() or not (
        frappe.has_permission("Raven Bot", "select") or frappe.has_permission("Raven Bot", "read")
    ):
        return []
    pattern = "%" + txt.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    bots = frappe.get_list("Raven Bot", or_filters={"name": ("like", pattern), "bot_name": ("like", pattern)},
                           fields=["name", "bot_name"], order_by="bot_name asc", page_length=30)
    return [{"value": bot.name, "label": escape(bot.bot_name)} for bot in bots]
