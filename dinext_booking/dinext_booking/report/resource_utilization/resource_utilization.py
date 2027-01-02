import frappe
from dinext_booking.i18n import _

from dinext_booking.access import Access
from dinext_booking.core import actor
from dinext_booking.reporting import utilization


def execute(filters=None):
    values = frappe._dict(filters or {})
    columns = [
        {"label": _("Resource"), "fieldname": "label", "fieldtype": "Data", "width": 220},
        {"label": _("Capacity in Minutes"), "fieldname": "capacity", "fieldtype": "Float", "width": 145},
        {"label": _("Planned Minutes"), "fieldname": "planned", "fieldtype": "Float", "width": 145},
        {"label": _("Recorded Minutes"), "fieldname": "recorded", "fieldtype": "Float", "width": 145},
        {"label": _("Planned Utilization"), "fieldname": "planned_percent", "fieldtype": "Percent", "width": 150},
        {"label": _("Recorded Utilization"), "fieldname": "recorded_percent", "fieldtype": "Percent", "width": 150},
    ]
    if not values.location:
        return columns, [], _("Select a location")
    if not (values.from_date and values.to_date):
        return columns, []
    return columns, utilization(Access(actor()), values.location, values.from_date, values.to_date, values.resource_type)
