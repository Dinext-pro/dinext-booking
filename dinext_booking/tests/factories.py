from datetime import datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import patch

import frappe
from PIL import Image

from dinext_booking.core import insert, iso


def code(prefix):
    return f"_Test Booking {prefix} {frappe.generate_hash(length=12)}"


def map_pdf(width=100, height=60):
    output = BytesIO()
    first = Image.new("RGB", (width, height), (240, 15, 15))
    second = Image.new("RGB", (width, height), (15, 20, 220))
    first.save(output, "PDF", save_all=True, append_images=[second])
    return output.getvalue()


def make_user(*roles, lang="en"):
    identifier = frappe.generate_hash(length=12)
    doc = frappe.get_doc({
        "doctype": "User", "email": f"booking-{identifier}@example.invalid",
        "first_name": "Test Booking", "last_name": identifier,
        "enabled": 1, "send_welcome_email": 0, "language": lang,
        "roles": [{"role": role} for role in roles],
    })
    # Keep the site's normal creation throttle in place for all interactive requests.
    # The synthetic user has no mailbox. Avoid locking the site-wide mail
    # password reminder setting for the lifetime of a test transaction.
    with (patch.dict(frappe.local.conf, throttle_user_limit=10_000),
          patch("frappe.core.doctype.user.user.ask_pass_update")):
        return doc.insert(ignore_permissions=True)


def make_location(company=None, parent=None, *, group=False):
    if company is None:
        company = frappe.db.get_value("Company", {}, "name")
    location = frappe.get_doc({"doctype": "Location", "location_name": code("Location"),
                               "parent_location": parent, "is_group": int(group)}).insert(ignore_permissions=True)
    return insert("DN Booking Location", location=location.name, timezone="UTC", company=company, enabled=1)


def make_policy(**values):
    from json import dumps
    return insert("DN Booking Policy", display_name=code("Policy"), rules=[
        {"setting": key, "mode": "Set", "value": value if isinstance(value, str) else dumps(value)}
        for key, value in values.items()
    ])


def make_resource(location, *, capabilities=("Map", "Check In", "QR", "Waitlist", "Group Booking", "Recurrence"),
                  policy=None, category=None):
    category = category or insert("DN Resource Type", display_name=code("Type"),
                                  capabilities=[{"capability": item} for item in capabilities]).name
    name = code("Resource")
    return insert("DN Resource", resource_code=name.strip("_"), display_name=name,
                  resource_type=category, policy=policy, booking_location=location, enabled=1)


def grant(user, location, *operations, deny=False):
    return [insert("DN Booking Grant", subject_type="User", subject=user, booking_location=location,
                   operation=kind, effect="Deny" if deny else "Allow", enabled=1, include_children=1)
            for kind in operations]


def make_calendar_slot(hours=0):
    current = datetime.now(timezone.utc).replace(tzinfo=None)
    start = (current + timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0) + timedelta(hours=hours)
    return start, start + timedelta(hours=1)


def request(*resources, start=None, end=None, **extra):
    fallback_start, fallback_end = make_calendar_slot()
    return {"timezone": "UTC", "starts_at": iso(start or fallback_start), "ends_at": iso(end or fallback_end),
            "items": [{"resource": name} for name in resources], **extra}
