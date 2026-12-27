"""Seed the accepted size profile on a disposable GitHub Actions bench."""

import json
import os
import secrets
from datetime import timedelta
from io import BytesIO
from pathlib import Path

import frappe
from frappe.core.doctype.file.file import insert_managed_file
from frappe.core.doctype.user.user import generate_keys
from frappe.utils.password import update_password
from PIL import Image

from dinext_booking import reservations
from dinext_booking.access import Access
from dinext_booking.core import change, insert, iso, stable_json
from dinext_booking.maps import service
from dinext_booking.policies import effective
from dinext_booking.tests.factories import grant, make_calendar_slot

FLOORS = 10
PER_FLOOR = 500
USERS = 2_000
ACTORS_PER_FLOOR = 2
HISTORY_DAYS = 20
BUNDLE_SIZE = 10
PREFIX = "booking-load-"


def _user(number):
    return f"{PREFIX}{number:04d}@example.invalid"


def _resource(number):
    return f"L{number:04d}"


def _bulk(doctype, fields, values, timestamp):
    # These coherent fixture rows skip Document hooks. Live actors and writes use the normal APIs.
    frappe.db.bulk_insert(
        doctype, ["creation", "modified", "owner", "modified_by", *fields],
        ((timestamp, timestamp, "Administrator", "Administrator", *row) for row in values), chunk_size=1000,
    )


def _seed_resources(start):
    policy = insert("DN Booking Policy", display_name="Load fixture hours", rules=[
        {"setting": "allow_holidays", "mode": "Set", "value": "true"},
    ])
    category = insert("DN Resource Type", display_name="Load test desk", capabilities=[{"capability": "Map"}])
    company = frappe.db.get_value("Company", {}, "name")
    locations = []
    for floor in range(FLOORS):
        location = frappe.get_doc({
            "doctype": "Location", "location_name": f"_Test Booking Location Load {floor + 1:02d}",
        }).insert(ignore_permissions=True)
        profile = insert("DN Booking Location", location=location.name, timezone="UTC", company=company,
                         enabled=1, default_policy=policy.name)
        locations.append(profile.name)
        codes = [_resource(floor * PER_FLOOR + j + 1) for j in range(PER_FLOOR)]
        _bulk("DN Resource", ["name", "resource_code", "display_name", "resource_type", "booking_location",
                             "enabled", "operational_status"],
              ((code, code, f"Load desk {code}", category.name, profile.name, 1, "Active") for code in codes), start)
    return locations, category.name


def _seed_accounts(locations, timestamp):
    active = len(locations) * ACTORS_PER_FLOOR
    groups_per_actor = (PER_FLOOR - 1) // (ACTORS_PER_FLOOR * BUNDLE_SIZE)
    resources_per_actor = groups_per_actor * BUNDLE_SIZE
    _bulk("User", ["name", "email", "first_name", "full_name", "enabled", "send_welcome_email", "user_type", "language"],
          ((name, name, "Load fixture history", "Load fixture history", 1, 0, "Website User", "en")
           for name in (_user(n) for n in range(active + 1, USERS + 1))), timestamp)
    actors = []
    for floor, location in enumerate(locations):
        for member in range(ACTORS_PER_FLOOR):
            name = _user(floor * ACTORS_PER_FLOOR + member + 1)
            user = frappe.get_doc({
                "doctype": "User", "email": name, "first_name": "Load fixture actor", "enabled": 1,
                "send_welcome_email": 0, "language": "en", "roles": [{"role": "Booking User"}],
            }).insert(ignore_permissions=True)
            grant(name, location, "View", "Book")
            if floor:
                grant(name, locations[0], "View")
            keys = generate_keys(user.name)
            first = floor * PER_FLOOR + member * resources_per_actor + 1
            actors.append({
                "user": name, "token": f"{keys['api_key']}:{keys['api_secret']}", "location": location,
                "resource_groups": [[_resource(n) for n in range(base, base + BUNDLE_SIZE)]
                                    for base in range(first, first + resources_per_actor, BUNDLE_SIZE)],
            })
    return actors


