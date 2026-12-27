from datetime import datetime, time, timedelta
from unittest.mock import patch

import frappe
from frappe.desk.query_report import run
from frappe.tests.utils import FrappeTestCase

from dinext_booking import reservations
from dinext_booking.core import as_local, from_input
from dinext_booking.policies import location_timezone
from dinext_booking.tests.factories import grant, make_calendar_slot, make_location, make_resource, make_user, request


class TestBookingAnalytics(FrappeTestCase):
    def test_counts_follow_report_scope_and_exclude_superseded_positions(self):
        frappe.set_user("Administrator")
        self.addCleanup(frappe.set_user, "Administrator")
        self.addCleanup(setattr, frappe.local, "message_log", [])
        frappe.db.savepoint("booking_analytics")
        self.addCleanup(frappe.db.rollback, save_point="booking_analytics")
        self.enterContext(patch("frappe.enqueue"))

        allowed, hidden = make_location(), make_location()
        visible_desk = make_resource(allowed.name)
        hidden_desk = make_resource(hidden.name, category=visible_desk.resource_type)
        viewer = make_user("Booking Analyst").name
        grant(viewer, allowed.name, "View", "View Reports")
        grant(viewer, hidden.name, "View")

        zone = location_timezone(None)
        day = as_local(make_calendar_slot()[0], zone).date()
        start = from_input(datetime.combine(day, time(12)), zone)
        created = reservations.create(request(visible_desk.name, start=start, end=start + timedelta(hours=1)),
                                      frappe.generate_hash(length=22))["bookings"][0]
        reservations.move(created, request(visible_desk.name, start=start + timedelta(hours=2),
                                           end=start + timedelta(hours=3)), frappe.generate_hash(length=22))
        reservations.create(request(hidden_desk.name, start=start, end=start + timedelta(hours=1)),
                            frappe.generate_hash(length=22))
        frappe.set_user(viewer)

        def report(group, start_day=day, end_day=day):
            return run("Booking Analytics", filters={"group_by": group, "from_date": str(start_day),
                       "to_date": str(end_day)}, ignore_prepared_report=True)

        self.assertEqual(report("Day")["chart"]["data"]["datasets"][0]["values"], [1])
        self.assertEqual(report("Status")["result"], [{"group": "Confirmed", "count": 1}])
        self.assertEqual(report("Booking Location")["result"], [{"group": allowed.name, "count": 1}])
        following = day + timedelta(days=1)
        self.assertEqual(report("Booking Location", following, following)["result"], [])
        category = frappe.get_cached_value("DN Resource Type", visible_desk.resource_type, "display_name")
        self.assertEqual(report("Resource Type", following, following)["result"], [{"group": category, "count": 1}])
        with self.assertRaises(frappe.ValidationError):
            report("Day", day, day + timedelta(days=93))
