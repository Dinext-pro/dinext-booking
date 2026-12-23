"""Add authorized Booking destinations to the existing Dinext workspace."""

DESTINATIONS = {"Booking", "Booking Management", "Resource Utilization", "resource-booking", "booking-operations"}


def provide():
    return {
        "priority": 25,
        "sources": {"Dinext": {"items": [
            {"section": "My Work", "element_type": "Workspace", "target": "Booking", "label": "Booking",
             "description": "Find an available resource or open your bookings.", "icon": "calendar"},
            {"section": "My Work", "element_type": "Workspace", "target": "Booking Management",
             "label": "Booking Management", "description": "Review usage and operate resource reservations.",
             "icon": "calendar"},
        ]}},
    }


def target_access(target, operation):
    if target.name not in DESTINATIONS:
        return None
    from dinext_booking.access import Access
    from dinext_booking.catalog import can_open
    import frappe
    if not can_open():
        return False
    if target.name in {"Booking Management", "Resource Utilization", "booking-operations"}:
        ops = Access(frappe.session.user).operations
        return ops is None or bool({"View Reports", "Manage Bookings", "Operate"}.intersection(ops))
    return True
