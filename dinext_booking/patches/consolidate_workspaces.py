"""Retire only Dinext Booking's former public shortcut workspaces."""

import frappe


def execute():
    for name, replacement in (("Booking", "My Bookings"), ("Booking Management", "Booking Configuration")):
        if not frappe.db.exists("Workspace", {"name": name, "module": "Dinext Booking", "public": 1}):
            continue
        old = frappe.get_doc("Workspace", name)
        for doctype, field in (("User", "default_workspace"), ("Workspace", "parent_page")):
            for record in frappe.get_all(doctype, filters={field: name}, pluck="name"):
                frappe.db.set_value(doctype, record, field, replacement)
        # Preserve local additions for administrators without adding another sidebar entry.
        expected = {"resource-booking", "/booking/my", "/booking/waitlist", "booking-operations", "Resource Utilization"}
        if (any((row.link_to or row.url) not in expected for row in old.shortcuts)
                or any(block.get("type") != "shortcut" for block in frappe.parse_json(old.content or "[]"))):
            frappe.db.set_value("Workspace", name, "is_hidden", 1)
        else:
            frappe.delete_doc("Workspace", name, ignore_permissions=True)
