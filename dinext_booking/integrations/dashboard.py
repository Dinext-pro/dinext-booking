"""Register Booking with the native Dinext navigation and access providers."""

BOOKING_CONFIGURATION = "Booking Configuration"
ANALYTICS_CHARTS = {
    "booking-activity-by-day": "Booking Activity by Day",
    "booking-status-breakdown": "Booking Status Breakdown",
    "booking-activity-by-location": "Booking Activity by Location",
    "booking-resources-by-type": "Booking Resources by Type",
}

CONFIGURATION_SECTIONS = {
    "Operations and Reports": (
        (
            "Page", "booking-operations", "Booking Operations", "es-line-table-view",
            "Bookings, arrivals and equipment handover.",
        ),
        (
            "Report", "Resource Utilization", "Resource Utilization", "es-line-chart",
            "Planned and actual use by period.",
        ),
        (
            "URL", "/app/booking-operations?report=assignments", "Assignments", "es-line-pin",
            "Who has each resource and for how long.",
        ),
        (
            "URL", "/app/booking-operations?report=closures", "Closures", "es-line-lock",
            "When locations or resources are unavailable.",
        ),
        (
            "URL", "/app/booking-operations?report=incidents", "Resource Incidents", "es-line-alert-triangle",
            "Reported issues and their resolution.",
        ),
    ),
    "Resources and Floor Plans": (
        (
            "DocType", "DN Booking Location", "Locations", "es-line-location",
            "Time zones, holidays and occupant privacy.",
        ),
        (
            "DocType", "DN Resource", "Resources", "es-line-tiles",
            "Desks, rooms, parking spaces and equipment.",
        ),
        (
            "Page", "booking-plan-editor", "Booking Plan Editor", "es-line-edit",
            "Upload a plan, place resources and publish.",
        ),
        (
            "DocType", "DN Floor Plan", "Floor Plans", "es-line-image",
            "Published maps, drafts and previous versions.",
        ),
        (
            "DocType", "DN Booking Location Type", "Location Types", "es-line-tag",
            "Categories for buildings, floors and other areas.",
        ),
        (
            "DocType", "DN Resource Type", "Resource Types", "es-line-bullet-list",
            "What users can book and how.",
        ),
        (
            "DocType", "DN Resource Feature", "Characteristics", "es-line-filter",
            "Filters such as monitors or video conferencing.",
        ),
    ),
    "Booking Rules and Access": (
        (
            "DocType", "DN Booking Settings", "Booking Settings", "es-line-settings",
            "Portal, integrations, default policy and roles.",
        ),
        (
            "DocType", "DN Booking Grant", "Location Access", "es-line-people",
            "Permissions for users, groups and roles.",
        ),
        (
            "DocType", "DN Booking Policy", "Booking Policies", "es-line-calender",
            "Hours, limits, check-in and approvals.",
        ),
        (
            "DocType", "DN Policy Binding", "Policy Bindings", "es-line-link",
            "Where each booking policy applies.",
        ),
        (
            "DocType", "DN Booking Notification Rule", "Booking Notifications", "es-line-notifications",
            "Recipients, events and delivery channels.",
        ),
    ),
}


def configuration_source():
    return {
        "sections": [{"section": title, "card_columns": 1, "w": 4} for title in CONFIGURATION_SECTIONS],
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
    from dinext_common.dinext_dashboard.providers.navigation import card_id

    from dinext_booking.i18n import _

    sources = dashboard_sources()
    section = "section-booking-analytics"
    widgets = [
        {
            "id": section,
            "kind": "section",
            # Reserve the first row before the dashboard packs the navigation groups.
            "x": 0,
            "y": 0,
            "w": 12,
            "title": _("Booking Analytics"),
            "description": _("Booking activity covers the last 14 days by default."),
        },
        *[
            {"id": chart_id, "kind": "chart", "target": name, "parent": section, "w": 6, "auto_height": True}
            for chart_id, name in ANALYTICS_CHARTS.items()
        ],
    ]
    return {
        "priority": 25,
        "pages": {
            BOOKING_CONFIGURATION: {"widgets": widgets, "compact_cards": True, "mobile_fit_content": True},
        },
        "sources": sources,
        # Compact lists use the natural height of each translated link.
        "patches": [
            {
                "page": BOOKING_CONFIGURATION,
                "action": "update",
                "id": card_id(BOOKING_CONFIGURATION, item),
                "values": {"auto_height": True},
            }
            for item in sources[BOOKING_CONFIGURATION]["items"]
        ],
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
