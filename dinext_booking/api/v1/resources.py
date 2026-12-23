from collections import defaultdict

import frappe
from dinext_booking.i18n import _

from dinext_booking.access import Access
from dinext_booking.catalog import capabilities, project_feature, project_resource, type_features, visible_resources
from dinext_booking.core import actor, command, insert, json_value


@frappe.whitelist(methods=["GET"])
def search(location: str, resource_type: str | None = None, capacity: int = 0, features=None, q: str = ""):
    scope = Access(actor())
    rows = visible_resources(scope, location, resource_type, capacity=capacity, include_description=True)
    conditions = json_value(features or "{}", expected=dict)
    specs = {category: type_features(category) for category in {row.resource_type for row in rows}}
    feature_values = defaultdict(list)
    feature_resources = [row.name for row in rows if specs[row.resource_type]]
    if feature_resources:
        for value in frappe.get_all("DN Resource Feature Value", filters={
            "parent": ("in", feature_resources), "parenttype": "DN Resource", "parentfield": "features",
        }, fields=["parent", "feature", "value"], order_by="idx asc"):
            feature_values[value.parent].append(value)
    result, definitions = [], {}
    for resource in rows:
        category = specs[resource.resource_type]
        record = project_resource(resource, scope, feature_specs=category, feature_values=feature_values[resource.name])
        if q and q.casefold() not in f"{record['label']} {record['code']}".casefold():
            continue
        values = {r["id"]: r["value"] for r in record["features"]}
        for field in category.values():
            if field.filterable:
                definitions[field.feature] = project_feature(field)
        if all(key in values and (value in values[key] if isinstance(values[key], list) else value == values[key])
               for key, value in conditions.items()):
            result.append(record)
    return {"resources": result, "filters": list(definitions.values())}


@frappe.whitelist(methods=["POST"])
def bulk_create(location: str, resource_type: str, items, request_id: str):
    scope = Access(actor())
    scope.require("Manage Resources", location)
    records = json_value(items, expected=list)
    if not 0 < len(records) <= 250 or "Map" not in capabilities(resource_type):
        frappe.throw(_("Select a mapped type and a valid number of resources."))

    def perform():
        return [{"name": doc.name, "label": doc.display_name} for doc in [
            insert("DN Resource", resource_code=row["code"], display_name=row.get("label") or row["code"],
                   resource_type=resource_type, booking_location=location, enabled=1, operational_status="Active")
            for row in records
        ]]
    return command("bulk_resources", scope.user, request_id, [location, resource_type, records], perform)


@frappe.whitelist(methods=["GET"])
def get_qr(resource: str):
    from io import BytesIO
    from urllib.parse import quote
    import pyqrcode

    scope = Access(actor())
    doc = frappe.get_doc("DN Resource", resource)
    scope.require("Manage Resources", doc.booking_location, doc)
    if "QR" not in capabilities(doc.resource_type):
        frappe.throw(_("Enable QR for this resource type."))
    target = frappe.utils.get_url("/booking/resource/" + quote(doc.qr_token,safe=""))
    output = BytesIO()
    pyqrcode.create(target).svg(output,scale=4,quiet_zone=4)
    frappe.local.response.update({"filename": "booking-qr.svg", "filecontent":output.getvalue(),
                                  "type":"download","display_content_as":"inline"})
