"""Install editable defaults and support explicit location-specific templates."""

import json
from pathlib import Path

import frappe
from dinext_booking.i18n import _

from .access import Access
from .core import actor, insert
from .policies import binding_scope_key, defaults

VIEW = ("View",)
ROLE_ACTIONS = {
    "Booking User": (*VIEW, "Book"),
    "Booking Coordinator": (*VIEW, "Book", "Book for Others"),
    "Booking Approver": (*VIEW, "Approve"),
    "Booking Operator": (*VIEW, "Operate"),
    "Booking Facility Manager": (*VIEW, "Manage Bookings", "Manage Resources", "View Occupants", "View Reports"),
    "Booking Map Editor": (*VIEW, "Edit Map", "Publish Map"),
    "Booking Analyst": (*VIEW, "View Reports"),
    "Booking Administrator": (*VIEW, "Book", "Book for Others", "Approve", "Operate", "Manage Bookings",
                              "Manage Resources", "View Occupants", "View Reports", "Edit Map", "Publish Map"),
}

INDEXES = (
    ("DN Booking Item", ("resource", "status", "busy_from", "busy_until"), "dn_item_resource_window"),
    ("DN Booking Item", ("resource", "status", "busy_until", "busy_from"), "dn_item_resource_busy_end"),
    ("DN Booking Item", ("beneficiary", "status", "starts_at"), "dn_item_recipient_window"),
    ("DN Booking Item", ("version",), "dn_item_version"),
    ("DN Booking Version", ("booking", "version_number"), "dn_booking_version", True),
    ("DN Booking Request", ("status", "hold_until"), "dn_request_hold"),
    ("DN Closure", ("resource", "starts_at", "ends_at"), "dn_closure_window"),
    ("DN Assignment", ("resource", "valid_from", "valid_until"), "dn_assignment_window"),
    ("DN Waitlist Entry", ("status", "booking_location", "starts_at", "creation"), "dn_waitlist_fifo"),
    ("DN Booking Grant", ("subject_type", "subject", "booking_location"), "dn_grant_scope"),
    ("DN Policy Binding", ("company", "booking_location", "resource_type", "resource"), "dn_policy_scope"),
    ("DN Booking Outbox", ("status", "next_attempt_at"), "dn_outbox_retry"),
)


def before_install():
    for role_name in ROLE_ACTIONS:
        if not frappe.db.exists("Role", role_name):
            frappe.get_doc({"doctype": "Role", "role_name": role_name,
                            "desk_access": int(role_name != "Booking User")}).insert(ignore_permissions=True)


def after_install():
    doc = frappe.get_single("DN Booking Settings")
    if not doc.role_actions:
        for role, operations in ROLE_ACTIONS.items():
            for operation in operations:
                doc.append("role_actions", {"role": role, "operation": operation})
        doc.save(ignore_permissions=True)
    install_defaults()
    ensure_indexes()
    from .approvals import install_workflow
    install_workflow()


def ensure_indexes():
    for doctype, fields, name, *unique in INDEXES:
        if not frappe.db.has_index("tab" + doctype, name):
            (frappe.db.add_unique if unique else frappe.db.add_index)(doctype, list(fields), name)


def office_template():
    return json.loads((Path(__file__).parent / "setup_templates" / "office.json").read_text(encoding="utf-8"))


def site_label(label):
    return _(label, lang=frappe.get_system_settings("language") or "en")


def _existing(doctype, label, field="display_name"):
    # New entries have readable, stable Link names even after their title is edited.
    # Older imports used generated names and English display names.
    names = list(dict.fromkeys([site_label(label), label, _(label, lang="ru")]))
    return (frappe.db.get_value(doctype, {"name": ("in", names)}, "name")
            or frappe.db.get_value(doctype, {field: ("in", names)}, "name"))


def _create(doctype, label, **fields):
    title = site_label(label)
    return frappe.get_doc({"doctype": doctype, "display_name": title, **fields}).insert(
        set_name=title, ignore_permissions=True,
    ).name


def _rules(values):
    return [
        {"setting": key, "mode": "Disable" if value == "" else "Set",
         "value": value if isinstance(value, str) else json.dumps(value)}
        for key, value in values.items()
    ]


def _create_type(template):
    return _create("DN Resource Type", template["label"],
                   capabilities=[{"capability": c} for c in template["capabilities"]])


def _bind_type(policy, resource_type, booking_location=""):
    # Frappe otherwise fills Company from the installer's personal defaults.
    insert("DN Policy Binding", company="", booking_location=booking_location, resource_type=resource_type,
           resource="", policy=policy)