def _seed_history(locations, start):
    groups = FLOORS * PER_FLOOR // BUNDLE_SIZE
    snapshot = stable_json(effective(frappe.get_doc("DN Resource", _resource(1))))
    for day in range(HISTORY_DAYS):
        left = start - timedelta(days=day + 7)
        right = left + timedelta(hours=1)
        requests, bookings, versions, items = [], [], [], []
        for group in range(groups):
            index = day * groups + group
            request, booking, version = (f"{PREFIX}{kind}{index:05d}" for kind in ("r", "b", "v"))
            beneficiary = _user(index % USERS + 1)
            requests.append((request, beneficiary, "Create", "Approved"))
            bookings.append((booking, beneficiary, version, "Completed"))
            versions.append((version, booking, request, 1, left, right, "UTC"))
            for member in range(BUNDLE_SIZE):
                number = group * BUNDLE_SIZE + member
                items.append((f"{PREFIX}i{index * BUNDLE_SIZE + member:06d}", version, booking, request,
                              _resource(number + 1), beneficiary, locations[number // PER_FLOOR], left, right,
                              left, right, right, "Completed", snapshot))
        _bulk("DN Booking Request", ["name", "organizer", "operation", "status"], requests, left)
        _bulk("DN Booking", ["name", "organizer", "active_version", "status"], bookings, left)
        _bulk("DN Booking Version", ["name", "booking", "request", "version_number", "starts_at", "ends_at", "timezone"],
              versions, left)
        _bulk("DN Booking Item", ["name", "version", "booking", "request", "resource", "beneficiary", "booking_location",
                                 "starts_at", "ends_at", "busy_from", "busy_until", "completed_at", "status", "policy_snapshot"],
              items, left)


def _seed_map(location):
    scope = Access("Administrator")
    draft = service.start_draft(scope, location, "Load test floor plan")
    canvas = BytesIO()
    Image.new("RGB", (1200, 840), "#e4e9ec").save(canvas, "PNG")
    background = insert_managed_file(filename="load-test-floor.png", content=canvas.getvalue(),
                                     attached_to_doctype="DN Floor Plan", attached_to_name=draft["id"])
    change("DN Floor Plan", draft["id"], processing_state="Ready", background_file=background.name,
           width=1200, height=840)
    objects = [{
        "object_key": f"load-shape-{i + 1}", "shape": "rectangle", "resource": _resource(i + 1),
        "label": _resource(i + 1), "x": 24 + (i % 25) * 48, "y": 21 + (i // 25) * 42,
        "width": 40, "height": 30,
    } for i in range(PER_FLOOR)]
    saved = service.save_draft(scope, draft["id"], draft["revision"], objects, [])
    service.publish(scope, draft["id"], saved["revision"])
    return draft["id"]


def seed():
    runner = os.environ.get("RUNNER_TEMP")
    if not (
        os.environ.get("GITHUB_ACTIONS") == "true" and runner and frappe.conf.get("allow_tests")
        and frappe.session.user == "Administrator"
        and Path(frappe.local.site_path).resolve().is_relative_to(Path(runner).resolve())
    ):
        raise RuntimeError("Run the booking load fixture on the disposable CI bench.")
    target = Path(os.environ["DINEXT_BOOKING_LOAD_FIXTURE"])
    if target.exists() or not target.resolve().is_relative_to(Path(runner).resolve()):
        raise RuntimeError("The fixture needs a new private path in the runner's temporary directory.")

    start, end = make_calendar_slot()
    locations, category = _seed_resources(start - timedelta(days=30))
    actors = _seed_accounts(locations, start - timedelta(days=30))
    _seed_history(locations, start)
    plan = _seed_map(locations[0])
    marker = _resource(PER_FLOOR)
    password = secrets.token_urlsafe(24)
    update_password(actors[0]["user"], password)
    frappe.set_user(actors[1]["user"])
    try:
        booking = reservations.create({"timezone": "UTC", "starts_at": iso(start), "ends_at": iso(end),
                                       "items": [{"resource": marker}]}, "booking-load-map-marker")
        if booking["status"] != "Confirmed":
            raise RuntimeError("The map requires a confirmed reservation in its future test interval.")
    finally:
        frappe.set_user("Administrator")

    dimensions = {
        "locations": len(locations),
        "resources": frappe.db.count("DN Resource", {"resource_type": category, "enabled": 1}),
        "users": frappe.db.count("User", {"name": ("like", PREFIX + "%@example.invalid"), "enabled": 1}),
        "historical_items": frappe.db.count("DN Booking Item", {"name": ("like", PREFIX + "i%"), "status": "Completed"}),
        "map_objects": frappe.db.count("DN Plan Object", {"parent": plan}),
        "active_actors": len(actors),
    }
    expected = {"locations": 10, "resources": 5_000, "users": 2_000, "historical_items": 100_000,
                "map_objects": 500, "active_actors": 20}
    if dimensions != expected:
        raise RuntimeError(f"Unexpected booking load profile sizes {dimensions!r}")
    fixture = {
        "dimensions": dimensions, "actors": actors, "starts_at": iso(start), "ends_at": iso(end),
        "map_location": locations[0], "map_plan": plan, "map_marker": marker,
        "browser": {"user": actors[0]["user"], "password": password},
    }
    with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as output:
        json.dump(fixture, output)
    return dimensions
