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
                if status == "Overdue":
                    future = frappe.get_all("DN Booking Item",filters={"resource":item.resource,
                        "status":"Confirmed","starts_at":(">=",clock)},fields=["booking","beneficiary"],
                        order_by="starts_at asc",limit=settings().scheduler_batch)
                    for reservation in future:
                        organizer=frappe.db.get_value("DN Booking",reservation.booking,"organizer")
                        notify([organizer,reservation.beneficiary], "Equipment Overdue",
                               f"{item.name}:{reservation.booking}", booking=reservation.booking)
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


def reconcile_access():
    from .access import Access
    from .reservations import request_versions, version_items

    clock = now()
    if not settings().enabled:
        return
    def retains_access(item, organizer):
        resource = frappe.get_cached_doc("DN Resource", item.resource)
        user_scope = Access(item.beneficiary)
        owner_scope = Access(organizer)
        return (frappe.get_cached_value("User", item.beneficiary, "enabled")
                and frappe.get_cached_value("User", organizer, "enabled")
                and user_scope.can("View", resource.booking_location, resource)
                and user_scope.can("Book", resource.booking_location, resource)
                and owner_scope.can("View", resource.booking_location, resource)
                and owner_scope.can("Book" if organizer == item.beneficiary else "Book for Others",
                                    resource.booking_location, resource))
    pending = frappe.get_all("DN Booking Request", filters={"status": "Pending Approval", "hold_until": (">", clock)},
                             fields=["name","organizer"], limit=settings().scheduler_batch)
    for request in pending:
        affected = [item for v in request_versions(request.name) for item in version_items(v.name)]
        if any(not retains_access(item, request.organizer) for item in affected):
            finish_request(request.name, "Cancelled")
    confirmed = frappe.get_all("DN Booking Item", filters={"status":"Confirmed","starts_at":(">",clock)},
                              fields=["name","booking","booking_location","resource","beneficiary"],
                              limit=settings().scheduler_batch, order_by="starts_at asc")
    for item in confirmed:
        organizer = frappe.db.get_value("DN Booking", item.booking, "organizer")
        if not retains_access(item, organizer):
            manager_group = frappe.db.get_value("DN Booking Location", item.booking_location, "manager_group")
            if manager_group:
                managers = [user for user in frappe.get_all("User Group Member", filters={"parent":manager_group}, pluck="user")
                            if Access(user).can("Manage Bookings", item.booking_location,
                                                frappe.get_cached_doc("DN Resource",item.resource))]
                notify(managers,"Access Review",item.name,booking=item.booking)


def schedule_access_change(doc, method=None):
    frappe.enqueue("dinext_booking.jobs.reconcile_access", queue="short", enqueue_after_commit=True)
