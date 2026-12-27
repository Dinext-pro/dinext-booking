"""Synthetic browser fixtures with explicit cleanup for the active test site."""

import base64
import re
import secrets
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch

import frappe
from frappe.core.doctype.file.file import insert_managed_file
from frappe.core.doctype.file.managed import managed_file_path
from frappe.sessions import clear_sessions
from frappe.tests.ui_test_helpers import whitelist_for_tests
from frappe.utils.password import update_password
from PIL import Image

from dinext_booking import assignments, reservations
from dinext_booking.access import Access
from dinext_booking.core import change, insert, iso, writing
from dinext_booking.maps import service
from dinext_booking.policies import WEEKDAYS
from dinext_booking.tests.factories import (
    code, grant, make_calendar_slot, make_location, make_policy, make_resource, make_user, map_pdf, request,
)


def _test_context():
    if not frappe.conf.get("allow_tests") or frappe.session.user != "Administrator":
        frappe.throw("Booking test fixtures require the test site's Administrator.", frappe.PermissionError)


@whitelist_for_tests(methods=["POST"])
def seed(browser=0):
    _test_context()
    if browser == "configuration":
        return _configuration_fixture()
    building = make_location(group=True) if browser == "views" else None
    site = make_location(parent=building.location if building else None)
    secret = secrets.token_urlsafe(24)
    portal = make_user("Booking User", lang="en")
    restricted = make_user("Booking User", lang="en")
    editor_roles = ["Booking Administrator"]
    if frappe.db.exists("Role", "Dinext_User"):
        editor_roles.append("Dinext_User")
    editor = make_user(*editor_roles, lang="en")
    for doc in (portal, restricted, editor):
        update_password(doc.name, secret)
    view_grant, _ = grant(portal.name, site.name, "View", "Book")
    flags = ("Map", "Waitlist", "Recurrence", "Capacity", "Features") if building else ("Map", "Waitlist", "Recurrence")
    desk = make_resource(site.name, capabilities=flags)
    extra = make_resource(site.name, category=desk.resource_type) if browser else None
    more = {}
    mapped = [desk]
    if browser == "batch":
        for _ in range(28):
            make_resource(site.name, category=desk.resource_type)
        mapped = []
    if building:
        more, mapped = _view_fixtures(building, site, desk, extra, editor_roles[1:], portal, restricted, editor, secret)
    plan, background = _publish_fixture(site.name, mapped)
    start, end = make_calendar_slot()
    return {
        "location": site.name, "code": desk.resource_code, "label": desk.display_name,
        "resource": desk.name, "portal": portal.name, "editor": editor.name,
        "restricted": restricted.name, "password": secret,
        "starts_at": iso(start), "ends_at": iso(end),
        "start_local": start.isoformat(timespec="minutes"), "end_local": end.isoformat(timespec="minutes"),
        "published_plan": plan, "private_file_id": background.name, "private_file_path": background.file_url,
        "view_grant": view_grant.name,
        "pdf": base64.b64encode(map_pdf(800, 480)).decode() if browser else None,
        "unmapped_label": extra.display_name if extra else None,
        **more,
    }


def _configuration_fixture():
    location = make_location()
    resource = make_resource(location.name)
    desk_roles = ["Dinext_User"] if frappe.db.exists("Role", "Dinext_User") else []
    users = {
        "editor": make_user("Booking Administrator", *desk_roles, lang="en"),
        "portal": make_user("Booking Administrator", *desk_roles, lang="ru"),
        "restricted": make_user("Booking Map Editor", *desk_roles, lang="en"),
    }
    secret = secrets.token_urlsafe(24)
    for user in users.values():
        update_password(user.name, secret)
    grant(users["restricted"].name, location.name, "View", "Edit Map")
    start = make_calendar_slot()[0] - timedelta(days=3)
    with (patch("dinext_booking.reservations.now", return_value=start - timedelta(hours=1)),
          patch("dinext_booking.notifications.channels", return_value=[])):
        try:
            frappe.set_user(users["editor"].name)
            reservations.create(
                request(resource.name, start=start, end=start + timedelta(hours=1)),
                frappe.generate_hash(length=22),
            )
        finally:
            frappe.set_user("Administrator")
    category = frappe.db.get_value("DN Resource Type", resource.resource_type, "display_name")
    return {"location": location.name, "resource": resource.name, "category": category, "password": secret,
            **{key: user.name for key, user in users.items()}}


