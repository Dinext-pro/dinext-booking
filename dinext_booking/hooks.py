app_name = "dinext_booking"
app_title = "Dinext Booking"
app_publisher = "Dinext"
app_description = "Configurable resource booking for Dinext and Frappe"
app_email = "info@dinext.ru"
app_license = "GPL-3.0"
required_apps = ["frappe", "erpnext", "dinext_common"]

before_install = "dinext_booking.install.before_install"
after_install = "dinext_booking.install.after_install"
after_migrate = ["dinext_booking.install.ensure_indexes", "dinext_booking.approvals.install_workflow"]
app_include_js = ["/assets/dinext_booking/js/desk_routes.js"]
app_include_css = ["/assets/dinext_booking/css/booking_dashboard.css"]
dinext_settings_workspace_children = ["Booking Configuration"]
add_to_apps_screen = [
    {
        "name": "dinext_booking",
        "logo": "/assets/dinext_booking/images/booking.svg",
        "title": "Dinext Booking",
        "route": "/app/resource-booking",
        "has_permission": "dinext_booking.catalog.can_open",
    }
]
standard_portal_menu_items = [
    {"title": "Booking", "route": "/booking", "reference_doctype": "DN Resource", "role": "Booking User"},
]
website_route_rules = [
    {"from_route": "/booking/my", "to_route": "booking"},
    {"from_route": "/booking/reservation/<booking_name>", "to_route": "booking"},
    {"from_route": "/booking/resource/<qr_code>", "to_route": "booking"},
    {"from_route": "/booking/equipment", "to_route": "booking"},
    {"from_route": "/booking/assignments", "to_route": "booking"},
    {"from_route": "/booking/waitlist", "to_route": "booking"},
    {"from_route": "/booking/favorites", "to_route": "booking"},
]
doctype_js = {"Event": "public/js/event.js", "Project": "public/js/project.js",
              "DN Booking Settings": "public/js/settings.js", "Asset": "public/js/asset.js"}
doc_events = {
    "Event": {
        "validate": "dinext_booking.integrations.calendar.update_event",
        "on_trash": "dinext_booking.integrations.calendar.block_event_delete",
    },
    "DN Booking Grant": {"on_update": "dinext_booking.jobs.schedule_access_change",
                         "after_delete": "dinext_booking.jobs.schedule_access_change"},
    "Asset": {"on_update": "dinext_booking.integrations.assets.flag_conflicts"},
    "Asset Repair": {"on_update": "dinext_booking.integrations.assets.flag_repair"},
}
scheduler_events = {
    "cron": {"* * * * *": [
        "dinext_booking.jobs.expire_holds",
        "dinext_booking.waitlist.process",
        "dinext_booking.jobs.reconcile_use",
        "dinext_booking.notifications.drain",
    ]},
    "hourly": ["dinext_booking.jobs.reconcile_access"],
    "daily": ["dinext_booking.jobs.cleanup"],
}

workflow_approval_candidate_sources = {"DN Booking Review": ["Booking Request Approver Group"]}
workflow_approval_domain_handlers = {
    "DN Booking Review": {
        "resolve_approvers": "dinext_booking.approvals.resolve_approvers",
        "recheck_transition_candidates": "dinext_booking.approvals.recheck_candidates",
        "validate_vote": "dinext_booking.approvals.validate_vote",
    }
}
workflow_approval_lock_dependencies = ["dinext_booking.approvals.dependencies"]
workflow_scenario_final_states = {
    "Dinext Booking Approval": ["Booking Approved", "Booking Rejected", "Booking Approval Closed"],
}
has_permission = {"DN Booking Review": "dinext_booking.approvals.has_review_permission"}
permission_query_conditions = {"DN Booking Review": "dinext_booking.approvals.review_query"}
final_has_permission = {"DN Resource": "dinext_booking.catalog.resource_document_read"}
final_permission_query_conditions = {"DN Resource": "dinext_booking.catalog.resource_query"}
dinext_dashboard_providers = ["dinext_booking.integrations.dashboard.provide"]

dinext_dashboard_target_access = ["dinext_booking.integrations.dashboard.target_access"]
