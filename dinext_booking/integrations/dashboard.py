"""Register Booking with the native Dinext navigation and access providers."""

BOOKING_CONFIGURATION = "Booking Configuration"
ANALYTICS_CHARTS = {
    "booking-activity-by-day": "Booking Activity by Day",
    "booking-status-breakdown": "Booking Status Breakdown",
    "booking-activity-by-location": "Booking Activity by Location",
    "booking-resources-by-type": "Booking Resources by Type",
}

CONFIGURATION_SECTIONS = {
    "Booking Rules and Access": (
        (
            "DocType", "DN Booking Settings", "Booking Settings", "es-line-settings",
            "Enable the booking portal and integrations. Set the default policy and choose which actions each role can perform.",
        ),
        (
            "DocType", "DN Booking Grant", "Location Access", "es-line-people",
            "Grant or deny actions for users, groups and roles at particular locations or resources.",
        ),
        (
            "DocType", "DN Booking Policy", "Policies", "es-line-calender",
            "Set booking hours, duration, limits, check-in and approval rules.",
        ),
        (
            "DocType", "DN Policy Binding", "Policy Bindings", "es-line-link",
            "Apply a policy across the site or to a company, location, resource type or specific resource.",
        ),
        (
            "DocType", "DN Booking Notification Rule", "Booking Notification Rule", "es-line-notifications",
            "Choose who receives booking notifications, when to send them and which channels to use.",
        ),
    ),
    "Resources and Floor Plans": (
        (
            "DocType", "DN Booking Location Type", "Location Types", "es-line-folder",
            "Define categories for buildings, floors, parking areas and other locations.",
        ),
        (
            "DocType", "DN Booking Location", "Locations", "es-line-location",
            "Choose where booking is available. Set the time zone, holiday calendar and visibility of names and avatars.",
        ),
        (
            "DocType", "DN Resource Type", "Resource Types", "es-line-bullet-list",
            "Define what people can book and which actions each resource type supports.",
        ),
        (
            "DocType", "DN Resource Feature", "Characteristics", "es-line-filter",
            "Set up filters for choosing a resource, such as a monitor or video conferencing.",
        ),
        (
            "DocType", "DN Resource", "Resources", "es-line-storage",
            "Add bookable desks, rooms, parking spaces and equipment. Set their location, capacity and features.",
        ),
        (
            "Page", "booking-plan-editor", "Booking Plan Editor", "es-line-edit",
            "Upload a floor drawing, place resources on it and publish the map for booking.",
        ),
        (
            "DocType", "DN Floor Plan", "Floor Plans", "es-line-plans",
            "Find published maps, drafts and previous versions for each location.",
        ),
    ),
    "Operations and Reports": (
        (
            "URL", "/app/booking-operations?report=assignments", "Assignments", "es-line-pin",
            "Review which resources are assigned to users or groups, and for which dates.",
        ),
        (
            "URL", "/app/booking-operations?report=closures", "Closures", "es-line-lock",
            "See when locations or individual resources are closed for booking.",
        ),
        (
            "URL", "/app/booking-operations?report=incidents", "Resource Incidents", "es-line-alert-triangle",
            "Review problems reported by users and track their resolution.",
        ),
        (
            "Page", "booking-operations", "Booking Operations", "es-line-manage",
            "Review bookings and arrivals, check equipment in or out, and manage unavailability.",
        ),
        (
            "Report", "Resource Utilization", "Resource Utilization", "es-line-chart",
            "Compare planned and recorded use by location, period and resource type.",
        ),
    ),
}


def configuration_source():
    return {
        "sections": [{"section": title, "card_columns": 3} for title in CONFIGURATION_SECTIONS],
        "items": [
            {
                "section": section,
                "element_type": kind,
                "target": target,
                "label": label,
                "description": description,
                "icon": icon,
            }
            for section, cards in CONFIGURATION_SECTIONS.items()
            for kind, target, label, icon, description in cards
        ],
    }


DESTINATIONS = {
    "My Bookings", BOOKING_CONFIGURATION, "Resource Utilization", "resource-booking",
    "booking-operations", "booking-plan-editor",
}


def dashboard_sources():
    return {
        BOOKING_CONFIGURATION: configuration_source(),
        "Dinext": {"items": [{
            "section": "My Work", "element_type": "Workspace", "target": "My Bookings",
            "label": "My Bookings", "description": "Find an available resource or open your bookings.",
            "icon": "calendar",
        }]},
        "Settings": {"items": [{
            "section": "Workspaces", "element_type": "Workspace", "target": BOOKING_CONFIGURATION,
            "label": BOOKING_CONFIGURATION,
            "description": "Manage booking access, resources, floor plans and policies.",
            "icon": "setting",
        }]},
    }


def provide():
    from dinext_booking.i18n import _

    section = "section-booking-analytics"
    widgets = [
        {
            "id": section,
            "kind": "section",
            "title": _("Booking Analytics"),
            "description": _("Booking activity covers the last 14 days by default."),
        },
        *[
            {"id": chart_id, "kind": "chart", "target": name, "parent": section, "w": 6}
            for chart_id, name in ANALYTICS_CHARTS.items()
        ],
    ]
    return {
        "priority": 25,
        "pages": {BOOKING_CONFIGURATION: {"widgets": widgets}},
        "sources": dashboard_sources(),
    }


def target_access(target, operation):
    if target.name not in DESTINATIONS:
        return None
    import frappe

    from dinext_booking.access import Access
    from dinext_booking.catalog import can_open

    scope = Access(frappe.session.user)
    if target.name == BOOKING_CONFIGURATION:
        return scope.is_config_admin or bool({"Edit Map", "Manage Resources"} & scope.operations)
    if not can_open():
        return False
    required = {
        "Resource Utilization": {"View Reports"},
        "booking-operations": {"View Reports", "Manage Bookings", "Operate"},
        "booking-plan-editor": {"Edit Map"},
    }.get(target.name)
    return not required or scope.operations is None or bool(required & scope.operations)
