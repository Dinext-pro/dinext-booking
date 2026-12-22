from datetime import datetime, timedelta
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_booking import attendance, equipment, recurrence, reservations, waitlist
from dinext_booking.access import Access
from dinext_booking.api.v1 import availability, bookings
from dinext_booking.core import Conflict, change, from_input, insert, iso, now, row
from dinext_booking.policies import effective
from dinext_booking.tests.factories import grant, make_calendar_slot, make_location, make_policy, make_resource, make_user, request


class BookingTestCase(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        frappe.db.savepoint("booking_test")
        self.addCleanup(frappe.db.rollback, save_point="booking_test")
        self.addCleanup(frappe.set_user, "Administrator")
        self.addCleanup(setattr, frappe.local, "message_log", [])
        # Use local transactions and real MariaDB without delivering notifications.
        mocked = patch("dinext_booking.notifications.frappe.enqueue")
        mocked.start()
        self.addCleanup(mocked.stop)
        self.dom = make_location()
        self.alpha = make_user("Booking User")
        self.beta = make_user("Booking User")
        grant(self.alpha.name, self.dom.name, "View", "Book")
        grant(self.beta.name, self.dom.name, "View", "Book")
        self.desk = make_resource(self.dom.name)
        self.slot = make_calendar_slot()

    def place(self, who, *resources, **options):
        frappe.set_user(who)
        return reservations.create(request(*resources, **options), frappe.generate_hash(length=22))

    def item_for(self, result):
        b = frappe.get_doc("DN Booking", result["bookings"][0])
        return reservations.version_items(b.active_version or b.proposed_version)[0]

    def test_AT_02_AT_12_AT_13_portal_booking_without_employee(self):
        result = self.place(self.alpha.name, self.desk.name)
        self.assertEqual(result["status"], "Confirmed")
        self.assertFalse(frappe.db.exists("Employee", {"user_id": self.alpha.name}))
        self.assertEqual(frappe.db.get_value("User", self.alpha.name, "user_type"), "Website User")
        self.assertEqual(bookings.list_my()[0]["booking"], result["bookings"][0])
        occupancy = availability.get(self.dom.name, iso(self.slot[0]), iso(self.slot[1]))
        self.assertEqual(occupancy["resources"][0]["state"], "mine")

    def test_AT_04_and_TIME_01_adjacent_and_atomic_bundle(self):
        self.place(self.alpha.name, self.desk.name)
        adjacent = self.place(self.beta.name, self.desk.name, start=self.slot[1], end=self.slot[1] + timedelta(hours=1))
        self.assertEqual(adjacent["status"], "Confirmed")
        portable = make_resource(self.dom.name, capabilities=("Handover",))
        count = frappe.db.count("DN Booking Item", {"resource": portable.name})
        with self.assertRaisesRegex(Conflict, "no longer available"):
            self.place(self.beta.name, portable.name, self.desk.name)
        self.assertEqual(frappe.db.count("DN Booking Item", {"resource": portable.name}), count)

    def test_AT_21_RACE_10_replay_and_body_mismatch(self):
        frappe.set_user(self.alpha.name)
        body = request(self.desk.name)
        key = frappe.generate_hash(length=22)
        self.assertEqual(reservations.create(body, key), reservations.create(body, key))
        self.assertEqual(frappe.db.count("DN Booking Item", {"resource": self.desk.name}), 1)
        with self.assertRaises(Conflict):
            reservations.create({**body, "purpose": "different"}, key)

    def test_ACL_04_ACL_08_ACL_10_current_access(self):
        result = self.place(self.alpha.name, self.desk.name)
        frappe.set_user(self.beta.name)
        data = availability.get(self.dom.name, iso(self.slot[0]), iso(self.slot[1]))
        self.assertEqual(data["resources"][0]["state"], "busy")
        self.assertNotIn("occupants", data["resources"][0])
        with self.assertRaises(frappe.PermissionError):
            bookings.get(result["bookings"][0])
        grant(self.beta.name, self.dom.name, "Book", deny=True)
        self.assertFalse(Access(self.beta.name).can("Book", self.dom.name, self.desk))

    def test_ACL_05_recipient_must_have_book(self):
        coordinator = make_user("Booking Coordinator")
        grant(coordinator.name, self.dom.name, "Book for Others", "View")
        no_scope = make_user("Booking User")
        frappe.set_user(coordinator.name)
        with self.assertRaises(frappe.PermissionError):
            reservations.create(request(self.desk.name, items=[{"resource": self.desk.name, "beneficiary": no_scope.name}]),
                                frappe.generate_hash(length=22))

    def test_TIME_04_TIME_09_buffers_and_reversed(self):
        doc = make_resource(self.dom.name, policy=make_policy(buffer_after=15).name)
        self.place(self.alpha.name, doc.name)
        with self.assertRaises(Conflict):
            self.place(self.beta.name, doc.name, start=self.slot[1], end=self.slot[1] + timedelta(hours=1))
        self.assertEqual(self.place(self.beta.name, doc.name, start=self.slot[1] + timedelta(minutes=15),
                                    end=self.slot[1] + timedelta(hours=1))["status"], "Confirmed")
        with self.assertRaises(Conflict):
            self.place(self.beta.name, doc.name, start=self.slot[1], end=self.slot[0])

    def test_TIME_10_repeated_or_nonexistent_time(self):
        with self.assertRaises(frappe.ValidationError):
            from_input("2027-03-28T02:30", "Europe/Berlin")
        with self.assertRaises(frappe.ValidationError):
            from_input("2027-10-31T02:30", "Europe/Berlin")
        early = from_input("2027-10-31T02:30+02:00", "Europe/Berlin")
        late = from_input("2027-10-31T02:30+01:00", "Europe/Berlin")
        self.assertEqual(late - early, timedelta(hours=1))

    def test_CFG_02_CFG_09_CFG_11_custom_type_and_policy_snapshot(self):
        p = make_policy(advance_days=0, buffer_after=0, release_on_no_show=False)
        resource = make_resource(self.dom.name, policy=p.name, capabilities=("Map", "Handover"))
        values = effective(resource)
        self.assertEqual(values["advance_days"], 0)
        self.assertFalse(values["release_on_no_show"])
        result = self.place(self.alpha.name, resource.name)
        row_data = self.item_for(result)
        self.assertIn('"handover":true', row_data.policy_snapshot)
        self.assertEqual(row_data.busy_until, row_data.ends_at)

    def test_FLOW_09_successful_move_ignores_its_previous_version(self):
        placed = self.place(self.alpha.name, self.desk.name)
        displaced = reservations.move(placed["bookings"][0], request(self.desk.name,
            start=self.slot[0] + timedelta(minutes=15), end=self.slot[1]+timedelta(minutes=15)),
            frappe.generate_hash(length=22))
        rows = frappe.get_all("DN Booking Item", filters={"resource": self.desk.name}, pluck="status")
        self.assertEqual(displaced["bookings"], placed["bookings"])
        self.assertCountEqual(rows, ["Confirmed", "Cancelled"])

    def test_SERIES_01_and_SERIES_06_bounded_series(self):
        frappe.set_user(self.alpha.name)
        result = recurrence.create(self.alpha.name, frappe.generate_hash(length=22), request(self.desk.name),
                                   "FREQ=WEEKLY;COUNT=3")
        self.assertEqual(len(result["bookings"]), 3)
        self.assertEqual(frappe.db.count("DN Booking", {"series": result["series"]}), 3)
        with self.assertRaises(frappe.ValidationError):
            recurrence.preview(self.alpha.name, request(self.desk.name), "FREQ=WEEKLY")

    def test_SERIES_04_SERIES_05_future_changes_preserve_wall_time(self):
        self.dom.timezone = "Europe/Berlin"
        self.dom.save(ignore_permissions=True)
        clock = datetime(2027, 3, 15, 12)
        start = from_input("2027-03-21T10:00", "Europe/Berlin")
        end = start + timedelta(hours=1)
        base = {**request(self.desk.name, start=start, end=end), "timezone": "Europe/Berlin"}
        with patch("dinext_booking.reservations.now", return_value=clock):
            result = recurrence.create(self.alpha.name, frappe.generate_hash(length=22), base,
                                       "FREQ=WEEKLY;UNTIL=20270404")
            self.assertEqual(len(result["bookings"]), 3)
            shifted_start = from_input("2027-03-28T11:00", "Europe/Berlin")
            shift = {**base, "starts_at": iso(shifted_start), "ends_at": iso(shifted_start + timedelta(hours=1))}
            recurrence.update(self.alpha.name, frappe.generate_hash(length=22), result["bookings"][1], "future", shift)
        versions = [frappe.db.get_value("DN Booking", booking, "active_version") for booking in result["bookings"]]
        starts = [frappe.db.get_value("DN Booking Version", version, "starts_at") for version in versions]
        self.assertEqual(starts, [start, shifted_start, shifted_start + timedelta(days=7)])

    def test_SERIES_03_preview_identifies_conflicting_occurrence(self):
        before, after = (moment + timedelta(weeks=2) for moment in self.slot)
        self.place(self.beta.name, self.desk.name, start=before, end=after)
        data = request(self.desk.name)
        found = recurrence.preview(self.alpha.name, data, "FREQ=WEEKLY;COUNT=3")
        self.assertEqual([bool(row["conflict"]) for row in found["occurrences"]], [False, False, True])
        frappe.db.savepoint("series_conflict")
        try:
            with self.assertRaises(Conflict):
                recurrence.create(self.alpha.name, frappe.generate_hash(length=22), data, "FREQ=WEEKLY;COUNT=3")
        finally:
            frappe.db.rollback(save_point="series_conflict")
        self.assertFalse(frappe.db.exists("DN Booking Series", {"organizer": self.alpha.name}))

    def test_VISIT_03_VISIT_04_explicit_qr_only(self):
        first = make_resource(self.dom.name, policy=make_policy(requires_check_in=True, requires_qr=True).name)
        item = self.item_for(self.place(self.alpha.name, first.name))
        with patch("dinext_booking.attendance.now", return_value=item.starts_at):
            with self.assertRaises(frappe.PermissionError):
                attendance.check_in(item.name, self.alpha.name, self.desk.qr_token)
            one = attendance.check_in(item.name, self.alpha.name, first.qr_token)
            self.assertEqual(one, attendance.check_in(item.name, self.alpha.name, first.qr_token))
        self.assertEqual(frappe.db.count("DN Booking Log", {"booking": item.booking, "action": "Checked In"}), 1)

    def test_EQUIP_01_EQUIP_06_EQUIP_10_custody(self):
        tech1, tech2 = (make_resource(self.dom.name, capabilities=("Handover",)) for _ in range(2))
        result = self.place(self.alpha.name, tech1.name, tech2.name)
        operator = make_user("Booking Operator")
        grant(operator.name, self.dom.name, "View", "Operate")
        booking = frappe.get_doc("DN Booking", result["bookings"][0])
        items = reservations.version_items(booking.active_version)
        with patch("dinext_booking.equipment.now", return_value=self.slot[0]):
            for item in items:
                self.assertEqual(equipment.handover(item.name, operator.name, "Issue")["status"], "Issued")
            self.assertEqual(equipment.handover(items[0].name, operator.name, "Return")["status"], "Returned")
        self.assertEqual(frappe.db.get_value("DN Resource", items[1].resource, "current_holder"), self.alpha.name)
        reservations.cancel_booking(self.alpha.name, booking.name)
        self.assertEqual(frappe.db.get_value("DN Booking Item", items[1].name, "status"), "Issued")

    def test_VISIT_08_VISIT_09_waitlist_offers(self):
        self.place(self.alpha.name, self.desk.name)
        entry = waitlist.join(self.beta.name, self.dom.name, iso(self.slot[0]), iso(self.slot[1]), self.desk.name)
        before = self.item_for({"bookings": [frappe.db.get_value("DN Booking Item", {"resource": self.desk.name}, "booking")]})
        reservations.cancel_booking(self.alpha.name, before.booking)
        waitlist.process()
        self.assertEqual(frappe.db.get_value("DN Waitlist Entry", entry["entry"], "status"), "Offered")
        returned = waitlist.respond(self.beta.name, entry["entry"], True)
        self.assertEqual(returned["status"], "Accepted")
        self.assertEqual(frappe.db.count("DN Booking Item", {"resource": self.desk.name, "status": "Confirmed"}), 1)