def _publish_fixture(location, resources):
    scope = Access("Administrator")
    storage = service.start_draft(scope, location)
    png = BytesIO()
    Image.new("RGB", (800, 480), "#f1f2eb").save(png, "PNG")
    background = insert_managed_file(filename="booking-test-plan.png", content=png.getvalue(),
                                     attached_to_doctype="DN Floor Plan", attached_to_name=storage["id"])
    change("DN Floor Plan", storage["id"], processing_state="Ready", background_file=background.name,
           width=800, height=480)
    shapes = [
        {"object_key": f"test-object-{i}", "shape": "rectangle", "x": 180 + 145 * (i % 4),
         "y": 130 + 100 * (i // 4), "width": 85, "height": 55, "resource": resource.name,
         "label": resource.display_name}
        for i, resource in enumerate(resources)
    ]
    saved = service.save_draft(scope, storage["id"], storage["revision"], shapes, [])
    service.publish(scope, storage["id"], saved["revision"])
    return storage["id"], background


def _view_fixtures(building, site, desk, extra, desk_roles, portal, restricted, editor, password):
    empty = make_location(parent=building.location)
    closed = make_location(parent=building.location)
    hidden = make_resource(closed.name, category=desk.resource_type)
    hidden_plan, hidden_background = _publish_fixture(closed.name, [hidden])
    grant(portal.name, empty.name, "View")
    analyst = make_user("Booking Analyst", *desk_roles, lang="en")
    russian = make_user("Booking Analyst", *desk_roles, lang="ru")
    for doc in (analyst, russian):
        update_password(doc.name, password)
        grant(doc.name, building.name, "View")
        grant(doc.name, site.name, "View Reports")
        grant(doc.name, closed.name, "View", deny=True)
        insert("DN Booking Grant", subject_type="User", subject=doc.name, operation="View Reports",
               booking_location=site.name, resource=extra.name, effect="Deny", enabled=1)
    grant(analyst.name, site.name, "Book")
    with patch("frappe.core.doctype.user.user.ask_pass_update"):
        analyst.add_roles("Booking User")
    building_policy = make_policy(buffer_before=12, buffer_after=15)
    booking_policy = make_policy(buffer_before=0)
    building.default_policy = building_policy.name
    building.save(ignore_permissions=True)
    desk.policy = booking_policy.name
    group = frappe.get_doc({
        "doctype": "User Group", "name": code("Group"),
        "user_group_members": [{"user": user.name} for user in (restricted, portal, editor)],
    }).insert(ignore_permissions=True)
    change("DN Booking Location", site.name, privacy_mode="Allowed Groups", occupant_group=group.name)
    frappe.db.set_value("User", portal.name, "user_image", "/assets/frappe/images/default-avatar.png")
    insert("DN Booking Grant", subject_type="User Group", subject=group.name, operation="View",
           booking_location=site.name, effect="Allow", enabled=1)
    feature = insert("DN Resource Feature", display_name=code("Sample volume"), value_type="Decimal",
                     enabled=1, uom="Litre")
    small = make_resource(site.name, category=desk.resource_type)
    low_volume = make_resource(site.name, category=desk.resource_type)
    different_name = make_resource(site.name, category=desk.resource_type)
    other_type = make_resource(site.name, capabilities=("Map", "Capacity", "Features", "Handover"))
    for category in (desk.resource_type, other_type.resource_type):
        insert("DN Resource Type Feature", resource_type=category, feature=feature.name, filterable=1)
    for resource, capacity, volume in (
        (desk, 6, "2.5"), (extra, 6, "2.5"), (small, 3, "2.5"), (low_volume, 6, "1.5"),
        (different_name, 6, "2.5"), (other_type, 6, "2.5"),
    ):
        resource.capacity = capacity
        if resource is not different_name:
            resource.display_name = "Lab " + resource.display_name
        resource.append("features", {"feature": feature.name, "value": volume})
        resource.save(ignore_permissions=True)
    report_place, report_policy, report_day = _utilization_fixture(building.name, analyst.name)
    return {
        "analyst": analyst.name, "russian": russian.name, "group": group.name,
        "building": building.name, "empty": empty.name, "closed": closed.name,
        "hidden_resource": hidden.name, "hidden_label": hidden.display_name, "closed_plan": hidden_plan,
        "hidden_file_id": hidden_background.name, "hidden_file_path": hidden_background.file_url,
        "cleanup_locations": [empty.name, closed.name, report_place, building.name],
        "cleanup_policies": [building_policy.name, booking_policy.name, report_policy],
        "feature": feature.name, "feature_label": feature.display_name, "feature_uom": feature.uom,
        "resource_type": desk.resource_type,
        "type_label": frappe.db.get_value("DN Resource Type", desk.resource_type, "display_name"),
        "report_denied_resource": extra.name, "report_denied_label": extra.display_name,
        "small": small.name, "low_volume": low_volume.name, "different_name": different_name.name,
        "other_type": other_type.resource_type, "other_resource": other_type.name,
        "other_label": other_type.display_name,
        "building_policy": building_policy.display_name, "resource_policy": booking_policy.display_name,
        "report_place": report_place, "report_day": report_day,
    }, [desk, extra, small, low_volume, different_name, other_type]


def _utilization_fixture(building, analyst):
    lab = make_location(parent=building)
    grant(analyst, lab.name, "Book", "View Reports")
    start = make_calendar_slot()[0] - timedelta(days=3)
    policy = insert(
        "DN Booking Policy", display_name=code("Policy"), opening_mode="Set",
        hours=[{"weekday": WEEKDAYS[start.weekday()], "opens_at": "09:00:00", "closes_at": "17:00:00"}],
    )
    first = make_resource(lab.name, policy=policy.name)
    resources = [first, *(make_resource(lab.name, category=first.resource_type, policy=policy.name) for _ in range(9))]
    for resource in resources[8:]:
        assignments.close_scope("Administrator", lab.name, resource.name, iso(start - timedelta(hours=1)),
                                iso(start + timedelta(hours=7)), "Synthetic report closure")
    with (patch("dinext_booking.reservations.now", return_value=start - timedelta(hours=1)),
          patch("dinext_booking.notifications.channels", return_value=[])):
        try:
            frappe.set_user(analyst)
            result = reservations.create(
                request(*(resource.name for resource in resources[:8]), start=start, end=start + timedelta(hours=4)),
                frappe.generate_hash(length=22),
            )
        finally:
            frappe.set_user("Administrator")
    version = frappe.db.get_value("DN Booking", result["bookings"][0], "active_version")
    for item in reservations.version_items(version):
        change("DN Booking Item", item.name, status="Completed", checked_in_at=start,
               completed_at=start + timedelta(hours=3))
    _publish_fixture(lab.name, resources)
    return lab.name, policy.name, start.date().isoformat()


def revoke_membership(data):
    _test_context()
    group, user = data["group"], data["restricted"]
    _require_synthetic_users([user])
    if not group.startswith("_Test Booking Group "):
        frappe.throw("Refusing to update a group outside the synthetic fixture.", frappe.PermissionError)
    doc = frappe.get_doc("User Group", group)
    doc.set("user_group_members", [entry for entry in doc.user_group_members if entry.user != user])
    doc.save(ignore_permissions=True)
    return True


def _require_synthetic_users(users):
    if any(not re.fullmatch(r"booking-[a-f0-9]{12}@example\.invalid", user) for user in users):
        frappe.throw("Refusing to change users outside the synthetic booking fixture.", frappe.PermissionError)


@whitelist_for_tests(methods=["POST"])
def cleanup(data):
    _test_context()
    data = frappe.parse_json(data) if isinstance(data, str) else data
    location = data["location"]
    users = [data[key] for key in ("portal", "restricted", "editor", "analyst", "russian") if data.get(key)]
    locations = [location, *data.get("cleanup_locations", [])]
    resource = data["resource"]
    _require_synthetic_users(users)
    if any(not place.startswith("_Test Booking Location ") for place in locations):
        frappe.throw("Refusing to remove data outside the synthetic booking fixture.", frappe.PermissionError)
    if not resource.startswith("Test Booking Resource "):
        frappe.throw("Refusing to remove data outside the synthetic booking fixture.", frappe.PermissionError)
    if data.get("group") and not data["group"].startswith("_Test Booking Group "):
        frappe.throw("Refusing to remove a group outside the synthetic fixture.", frappe.PermissionError)
    feature_label = frappe.db.get_value("DN Resource Feature", data["feature"], "display_name") if data.get("feature") else None
    if feature_label and not feature_label.startswith("_Test Booking Sample volume "):
        frappe.throw("Refusing to remove a characteristic outside the synthetic fixture.", frappe.PermissionError)
    for policy in data.get("cleanup_policies", []):
        policy_name = frappe.db.get_value("DN Booking Policy", policy, "display_name")
        if policy_name and not policy_name.startswith("_Test Booking Policy "):
            frappe.throw("Refusing to remove a policy outside the synthetic fixture.", frappe.PermissionError)

    # Frappe commits when it removes sessions. Finish this before deleting fixture records.
    for user in users:
        clear_sessions(user=user, force=True)

    def remove_doc(doctype, name):
        if frappe.db.exists(doctype, name):
            frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)

    with writing():
        pending = frappe.get_all("DN Booking", filters={"organizer": ("in", users)}, pluck="name")
        for doctype, filters in (
            ("DN Booking Outbox", {"recipient": ("in", users)}),
            ("DN Booking Command", {"actor": ("in", users)}),
            ("DN Booking Log", {"booking": ("in", pending)}),
            ("DN Booking Item", {"booking": ("in", pending)}),
            ("DN Booking Version", {"booking": ("in", pending)}),
            ("DN Booking Request", {"organizer": ("in", users)}),
            ("DN Booking", {"name": ("in", pending)}),
            ("DN Booking Grant", {"booking_location": ("in", locations)}),
            ("DN Waitlist Entry", {"booking_location": ("in", locations)}),
            ("DN Closure", {"booking_location": ("in", locations)}),
        ):
            if pending or "booking" not in filters:
                frappe.db.delete(doctype, filters)
        for plan in frappe.get_all("DN Floor Plan", filters={"booking_location": ("in", locations)}, pluck="name"):
            for file in frappe.get_all("File", filters={"attached_to_doctype": "DN Floor Plan", "attached_to_name": plan}, pluck="name"):
                record = frappe.get_doc("File", file)
                path = managed_file_path(record.file_url)
                frappe.db.delete("File", {"name": file, "attached_to_doctype": "DN Floor Plan", "attached_to_name": plan})
                frappe.db.after_commit.add(lambda path=path: path.unlink(missing_ok=True))
            frappe.delete_doc("DN Floor Plan", plan, ignore_permissions=True, force=True)
        resources = frappe.get_all("DN Resource", filters={"booking_location": ("in", locations)},
                                   fields=["name", "resource_type"])
        for record in resources:
            if not record.name.startswith("Test Booking Resource "):
                frappe.throw("Refusing to remove data outside the synthetic booking fixture.", frappe.PermissionError)
            remove_doc("DN Resource", record.name)
        for type_name in {record.resource_type for record in resources}:
            for mapping in frappe.get_all("DN Resource Type Feature", filters={"resource_type": type_name}, pluck="name"):
                remove_doc("DN Resource Type Feature", mapping)
            remove_doc("DN Resource Type", type_name)
        for place in locations:
            remove_doc("DN Booking Location", place)
            remove_doc("Location", place)
        if data.get("group"):
            remove_doc("User Group", data["group"])
        if data.get("feature"):
            remove_doc("DN Resource Feature", data["feature"])
        for policy in data.get("cleanup_policies", []):
            remove_doc("DN Booking Policy", policy)
        for user in users:
            remove_doc("User", user)
    return True
