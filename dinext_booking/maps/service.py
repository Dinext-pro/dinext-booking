import subprocess
import sys
from io import BytesIO

import frappe
from dinext_booking.i18n import _
from frappe.core.doctype.file.file import insert_managed_file
from PIL import Image
from pypdf.errors import PdfReadError

from dinext_booking.core import change, fail, insert, json_value, now, row, save, settings, stable_json
from dinext_booking.catalog import capabilities, location_tree, visible_resources
from dinext_booking.policies import locations
from .geometry import check_geometry, validate_interactive_overlap

PUBLISHED = "Published"
DRAFT = "Draft"
OBJECT_FIELDS = (
    "object_key", "resource", "zone", "shape", "x", "y", "width", "height", "rotation", "label", "layer_key",
)


def _project(shape):
    data = {key: shape.get(key) for key in OBJECT_FIELDS}
    data["points"] = json_value(shape.get("points") or "[]", expected=list)
    data["label"] = _(data["label"], context="Dinext Booking plan label") if data.get("label") else ""
    return data


def background_url(name, editor=False):
    from urllib.parse import urlencode
    return "/api/method/dinext_booking.api.v1.maps.get_background?" + urlencode({
        "plan": name, "editor": "1" if editor else "0",
    })


def plan_projection(doc, scope, *, editor=False):
    if editor:
        scope.require("Edit Map", doc.booking_location)
        permitted = None
    else:
        scope.require("View", doc.booking_location)
        permitted = {r.name for r in visible_resources(scope, doc.booking_location)}
    output = []
    hidden_layers = {r.layer_key for r in doc.layers if not r.visible and not editor}
    for shape in doc.objects:
        if shape.layer_key in hidden_layers:
            continue
        if permitted is not None and (
            shape.resource and shape.resource not in permitted or shape.zone and not scope.can("View", shape.zone)
        ):
            continue
        output.append(_project(shape))
    result = {
        "id": doc.name, "label": doc.display_name, "revision": doc.revision, "status": doc.status,
        "width": doc.width, "height": doc.height, "schema_version": doc.schema_version,
        "background": background_url(doc.name, editor) if doc.background_file else None,
        "objects": output, "processing_state": doc.processing_state,
        "layers": [{"id": r.layer_key, "label": r.label, "order": r.sort_order, "visible": bool(r.visible)}
                   for r in doc.layers if r.layer_key not in hidden_layers],
    }
    if editor:
        result["can_publish"] = scope.can("Publish Map", doc.booking_location)
        result["can_create_resources"] = scope.can("Manage Resources", doc.booking_location)
    return result


def published(scope, profile):
    scope.require("View", profile)
    name = frappe.db.get_value("DN Booking Location", profile, "active_floor_plan")
    if not name:
        return None
    plan = _read_plan(name, "display_name", "revision", "width", "height", "schema_version", "processing_state")
    children = {"parent": name, "parenttype": "DN Floor Plan"}
    plan.objects = frappe.get_all("DN Plan Object", filters={**children, "parentfield": "objects"},
                                  fields=[*OBJECT_FIELDS, "points"], order_by="idx asc")
    plan.layers = frappe.get_all("DN Plan Layer", filters={**children, "parentfield": "layers"},
                                 fields=["layer_key", "label", "sort_order", "visible"], order_by="idx asc")
    return plan_projection(plan, scope)


def _read_plan(name, *fields):
    plan = frappe.db.get_value("DN Floor Plan", name, ["name", "booking_location", "status", "background_file", *fields],
                               as_dict=True)
    if not plan:
        frappe.throw(_("The requested plan is unavailable."), frappe.DoesNotExistError)
    return plan


def drafts(scope, profile):
    scope.require("Edit Map", profile)
    return frappe.get_all("DN Floor Plan", filters={"booking_location": profile},
                          fields=["name", "status", "display_name", "revision", "processing_state"],
                          order_by="modified desc", limit=100)


