"""Synthetic browser fixtures with explicit cleanup for the active test site."""

import base64
import re
import secrets
from io import BytesIO

import frappe
from frappe.core.doctype.file.file import insert_managed_file
from frappe.core.doctype.file.managed import managed_file_path
from frappe.sessions import clear_sessions
from frappe.tests.ui_test_helpers import whitelist_for_tests
from frappe.utils.password import update_password
from PIL import Image

from dinext_booking.access import Access
from dinext_booking.core import change, iso, writing
from dinext_booking.maps import service
from dinext_booking.tests.factories import grant, make_calendar_slot, make_location, make_resource, make_user, map_pdf


def _test_context():
    if not frappe.conf.get("allow_tests") or frappe.session.user != "Administrator":
        frappe.throw("Booking test fixtures require the test site's Administrator.", frappe.PermissionError)


@whitelist_for_tests(methods=["POST"])
def seed(browser=0):
    _test_context()
    site = make_location()
    secret = secrets.token_urlsafe(24)
    portal = make_user("Booking User", lang="en")
    restricted = make_user("Booking User", lang="en")
    editor_roles = ["Booking Administrator"]
    if frappe.db.exists("Role", "Dinext_User"):
        editor_roles.append("Dinext_User")
    editor = make_user(*editor_roles, lang="en")
    for doc in (portal, restricted, editor):
        update_password(doc.name, secret)
    grant(portal.name, site.name, "View", "Book")
    desk = make_resource(site.name, capabilities=("Map", "Waitlist", "Recurrence"))
    extra = make_resource(site.name, category=desk.resource_type) if browser else None
    storage = service.start_draft(Access("Administrator"), site.name)
    png = BytesIO()
    Image.new("RGB", (800, 480), "#f1f2eb").save(png, "PNG")
    background = insert_managed_file(filename="booking-test-plan.png", content=png.getvalue(),
                                     attached_to_doctype="DN Floor Plan", attached_to_name=storage["id"])
    change("DN Floor Plan", storage["id"], processing_state="Ready", background_file=background.name,
           width=800, height=480)
    shape = {"object_key": "test-object", "shape": "rectangle", "x": 180, "y": 130, "width": 85, "height": 55,
             "resource": desk.name, "label": desk.display_name}
    saved = service.save_draft(Access("Administrator"), storage["id"], storage["revision"], [shape], [])
    service.publish(Access("Administrator"), storage["id"], saved["revision"])
    start, end = make_calendar_slot()
    return {"location": site.name, "code": desk.resource_code, "label": desk.display_name,
            "resource": desk.name, "portal": portal.name, "editor": editor.name,
            "restricted": restricted.name, "password": secret,
            "starts_at": iso(start), "ends_at": iso(end),
            "start_local": start.isoformat(timespec="minutes"), "end_local": end.isoformat(timespec="minutes"),
            "published_plan": storage["id"],
            "pdf": base64.b64encode(map_pdf(800, 480)).decode() if browser else None,
            "unmapped_label": extra.display_name if extra else None}


@whitelist_for_tests(methods=["POST"])
def cleanup(data):
    _test_context()
    data = frappe.parse_json(data) if isinstance(data, str) else data
    location = data["location"]
    users = [data[key] for key in ("portal", "restricted", "editor")]
    resource = data["resource"]
    if not location.startswith("_Test Booking Location ") or any(
        not re.fullmatch(r"booking-[a-f0-9]{12}@example\.invalid", u) for u in users
    ):
        frappe.throw("Refusing to remove data outside the synthetic booking fixture.", frappe.PermissionError)
    if not resource.startswith("Test Booking Resource "):
        frappe.throw("Refusing to remove data outside the synthetic booking fixture.", frappe.PermissionError)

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
            ("DN Booking Grant", {"booking_location": location}),
            ("DN Waitlist Entry", {"booking_location": location}),
        ):
            if pending or "booking" not in filters:
                frappe.db.delete(doctype, filters)
        for plan in frappe.get_all("DN Floor Plan", filters={"booking_location": location}, pluck="name"):
            for file in frappe.get_all("File", filters={"attached_to_doctype": "DN Floor Plan", "attached_to_name": plan}, pluck="name"):
                record = frappe.get_doc("File", file)
                path = managed_file_path(record.file_url)
                frappe.db.delete("File", {"name": file, "attached_to_doctype": "DN Floor Plan", "attached_to_name": plan})
                frappe.db.after_commit.add(lambda path=path: path.unlink(missing_ok=True))
            frappe.delete_doc("DN Floor Plan", plan, ignore_permissions=True, force=True)
        resources = frappe.get_all("DN Resource", filters={"booking_location": location}, fields=["name","resource_type"])
        for record in resources:
            if not record.name.startswith("Test Booking Resource "):
                frappe.throw("Refusing to remove data outside the synthetic booking fixture.", frappe.PermissionError)
            remove_doc("DN Resource", record.name)
        for type_name in {record.resource_type for record in resources}:
            remove_doc("DN Resource Type", type_name)
        remove_doc("DN Booking Location", location)
        remove_doc("Location", location)
        for user in users:
            remove_doc("User", user)
    return True