def install_defaults():
    """Install once. A customer's existing type, policy or channel is never repurposed."""
    from .notifications import EVENT_TEXT

    data = office_template()
    if not _existing("Role Profile", data["role_profile"], "role_profile"):
        profile = insert("Role Profile", role_profile=site_label(data["role_profile"]), roles=[{"role": "Booking User"}])
        # Frappe locks the profile before scheduling its user sync after commit.
        if profile.is_locked:
            frappe.db.after_rollback.add(profile.unlock)

    if not _existing("DN Booking Policy", data["base_policy"]):
        policy = _create("DN Booking Policy", data["base_policy"], rules=_rules(defaults()))
        settings = frappe.get_single("DN Booking Settings")
        if not settings.default_policy:
            settings.default_policy = policy
            settings.save(ignore_permissions=True)

    for label in data["location_types"]:
        if not _existing("DN Booking Location Type", label):
            _create("DN Booking Location Type", label)

    for template in data["types"]:
        if _existing("DN Resource Type", template["label"]):
            continue
        category = _create_type(template)
        for order, label in enumerate(template["features"], start=1):
            feature = (_existing("DN Resource Feature", label)
                       or _create("DN Resource Feature", label, value_type="Boolean"))
            insert("DN Resource Type Feature", resource_type=category, feature=feature,
                   required=0, filterable=1, sort_order=order)
        if not _existing("DN Booking Policy", template["policy_label"]):
            policy = _create("DN Booking Policy", template["policy_label"], rules=_rules(template["policy"]))
            _bind_type(policy, category)

    for event in EVENT_TEXT:
        if not frappe.db.exists("DN Booking Notification Rule", {"event": event}):
            insert("DN Booking Notification Rule", event=event, channel="Desk")


@frappe.whitelist(methods=["POST"])
def import_office_template(booking_location: str):
    """Add editable location overrides without replacing existing bindings."""
    if not Access(actor()).is_config_admin:
        frappe.throw(_("Only a booking administrator can import a template."), frappe.PermissionError)
    profile = frappe.get_doc("DN Booking Location", booking_location)
    result = []
    for template in office_template()["types"]:
        label = template["label"]
        resource_type = _existing("DN Resource Type", label) or _create_type(template)
        scopes = [binding_scope_key(company, profile.name, resource_type) for company in ("", profile.company)]
        if not frappe.db.exists("DN Policy Binding", {"scope_key": ("in", scopes)}):
            policy_name = f"{site_label(label)} {profile.name}"
            policy = frappe.db.get_value("DN Booking Policy", {"display_name": policy_name}, "name")
            if not policy:
                policy = insert("DN Booking Policy", display_name=policy_name, rules=_rules(template["policy"])).name
            _bind_type(policy, resource_type, profile.name)
        result.append(resource_type)
    return result


def _require_setup_admin():
    if not Access(actor()).is_config_admin:
        frappe.throw(_("Only a booking administrator can set up a location."), frappe.PermissionError)


@frappe.whitelist(methods=["GET"])
def location_defaults():
    _require_setup_admin()
    data = office_template()
    values = {
        "can_select_location": frappe.has_permission("Location", "select") or frappe.has_permission("Location"),
        "can_select_company": frappe.has_permission("Company", "select") or frappe.has_permission("Company"),
    }
    for field, dt, label in (
        ("resource_type", "DN Resource Type", data["types"][0]["label"]),
        ("location_type", "DN Booking Location Type", data["location_types"][0]),
    ):
        name = _existing(dt, label)
        values[field] = name if name and frappe.db.get_value(dt, name, "enabled") else None
    return values


@frappe.whitelist(methods=["POST"])
def setup_location(location: str, company: str, resource_type: str, resource_code: str,
                   display_name: str = "", location_type: str = "", allow_booking_users: int = 0):
    """Create a location, a first resource and optional local grants in one request."""
    _require_setup_admin()
    for doctype, name in (("Location", location), ("Company", company), ("DN Resource Type", resource_type),
                          ("DN Booking Location Type", location_type)):
        if doctype == "DN Booking Location Type" and not name:
            continue
        doc = frappe.get_doc(doctype, name)
        if not (doc.has_permission("read") or doc.has_permission("select")):
            frappe.throw(_("You cannot use the selected record."), frappe.PermissionError)
        if doctype in {"DN Resource Type", "DN Booking Location Type"} and not doc.enabled:
            frappe.throw(_("Choose an enabled type."))
    if frappe.db.exists("DN Booking Location", location):
        frappe.throw(_("This location is already configured for booking."))
    resource_code = resource_code.strip()
    if frappe.db.exists("DN Resource", resource_code):
        frappe.throw(_("This resource code is already in use."))

    profile = frappe.get_doc({"doctype": "DN Booking Location", "location": location,
                              "location_type": location_type, "company": company}).insert()
    resource = frappe.get_doc({
        "doctype": "DN Resource", "booking_location": profile.name, "resource_type": resource_type,
        "resource_code": resource_code, "display_name": (display_name or "").strip() or resource_code,
    }).insert()
    if allow_booking_users:
        for operation in ("View", "Book"):
            frappe.get_doc({
                "doctype": "DN Booking Grant", "subject_type": "Role", "subject": "Booking User",
                "booking_location": profile.name, "resource_type": "", "resource": "",
                "include_children": 0, "operation": operation,
            }).insert()
    return resource.name
