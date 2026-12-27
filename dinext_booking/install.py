"""Install technical defaults. The office catalog is an explicit setup action."""

import json
from pathlib import Path

import frappe
from dinext_booking.i18n import _

from .access import Access
from .core import actor, insert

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
    ensure_indexes()
    from .approvals import install_workflow
    install_workflow()


def ensure_indexes():
    for doctype, fields, name, *unique in INDEXES:
        if not frappe.db.has_index("tab" + doctype, name):
            (frappe.db.add_unique if unique else frappe.db.add_index)(doctype, list(fields), name)


@frappe.whitelist(methods=["POST"])
def import_office_template(booking_location: str):
    """Import editable examples without replacing client records."""
    user = actor()
    if not Access(user).is_config_admin:
        frappe.throw(_("Only a booking administrator can import a template."), frappe.PermissionError)
    profile = frappe.get_doc("DN Booking Location", booking_location)
    data = json.loads((Path(__file__).parent / "setup_templates" / "office.json").read_text())
    result = []
    for template in data["types"]:
        display = template["label"]
        resource_type = frappe.db.get_value("DN Resource Type", {"display_name": display}, "name")
        if not resource_type:
            resource_type = insert(
                "DN Resource Type", display_name=display,
                capabilities=[{"capability": c} for c in template["capabilities"]],
            ).name
        if not frappe.db.exists("DN Policy Binding", {
            "booking_location": profile.name, "resource_type": resource_type, "company": "",
        }):
            policy_name = display + " " + profile.name
            policy = frappe.db.get_value("DN Booking Policy", {"display_name": policy_name}, "name")
            if not policy:
                rules = [
                    {"setting": key, "mode": "Set", "value": json.dumps(value) if not isinstance(value, str) else value}
                    for key, value in template["policy"].items()
                ]
                policy = insert("DN Booking Policy", display_name=policy_name, rules=rules).name
            insert("DN Policy Binding", policy=policy, booking_location=profile.name, resource_type=resource_type)
        result.append(resource_type)
    return result