def start_draft(scope, profile, label=None):
    scope.require("Edit Map", profile)
    location = row("DN Booking Location", profile)
    data = {"display_name": label or _("Floor plan"), "booking_location": profile,
            "status": DRAFT, "revision": 1, "processing_state": "Empty"}
    if location.active_floor_plan:
        old = frappe.get_doc("DN Floor Plan", location.active_floor_plan)
        data.update({key: old.get(key) for key in ("background_file", "width", "height", "schema_version", "processing_state")})
        data["base_plan"] = old.name
        data["objects"] = [{**_project(item), "label": item.label,
                           "points": item.points or "[]"} for item in old.objects]
        data["layers"] = [{k: v.get(k) for k in ("layer_key", "label", "sort_order", "visible")} for v in old.layers]
    doc = insert("DN Floor Plan", **data)
    return plan_projection(doc, scope, editor=True)


def require_draft(scope, name, revision):
    lock = row("DN Floor Plan", name)
    scope.require("Edit Map", lock.booking_location)
    if lock.status != DRAFT or lock.revision != int(revision):
        fail("STALE_PLAN", _("This plan changed. Reload it before continuing."))
    return frappe.get_doc("DN Floor Plan", name, for_update=True)


def validate_objects(doc, objects, layers, *, publishing=False):
    if len(objects) > settings().max_draft_objects or len(layers) > settings().max_draft_objects:
        frappe.throw(_("This plan exceeds the object limit."))
    layer_rows = []
    layer_keys = set()
    for index, layer in enumerate(layers):
        key = layer.get("id")
        if not isinstance(key, str) or not key or len(key) > 140 or key in layer_keys:
            frappe.throw(_("Plan layers require unique identifiers."))
        layer_keys.add(key)
        layer_rows.append({"layer_key": key, "label": str(layer.get("label") or "")[:140],
                           "sort_order": index, "visible": bool(layer.get("visible", True))})
    result = [check_geometry(shape, doc.width or 0, doc.height or 0) for shape in objects]
    if len({item["object_key"] for item in result}) != len(result):
        frappe.throw(_("Plan object identifiers must be unique."))
    mapped = set()
    allowed_places = set(location_tree(doc.booking_location))
    target_ids = {r["resource"] for r in result if r["resource"]}
    resources = {r.name: r for r in frappe.get_all("DN Resource", filters={"name": ("in", target_ids)},
                 fields=["name", "resource_type", "booking_location", "enabled"])} if target_ids else {}
    for item in result:
        shape_id = item["resource"]
        if item["layer_key"] and item["layer_key"] not in layer_keys:
            frappe.throw(_("Select an existing layer for each object."))
        zone = item.get("zone")
        if zone and zone not in allowed_places:
            frappe.throw(_("Plan zones must belong to the location."))
        if not shape_id:
            continue
        resource = resources.get(shape_id)
        if not resource or not resource.enabled or resource.booking_location not in allowed_places or (
            "Map" not in capabilities(resource.resource_type)
        ):
            frappe.throw(_("A mapped resource is unavailable in this location."))
        if shape_id in mapped:
            frappe.throw(_("A resource can only appear once on a plan."))
        mapped.add(shape_id)
    if publishing:
        validate_interactive_overlap(result)
    return result, layer_rows


def save_draft(scope, name, revision, objects, layers):
    doc = require_draft(scope, name, revision)
    data, layer_rows = validate_objects(doc, json_value(objects, expected=list), json_value(layers or "[]", expected=list))
    doc.set("objects", [{**x, "points": stable_json(x["points"])} for x in data])
    doc.set("layers", layer_rows)
    doc.revision += 1
    save(doc)
    return plan_projection(doc, scope, editor=True)


def upload(scope, name, revision, upload_file, page):
    doc = require_draft(scope, name, revision)
    cfg = settings()
    page = int(page)
    if not upload_file or not 1 <= page <= cfg.pdf_page_limit:
        frappe.throw(_("Choose a supported background file and page."))
    limit = min(cfg.upload_limit_mb * 1024 ** 2, 32 * 1024 ** 2)
    content = upload_file.stream.read(limit + 1)
    if not content or len(content) > limit:
        frappe.throw(_("The background file exceeds the upload limit."))
    try:
        file = insert_managed_file(filename=upload_file.filename, content=content,
                                   attached_to_doctype=doc.doctype, attached_to_name=doc.name)
    except PdfReadError:
        frappe.throw(_("The background could not be processed."))
    doc.source_file = file.name
    doc.source_page = page
    doc.processing_state = "Pending"
    doc.revision += 1
    save(doc)
    frappe.enqueue("dinext_booking.maps.service.render", name=doc.name, source=file.name,
                   queue="short", timeout=45, enqueue_after_commit=True)
    return plan_projection(doc, scope, editor=True)


