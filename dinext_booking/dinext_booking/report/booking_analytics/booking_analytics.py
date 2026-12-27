import frappe
from frappe.utils import formatdate

from dinext_booking.access import Access
from dinext_booking.core import actor, settings
from dinext_booking.i18n import _
from dinext_booking.reporting import booking_analytics


def execute(filters=None):
    filters = frappe._dict(filters or {})
    group = filters.group_by or "Day"
    groups = {
        "Day": (_("Day"), "line"),
        "Status": (_("Status"), "donut"),
        "Booking Location": (_("Booking Location"), "bar"),
        "Resource Type": (_("Resource Type"), "bar"),
    }
    if not isinstance(group, str) or group not in groups:
        frappe.throw(_("Choose a valid booking analytics grouping."))
    group_label, chart_type = groups[group]
    count_label = _("Resources") if group == "Resource Type" else _("Resource Bookings")
    columns = [
        {"label": group_label, "fieldname": "group", "fieldtype": "Date" if group == "Day" else "Data", "width": 220},
        {"label": count_label, "fieldname": "count", "fieldtype": "Int", "width": 155},
    ]
    counts = booking_analytics(Access(actor()), group, filters.from_date, filters.to_date) if settings().enabled else {}
    if group == "Day":
        rows = [{"group": day, "count": count} for day, count in counts.items()]
        labels = [formatdate(day, "dd.MM") for day in counts]
    else:
        rows = [{"group": group_name(group, key), "count": count} for key, count in counts.items()]
        rows.sort(key=lambda row: (-row["count"], row["group"].casefold()))
        labels = [row["group"] for row in rows]

    data = {}
    if rows:
        data = {
            "labels": labels,
            "datasets": [{"name": count_label, "values": [row["count"] for row in rows]}],
        }
    return columns, rows, None, {
        "type": chart_type,
        "fieldtype": "Int",
        "disableEntryAnimation": True,
        "animate": False,
        "data": data,
    }


def group_name(group, key):
    if group == "Resource Type":
        label = frappe.get_cached_value("DN Resource Type", key, "display_name") or key
        return _(label, context="Dinext Booking resource types")
    if group == "Booking Location":
        return _(key, context="Dinext Booking location")
    return _(key) if key else _("Unknown")
