"""Register Booking with the native Dinext navigation and access providers."""

DESTINATIONS = {
    "My Bookings", "Booking Configuration", "Resource Utilization", "resource-booking",
    "booking-operations", "booking-plan-editor",
}


def provide():
    return {
        "priority": 25,
        "sources": {
            "Dinext": {"items": [{
                "section": "My Work", "element_type": "Workspace", "target": "My Bookings",
                "label": "My Bookings", "description": "Find an available resource or open your bookings.",
                "icon": "calendar",
            }]},
            "Settings": {"items": [{
                "section": "Workspaces", "element_type": "Workspace", "target": "Booking Configuration",
                "label": "Booking Configuration", "icon": "setting",
            }]},
        },
    }


def target_access(target, operation):
    if target.name not in DESTINATIONS:
        return None
    import frappe

    from dinext_booking.access import Access
    from dinext_booking.catalog import can_open

    scope = Access(frappe.session.user)
    if target.name == "Booking Configuration":
        return scope.is_config_admin or bool({"Edit Map", "Manage Resources"} & scope.operations)
    if not can_open():
        return False
    required = {
        "Resource Utilization": {"View Reports"},
        "booking-operations": {"View Reports", "Manage Bookings", "Operate"},
        "booking-plan-editor": {"Edit Map"},
    }.get(target.name)
    return not required or scope.operations is None or bool(required & scope.operations)