def render(name, source):
    cfg = settings()
    lock = row("DN Floor Plan", name, required=False)
    if not lock or lock.status != DRAFT or lock.source_file != source or lock.processing_state != "Pending":
        return
    try:
        raw = frappe.get_doc("File", source).get_managed_content()
        result = subprocess.run([sys.executable, "-m", "dinext_booking.maps.raster", str(lock.source_page),
                                 str(min(cfg.raster_max_side, 5000)), str(cfg.pdf_page_limit),
                                 str(min(cfg.upload_limit_mb * 1024 ** 2, 32 * 1024 ** 2))],
                                input=raw, capture_output=True, check=True, timeout=15)
        with Image.open(BytesIO(result.stdout)) as image:
            width, height = image.size
    except (OSError, subprocess.SubprocessError, frappe.ValidationError):
        change("DN Floor Plan", name, processing_state="Failed", revision=lock.revision + 1)
        return
    prepared = insert_managed_file(filename="floor-plan.png", content=result.stdout,
                                  attached_to_doctype="DN Floor Plan", attached_to_name=name)
    change("DN Floor Plan", name, processing_state="Ready", background_file=prepared.name,
           width=width, height=height, revision=lock.revision + 1)


def publish(scope, name, revision, *, restore=False):
    location = frappe.db.get_value("DN Floor Plan", name, "booking_location")
    if not location:
        frappe.throw(_("The requested plan is unavailable."), frappe.PermissionError)
    scope.require("Publish Map", location)
    profile = row("DN Booking Location", location)
    lock = row("DN Floor Plan", name)
    doc = frappe.get_doc("DN Floor Plan", name, for_update=True)
    if doc.revision != int(revision) or doc.status != ("Archived" if restore else DRAFT):
        fail("STALE_PLAN", _("This plan changed. Reload it before continuing."))
    if doc.processing_state != "Ready" or not doc.background_file:
        fail("PLAN_BACKGROUND", _("Upload a valid background before publishing."))
    validate_objects(doc, [_project(item) for item in doc.objects],
                     [{"id": l.layer_key, "label": l.label, "visible": l.visible} for l in doc.layers],
                     publishing=True)
    if profile.active_floor_plan:
        row("DN Floor Plan", profile.active_floor_plan)
        change("DN Floor Plan", profile.active_floor_plan, status="Archived")
    change("DN Floor Plan", name, status=PUBLISHED, published_at=now(), published_by=scope.user,
           revision=lock.revision + 1)
    change("DN Booking Location", profile.name, active_floor_plan=name)
    frappe.clear_document_cache("DN Booking Location", profile.name)
    frappe.publish_realtime("dinext_booking_map_published", {}, after_commit=True)
    return {"id": name, "status": PUBLISHED, "revision": lock.revision + 1}


def get_background(scope, name, editor=False):
    doc = _read_plan(name)
    if editor:
        scope.require("Edit Map", doc.booking_location)
    else:
        scope.require("View", doc.booking_location)
        if doc.status != PUBLISHED or frappe.db.get_value("DN Booking Location", doc.booking_location,
                                                           "active_floor_plan") != doc.name:
            frappe.throw(_("The requested plan is unavailable."), frappe.PermissionError)
    if not doc.background_file:
        frappe.throw(_("The requested plan is unavailable."), frappe.DoesNotExistError)
    frappe.local.response.update({"filename": "floor-plan.png", "filecontent":
                                  frappe.get_doc("File", doc.background_file).get_managed_content(),
                                  "type": "download", "display_content_as": "inline"})
