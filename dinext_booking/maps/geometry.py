"""Validate canonical plan geometry before saving or publishing."""

import math

import frappe
from dinext_booking.i18n import _

from dinext_booking.core import json_value

SHAPES = {"rectangle", "polygon", "marker", "text"}
POSITION = ("x", "y", "width", "height", "rotation")


def points_for(shape):
    if shape["shape"] == "polygon":
        return shape["points"]
    if shape["shape"] in {"text", "marker"}:
        return [(shape["x"], shape["y"])]
    x, y, width, height, rotation = (shape.get(k, 0) for k in POSITION)
    angle = math.radians(rotation)
    return [
        (x + a * math.cos(angle) - b * math.sin(angle),
         y + a * math.sin(angle) + b * math.cos(angle))
        for a, b in [(-width / 2, -height / 2), (width / 2, -height / 2),
                     (width / 2, height / 2), (-width / 2, height / 2)]
    ]


def polygon_area(pts):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1])) / 2


def _cross(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def proper_intersection(a, b, c, d):
    return _cross(a, b, c) * _cross(a, b, d) < 0 and _cross(c, d, a) * _cross(c, d, b) < 0


def _inside(point, polygon):
    x, y = point
    inside = False
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        if _cross(a, b, point) == 0 and min(a[0], b[0]) <= x <= max(a[0], b[0]) and min(a[1], b[1]) <= y <= max(a[1], b[1]):
            return False
        if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]:
            inside = not inside
    return inside


def _segments(pts):
    return list(zip(pts, pts[1:] + pts[:1]))


def _bounds(pts):
    xs, ys = zip(*pts)
    return min(xs), max(xs), min(ys), max(ys)


def overlap(a, b):
    lowx, highx, lowy, highy = _bounds(a)
    left, right, top, bottom = _bounds(b)
    if highx <= left or right <= lowx or highy <= top or bottom <= lowy:
        return False
    if {tuple(x) for x in a} == {tuple(x) for x in b}:
        return True
    if any(proper_intersection(s1, s2, t1, t2) for s1, s2 in _segments(a) for t1, t2 in _segments(b)):
        return True
    if any(_inside(p, b) for p in a) or any(_inside(p, a) for p in b):
        return True
    sample = ((max(lowx, left) + min(highx, right)) / 2, (max(lowy, top) + min(highy, bottom)) / 2)
    return _inside(sample, a) and _inside(sample, b)


def _number(value):
    if not isinstance(value, (float, int)) or isinstance(value, bool) or not math.isfinite(value):
        frappe.throw(_("Plan coordinates must be finite numbers."))
    return round(value, 4)


def check_geometry(record, width, height):
    if not isinstance(record, dict) or record.get("shape") not in SHAPES:
        frappe.throw(_("Select a valid shape for the plan object."))
    value = {key: record.get(key) or None for key in ("object_key", "resource", "zone", "layer_key")}
    if not value["object_key"] or any(v is not None and (not isinstance(v, str) or len(v) > 140) for v in value.values()):
        frappe.throw(_("Plan objects require a valid identifier."))
    value["label"] = str(record.get("label") or "")[:140]
    value["shape"] = record["shape"]
    value.update({n: _number(record.get(n) or 0) for n in POSITION})
    value["rotation"] %= 360
    value["points"] = []
    if value["shape"] == "rectangle" and (value["width"] <= 0 or value["height"] <= 0):
        frappe.throw(_("A rectangle must have positive dimensions."))
    if value["shape"] == "polygon":
        pts = record.get("points", [])
        if isinstance(pts, str):
            pts = json_value(pts, expected=list)
        if not isinstance(pts, list) or not 3 <= len(pts) <= 128:
            frappe.throw(_("A polygon must have between 3 and 128 vertices."))
        if any(not isinstance(point, (list, tuple)) or len(point) != 2 for point in pts):
            frappe.throw(_("A polygon vertex must have two coordinates."))
        value["points"] = [(_number(point[0]), _number(point[1])) for point in pts]
        if len(set(value["points"])) != len(value["points"]) or abs(polygon_area(value["points"])) < 0.0001:
            frappe.throw(_("The polygon has duplicate vertices or zero area."))
        edges = _segments(value["points"])
        for i, (a, b) in enumerate(edges):
            if any(proper_intersection(a, b, c, d) for c, d in edges[i+1:]):
                frappe.throw(_("Polygon edges cannot cross."))
    if any(x < -0.001 or x > width + 0.001 or y < -0.001 or y > height + 0.001
           for x, y in points_for(value)):
        frappe.throw(_("Keep plan objects within the background boundaries."))
    return value


def validate_interactive_overlap(records):
    layers = {}
    for item in records:
        if not item.get("resource") or item["shape"] not in {"rectangle", "polygon"}:
            continue
        key = item.get("layer_key") or ""
        polygon = points_for(item)
        if any(overlap(polygon, other) for other in layers.get(key, [])):
            frappe.throw(_("Interactive shapes on the same layer overlap."))
        layers.setdefault(key, []).append(polygon)
