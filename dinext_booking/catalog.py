"""Read model for configurable resources."""

import math

import frappe
from dinext_booking.i18n import _

from .access import Access
from .core import actor, iso, json_value
from .policies import effective, location_timezone, locations


def capabilities(name):
    return _capabilities(frappe.get_cached_doc("DN Resource Type", name))


def _capabilities(doc):
    return frozenset(row.capability for row in doc.capabilities) if doc.enabled else frozenset()


def type_features(resource_type):
    result = {}
    for row in frappe.get_all("DN Resource Type Feature", filters={"resource_type": resource_type},
                              fields=["feature", "required", "filterable"], order_by="sort_order asc, name asc"):
        doc = frappe.get_cached_doc("DN Resource Feature", row.feature)
        if doc.enabled:
            row.update(display_name=doc.display_name, value_type=doc.value_type, uom=doc.uom,
                       options=[{"value": v.value, "label": _(v.label, context=f"Dinext Booking feature {doc.name}")}
                                for v in doc.values])
            result[row.feature] = row
    return result


def coerce_feature(feature, value):
    tag = feature.value_type
    try:
        if tag == "Boolean" and str(value).lower() in {"0", "1", "true", "false"}:
            return str(value).lower() in {"1", "true"}
        if tag == "Integer":
            return int(value)
        if tag == "Decimal":
            result = float(value)
            if math.isfinite(result):
                return result
        if tag == "Text" and isinstance(value, str) and len(value) <= 140:
            return value
        options = {row["value"] for row in feature.options}
        if tag == "Choice" and value in options:
            return value
        if tag == "Multiple Choice":
            values = json_value(value, expected=list)
            if all(isinstance(entry, str) and entry in options for entry in values):
                return values
    except (TypeError, ValueError):
        pass
    frappe.throw(_("Invalid resource characteristic value."))


def project_feature(feature):
    return {"id": feature.feature, "label": _(feature.display_name, context="Dinext Booking characteristics"),
            "type": feature.value_type, "uom": feature.uom, "required": bool(feature.required),
            "filterable": bool(feature.filterable), "options": feature.options}


def resource_label(name, display_name):
    return _(display_name, context=f"Dinext Booking resource {name}")


def project_resource_type(name):
    category = frappe.get_cached_doc("DN Resource Type", name)
    return {"type_label": _(category.display_name, context="Dinext Booking resource types"),
            "capabilities": sorted(_capabilities(category))}


def project_resource(resource, scope=None, *, feature_specs=None, feature_values=(), category=None, can_book=None):
    scope = scope or Access(actor())
    category = category if category is not None else project_resource_type(resource.resource_type)
    result = {
        "id": resource.name, "code": resource.resource_code,
        "label": resource_label(resource.name, resource.display_name),
        "type": resource.resource_type, "type_label": category["type_label"],
        "location": resource.booking_location, "capacity": resource.capacity or 0,
        "capabilities": list(category["capabilities"]),
        "can_book": scope.can("Book", resource.booking_location, resource) if can_book is None else can_book,
    }
    if feature_specs is not None:
        result["features"] = [
            {**project_feature(feature_specs[row.feature]), "value": coerce_feature(feature_specs[row.feature], row.value)}
            for row in feature_values if row.feature in feature_specs
        ]
        result["description"] = resource.description
        if "Handover" in result["capabilities"]:
            result["pickup_location"] = _location_label(resource.pickup_location, scope)
    return result


def _location_label(location, scope):
    if location and scope.can("View", location):
        return _(location, context="Dinext Booking location")
    return None


def allowed_locations(scope):
    result = []
    uploaded = frappe.get_all("DN Booking Location", filters={"enabled": 1}, fields=[
        "name", "location", "location_type", "company", "active_floor_plan",
    ], order_by="location asc")
    visible = {profile.name for profile in uploaded if scope.can("View", profile.name)}
    permitted = set(visible)
    remaining = [profile.name for profile in uploaded if profile.name not in visible]
    if remaining and any(rule.operation == "View" and rule.effect == "Allow" and (rule.resource or rule.resource_type)
                         for rule in scope.grants):
        for resource in frappe.get_all("DN Resource", filters={"enabled": 1, "booking_location": ("in", remaining)},
                                       fields=["name", "resource_type", "booking_location"]):
            if resource.booking_location not in permitted and scope.can("View", resource.booking_location, resource):
                permitted.add(resource.booking_location)
    for profile in uploaded:
        if profile.name not in permitted:
            continue
        result.append({"id": profile.name, "label": _(profile.location, context="Dinext Booking location"),
                       "type": profile.location_type,
                       "timezone": location_timezone(profile.name, ancestors=scope.ancestors(profile.name)),
                       "has_plan": bool(profile.active_floor_plan and profile.name in visible)})
    return result


