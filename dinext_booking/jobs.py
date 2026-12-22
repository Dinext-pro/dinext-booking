from datetime import timedelta

import frappe

from .core import change, json_value, now, row, settings
from .notifications import notify
from .reservations import finish_request, status_from_items


def expire_holds():
    clock = now()
    rows = frappe.get_all("DN Booking Request", filters={"status": "Pending Approval", "hold_until": ("<=", clock)},
                          pluck="name", limit=settings().scheduler_batch)
    for name in rows:
        finish_request(name, "Expired")


def reconcile_use():
    clock = now()
    batch = settings().scheduler_batch
    rows = frappe.get_all("DN Booking Item", filters={"status": ("in", ["Confirmed", "Checked In", "Issued"]),
                              "starts_at": ("<=", clock)}, fields=["name", "resource", "booking"],
                          limit=batch * 4, order_by="starts_at asc")
    for pointer in rows:
        row("DN Booking", pointer.booking)
        row("DN Resource", pointer.resource)
        item = row("DN Booking Item", pointer.name)
        status = item.status
        effective_policy = json_value(item.policy_snapshot, expected=dict)
        if status == "Confirmed" and effective_policy["requires_check_in"] and effective_policy["release_on_no_show"] and (
            clock >= item.starts_at + timedelta(minutes=effective_policy["late_minutes"])
        ):
            status = "No Show"
        elif status in ("Confirmed", "Checked In") and clock >= item.ends_at:
            status = "Completed"
        elif status == "Issued" and clock >= item.ends_at:
            status = "Overdue"
        if status != item.status:
            change("DN Booking Item", item.name, status=status,
                   completed_at=None if status == "Overdue" else min(clock, item.ends_at))
            status_from_items(item.booking)
            if status in ("No Show", "Overdue"):
                recipient = frappe.db.get_value("DN Resource", item.resource, "current_holder") or item.beneficiary
                notify([recipient], "Equipment Overdue" if status == "Overdue" else status,
                       item.name, booking=item.booking)
            frappe.publish_realtime("dinext_booking_availability_changed", {}, after_commit=True)

def cleanup():
    if not settings().enabled:
        return
    for doctype, extra, days in (
        ("DN Booking Command", {}, settings().command_retention_days),
        ("DN Booking Outbox", {"status": "Sent"}, settings().outbox_retention_days),
    ):
        filters = {**extra, "creation": ("<", now() - timedelta(days=days))}
        ids = frappe.get_all(doctype, filters=filters, pluck="name", limit=settings().scheduler_batch)
        if ids:
            frappe.db.delete(doctype, filters={"name": ("in", ids)})
