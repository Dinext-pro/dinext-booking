from datetime import datetime, timedelta
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_booking import assignments, attendance, equipment, jobs, notifications, recurrence, reporting, reservations, waitlist
from dinext_booking.access import Access
from dinext_booking.api.v1 import availability, bookings, incidents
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

    def test_MAP_avatars_respect_both_users_privacy_and_the_booking_interval(self):
        self.place(self.alpha.name, self.desk.name)
        frappe.set_user("Administrator")
        group = frappe.get_doc({
            "doctype": "User Group", "name": "_Test Booking Group " + frappe.generate_hash(length=10),
            "user_group_members": [{"user": user.name} for user in (self.alpha, self.beta)],
        }).insert(ignore_permissions=True)
        change("DN Booking Location", self.dom.name, privacy_mode="Allowed Groups", occupant_group=group.name)
        frappe.clear_document_cache("DN Booking Location", self.dom.name)
        frappe.db.set_value("User", self.alpha.name, "user_image", "/files/occupant.png")
        start, end = self.slot

        def projection(who, left=start, right=end):
            frappe.set_user(who)
            return availability.get(self.dom.name, iso(left), iso(right))["resources"][0]

        self.assertNotIn("avatars", projection(self.beta.name))
        self.assertNotIn("avatars", projection("Administrator"))
        with patch("frappe.core.doctype.user.user.ask_pass_update"):
            self.beta.add_roles("Booking Facility Manager")
        grant(self.beta.name, self.dom.name, "View Occupants")
        visible = projection(self.beta.name)
        self.assertEqual(visible["avatars"], [{"label": self.alpha.full_name, "image": "/files/occupant.png"}])
        self.assertNotIn(self.alpha.name, str(visible))
        self.assertNotIn("avatars", projection(self.beta.name, end, end + timedelta(hours=1)))
        frappe.set_user("Administrator")
        group.set("user_group_members", [{"user": self.beta.name}])
        group.save(ignore_permissions=True)
        self.assertNotIn("avatars", projection(self.beta.name))

    def test_ACL_05_recipient_must_have_book(self):
        coordinator = make_user("Booking Coordinator")
        grant(coordinator.name, self.dom.name, "Book for Others", "View")
        no_scope = make_user("Booking User")
        frappe.set_user(coordinator.name)
        with self.assertRaises(frappe.PermissionError):
            reservations.create(request(self.desk.name, items=[{"resource": self.desk.name, "beneficiary": no_scope.name}]),
                                frappe.generate_hash(length=22))

    def test_SERIES_07_group_suggestion_keeps_the_only_eligible_place(self):
        flexible = self.alpha.name
        constrained = make_user("Booking User").name
        coordinator = make_user("Booking Coordinator").name
        first = make_resource(self.dom.name, capabilities=("Map", "Group Booking"))
        second = make_resource(self.dom.name, category=first.resource_type)
        limited, alternative = sorted((first.name, second.name))
        for operation in ("View", "Book"):
            insert("DN Booking Grant", subject_type="User", subject=constrained, booking_location=self.dom.name,
                   operation=operation, resource=limited, effect="Allow", enabled=1)
        grant(coordinator, self.dom.name, "View", "Book for Others")
        frappe.set_user(coordinator)
        suggestions = availability.suggest_group(self.dom.name, iso(self.slot[0]), iso(self.slot[1]),
                                                 [flexible, constrained], first.resource_type)
        self.assertEqual(suggestions, [{"resource": alternative, "beneficiary": flexible},
                                       {"resource": limited, "beneficiary": constrained}])
        result = reservations.create(request(first.name, items=suggestions), frappe.generate_hash(length=22))
        self.assertEqual(result["status"], "Confirmed")

    def test_TIME_04_TIME_09_buffers_and_reversed(self):
        doc = make_resource(self.dom.name, policy=make_policy(buffer_after=15).name)
        self.place(self.alpha.name, doc.name)
        with self.assertRaises(Conflict):
            self.place(self.beta.name, doc.name, start=self.slot[1], end=self.slot[1] + timedelta(hours=1))
        self.assertEqual(self.place(self.beta.name, doc.name, start=self.slot[1] + timedelta(minutes=15),
                                    end=self.slot[1] + timedelta(hours=1))["status"], "Confirmed")
        for end in (self.slot[0], self.slot[1]):
            with self.subTest(end=end), self.assertRaises(Conflict) as error:
                self.place(self.beta.name, doc.name, start=self.slot[1], end=end)
            self.assertEqual(error.exception.code, "INVALID_INTERVAL")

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

    def test_VISIT_07_extend_preserves_the_existing_interval_on_conflict(self):
        start, end = self.slot
        first = self.place(self.alpha.name, self.desk.name)["bookings"][0]
        self.place(self.beta.name, self.desk.name, start=end + timedelta(minutes=30), end=end + timedelta(hours=2))
        frappe.set_user(self.alpha.name)
        self.assertTrue(bookings.get(first)["can_extend"])
        acceptable = end + timedelta(minutes=30)
        booked = bookings.extend(first, iso(acceptable), frappe.generate_hash(length=22))
        self.assertEqual(booked["status"], "Confirmed")
        with self.assertRaises(Conflict):
            bookings.extend(first, iso(end + timedelta(hours=1)), frappe.generate_hash(length=22))
        self.assertEqual(bookings.get(first)["ends_at"], iso(acceptable))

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

    def test_AT_09_SERIES_03_preview_identifies_conflicting_occurrence(self):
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

    def test_AT_24_VISIT_03_VISIT_04_explicit_qr_only(self):
        first = make_resource(self.dom.name, policy=make_policy(requires_check_in=True, requires_qr=True).name)
        item = self.item_for(self.place(self.alpha.name, first.name))
        with patch("dinext_booking.attendance.now", return_value=item.starts_at):
            with self.assertRaises(frappe.PermissionError):
                attendance.check_in(item.name, self.alpha.name, self.desk.qr_token)
            one = attendance.check_in(item.name, self.alpha.name, first.qr_token)
            self.assertEqual(one, attendance.check_in(item.name, self.alpha.name, first.qr_token))
        self.assertEqual(frappe.db.count("DN Booking Log", {"booking": item.booking, "action": "Checked In"}), 1)

    def test_AT_17_EQUIP_01_EQUIP_06_EQUIP_10_custody(self):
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

    def test_AT_14_SERIES_09_assignment_release_and_protected_reservation(self):
        resource = make_resource(self.dom.name, capabilities=("Map", "Assignment"))
        start, end = self.slot
        assignment = assignments.assign("Administrator", resource.name, iso(start), iso(end), self.alpha.name)
        with self.assertRaises(Conflict) as refused:
            self.place(self.beta.name, resource.name)
        self.assertEqual(refused.exception.code, "ASSIGNED")
        released = assignments.release(self.alpha.name, assignment["assignment"], iso(start), iso(end))
        self.assertEqual(self.place(self.beta.name, resource.name)["status"], "Confirmed")
        with self.assertRaises(Conflict) as protected:
            assignments.revoke_release(self.alpha.name, released["release"])
        self.assertEqual(protected.exception.code, "BOOKING_CONFLICT")

    def test_AT_15_no_show_offers_the_remaining_bookable_period(self):
        policy = make_policy(requires_check_in=True, late_minutes=10, offer_minutes=10)
        desk = make_resource(self.dom.name, policy=policy.name)
        item = self.item_for(self.place(self.alpha.name, desk.name))
        start, end = self.slot
        entry = waitlist.join(self.beta.name, self.dom.name, iso(start), iso(end), desk.name)["entry"]
        late = start + timedelta(minutes=10)
        with (patch("dinext_booking.jobs.now", return_value=late),
              patch("dinext_booking.waitlist.now", return_value=late),
              patch("dinext_booking.reservations.now", return_value=late)):
            jobs.reconcile_use()
            self.assertEqual(frappe.db.get_value("DN Booking Item", item.name, "status"), "No Show")
            waitlist.process()
            offered = frappe.get_doc("DN Waitlist Entry", entry)
            self.assertEqual(offered.status, "Offered")
            self.assertEqual(offered.starts_at, start)
            self.assertEqual(offered.offered_start, start + timedelta(minutes=30))
            booking = waitlist.respond(self.beta.name, entry, True)["booking"]
        self.assertEqual(self.item_for({"bookings": [booking]}).starts_at, offered.offered_start)

    def test_AT_16_equipment_remains_unavailable_after_expected_return(self):
        resource = make_resource(self.dom.name, capabilities=("Handover",))
        item = self.item_for(self.place(self.alpha.name, resource.name))
        operator = make_user("Booking Operator")
        grant(operator.name, self.dom.name, "View", "Operate")
        with patch("dinext_booking.equipment.now", return_value=item.starts_at):
            equipment.handover(item.name, operator.name, "Issue")
        late = item.ends_at + timedelta(minutes=15)
        with (patch("dinext_booking.jobs.now", return_value=late),
              patch("dinext_booking.reservations.now", return_value=late)):
            jobs.reconcile_use()
            self.assertEqual(frappe.db.get_value("DN Booking Item", item.name, "status"), "Overdue")
            with self.assertRaises(Conflict) as refused:
                self.place(self.beta.name, resource.name, start=late, end=late + timedelta(hours=1))
            self.assertEqual(refused.exception.code, "BUSY")
        self.assertEqual(frappe.db.get_value("DN Resource", resource.name, "current_holder"), self.alpha.name)

    def test_AT_23_report_planned_and_recorded_against_net_capacity(self):
        from dinext_booking.policies import WEEKDAYS

        start = self.slot[0]
        end = start + timedelta(hours=4)
        building = make_location(group=True)
        lab = make_location(parent=building.location)
        policy = insert("DN Booking Policy", display_name=frappe.generate_hash(length=12), opening_mode="Set",
                        hours=[{"weekday": WEEKDAYS[start.weekday()], "opens_at": "09:00:00", "closes_at": "17:00:00"}])
        first = make_resource(lab.name, policy=policy.name)
        resources = [first, *(make_resource(lab.name, category=first.resource_type, policy=policy.name)
                              for _ in range(9))]
        for resource in resources[8:]:
            assignments.close_scope("Administrator", lab.name, resource.name, iso(start - timedelta(hours=1)),
                                    iso(start + timedelta(hours=7)), "Test closure")
        booking = self.place("Administrator", *(r.name for r in resources[:8]), start=start, end=end)["bookings"][0]
        version = frappe.db.get_value("DN Booking", booking, "active_version")
        for item in reservations.version_items(version):
            change("DN Booking Item", item.name, status="Completed", checked_in_at=start,
                   completed_at=start + timedelta(hours=3))
        rows = reporting.utilization(Access("Administrator"), building.name, start.date(), start.date())
        capacity = sum(r["capacity"] for r in rows)
        self.assertEqual(capacity, 3840)
        self.assertEqual(sum(r["planned"] for r in rows) / capacity, .5)
        self.assertEqual(sum(r["recorded"] for r in rows) / capacity, .375)
        self.assertEqual(len([r for r in rows if r["planned_percent"] is None]), 2)

    def test_AT_18_AT_19_incident_without_helpdesk_and_active_reservations(self):
        frappe.set_user(self.alpha.name)
        failure = "The synthetic item needs inspection"
        with patch("dinext_booking.integrations.helpdesk.settings", return_value=frappe._dict(enable_helpdesk=False)):
            saved = incidents.create(self.desk.name, failure, frappe.generate_hash(length=22))
        self.assertIsNone(saved["ticket"])
        incident = frappe.get_doc("DN Resource Incident", saved["incident"])
        self.assertEqual((incident.resource, incident.reported_by, incident.status), (self.desk.name, self.alpha.name, "Open"))
        self.assertEqual(self.place(self.alpha.name, self.desk.name)["status"], "Confirmed")

    def test_AT_25_INT_08_INT_10_I18N_07_delivery_retry_keeps_booking_and_uses_recipient_language(self):
        from dinext_booking.i18n import _

        russian = make_user("Booking User", lang="ru")
        grant(russian.name, self.dom.name, "View", "Book")
        with patch("dinext_booking.notifications.channels", return_value=[("Email", None)]):
            booking = self.place(russian.name, self.desk.name)["bookings"][0]
        delivery = frappe.db.get_value("DN Booking Outbox", {"booking": booking, "event": "Confirmed"}, "name")
        self.assertTrue(delivery)
        with (patch("dinext_booking.notifications.frappe.sendmail", side_effect=OSError("test provider unavailable")),
              patch("dinext_booking.notifications.frappe.log_error")):
            notifications._deliver(delivery)
        pending = frappe.get_doc("DN Booking Outbox", delivery)
        self.assertEqual((pending.status, pending.attempts), ("Pending", 1))
        self.assertEqual(frappe.db.get_value("DN Booking", booking, "status"), "Confirmed")
        with (patch("dinext_booking.notifications.now", return_value=pending.next_attempt_at),
              patch("dinext_booking.notifications.frappe.sendmail") as mail):
            notifications._deliver(delivery)
            notifications._deliver(delivery)
        mail.assert_called_once()
        self.assertEqual(mail.call_args.kwargs["recipients"], [russian.name])
        self.assertEqual(mail.call_args.kwargs["message"], _("Your booking was confirmed.",lang="ru"))
        self.assertEqual(frappe.db.get_value("DN Booking Outbox", delivery, "status"), "Sent")