def location_tree(name):
    profile = frappe.get_cached_doc("DN Booking Location", name)
    root = frappe.get_cached_doc("Location", profile.location)
    physical = frappe.get_all("Location", filters={"lft": (">=",root.lft), "rgt": ("<=",root.rgt)}, pluck="name")
    return frappe.get_all("DN Booking Location", filters={"location": ("in",physical),"enabled":1}, pluck="name")


def visible_resources(scope, location, resource_type=None, *, capacity=0, limit=None, include_description=False):
    if not frappe.db.exists("DN Booking Location", location):
        scope.require("View", location)
        return []
    places = location_tree(location)
    filters = {"booking_location": ("in", places), "enabled": 1}
    if resource_type:
        filters["resource_type"] = resource_type
    if capacity:
        filters["capacity"] = (">=", capacity)
    fields = [
        "name", "resource_code", "display_name", "resource_type", "booking_location", "capacity",
        "operational_status", "asset", "pickup_location", "policy", "enabled",
    ]
    if include_description:
        fields.append("description")
    records = frappe.get_all("DN Resource", filters=filters, fields=fields, order_by="display_name asc")
    visible = viewable_resources(scope, records)
    return visible[:limit] if limit else visible


def viewable_resources(scope, records):
    enabled = {category for category in {r.resource_type for r in records}
               if frappe.get_cached_value("DN Resource Type", category, "enabled")}
    candidates = [resource for resource in records if resource.resource_type in enabled]
    permitted = scope.permitted_resources("View", candidates)
    return [resource for resource in candidates if resource.name in permitted]


def resource_document_read(doc, ptype=None, user=None, **kwargs):
    scope = Access(user or frappe.session.user)
    if ptype not in ("read", "select", "report", "export") or scope.is_config_admin:
        return None
    return scope.can("View", doc.booking_location, doc)


def resource_query(user=None, **kwargs):
    scope = Access(user or frappe.session.user)
    if scope.is_config_admin:
        return ""
    records = frappe.get_all("DN Resource", fields=["name", "booking_location", "resource_type"])
    hierarchy = {location: locations(location) for location in {record.booking_location for record in records}}
    names = [record.name for record in records if scope.can(
        "View", record.booking_location, record, ancestors=hierarchy[record.booking_location]
    )]
    resource = frappe.qb.DocType("DN Resource")
    condition = resource.name.isin(names) if names else resource.name.isnull()
    return condition.get_sql(quote_char="`", with_namespace=True)


def favorites(scope, *, values=None):
    from frappe.model.utils.user_settings import get_user_settings, update_user_settings
    raw = json_value(get_user_settings("DN Resource"), expected=dict)
    saved = raw.get("dinext_booking", {}) if isinstance(raw.get("dinext_booking"), dict) else {}
    if values is not None:
        values = json_value(values, expected=dict)
    source = values if values is not None else saved
    result = {"favorites": []}
    names = source.get("favorites")
    if isinstance(names, list):
        names = list(dict.fromkeys(x for x in names[:250] if isinstance(x, str)))
        if names:
            for resource in frappe.get_all("DN Resource", filters={"name": ("in", names), "enabled": 1},
                                           fields=["name", "resource_type", "booking_location"]):
                if scope.can("View", resource.booking_location, resource):
                    result["favorites"].append(resource.name)
    location = source.get("location")
    if isinstance(location, str) and frappe.db.exists("DN Booking Location", location) and scope.can("View", location):
        result["location"] = location
    if source.get("view") in ("map", "list", "schedule", "calendar"):
        result["view"] = source["view"]
    if isinstance(source.get("type"), str) and frappe.db.exists("DN Resource Type", source["type"]):
        result["type"] = source["type"]
    if values is not None:
        update_user_settings("DN Resource", {"dinext_booking": result})
    return result


def policy_for(scope, name):
    doc = frappe.get_doc("DN Resource", name)
    scope.require("View", doc.booking_location, doc)
    result = effective(doc, include_sources=scope.can("Manage Resources", doc.booking_location, doc))
    if "values" not in result:
        result.pop("groups", None)
    else:
        source_ids = set(result["sources"].values()) - {"default"}
        result["source_labels"] = {row.name: row.display_name for row in frappe.get_all(
            "DN Booking Policy", filters={"name": ("in", source_ids)}, fields=["name", "display_name"]
        )} if source_ids else {}
    return result


def can_open():
    try:
        return bool(Access(actor()).operations) or frappe.session.user == "Administrator"
    except frappe.PermissionError:
        return False
