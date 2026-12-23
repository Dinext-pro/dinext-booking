"""Remove native approval records belonging to committed synthetic Booking fixtures."""

import frappe


def remove_review_records(requests):
    reviews = frappe.get_all("DN Booking Review", filters={"request": ("in", requests)}, pluck="name")
    if not reviews:
        return
    if not frappe.conf.get("allow_tests") or frappe.session.user != "Administrator":
        frappe.throw("Booking fixture cleanup requires the test site's Administrator.", frappe.PermissionError)
    reference = {"reference_doctype": "DN Booking Review", "reference_name": ("in", reviews)}
    previous = frappe.flags.get("in_workflow_task_retention", False)
    frappe.flags.in_workflow_task_retention = True
    try:
        for name in frappe.get_all("Workflow Task", filters=reference, pluck="name"):
            frappe.delete_doc("Workflow Task", name, ignore_permissions=True, force=True)
    finally:
        frappe.flags.in_workflow_task_retention = previous
    for doctype in ("Workflow Process", "Workflow Document Context"):
        for name in frappe.get_all(doctype, filters=reference, pluck="name"):
            frappe.delete_doc(doctype, name, ignore_permissions=True, force=True,
                              flags={"in_workflow_scenario_service": True})
    frappe.db.delete("DN Booking Review", {"name": ("in", reviews)})
