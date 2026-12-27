"""Booking and policy scenarios supplementing the focused domain and browser suites."""

from datetime import timedelta
from unittest.mock import patch

import frappe
from dinext_common.workflow_approval import api as workflow
from frappe.tests.utils import FrappeTestCase

from dinext_booking import assignments, jobs, recurrence, reporting, reservations, waitlist
from dinext_booking.access import Access
from dinext_booking.api.v1 import availability, bookings, equipment
from dinext_booking.core import Conflict, change, insert, iso, json_value, settings
from dinext_booking.policies import WEEKDAYS, effective
from dinext_booking.tests.factories import code, grant, make_calendar_slot, make_location, make_policy, make_resource, make_user, request


class TestBookingAcceptance(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.addCleanup(frappe.set_user, "Administrator")
        self.addCleanup(setattr, frappe.local, "message_log", [])
        frappe.db.savepoint("booking_acceptance_case")
        self.addCleanup(frappe.db.rollback, save_point="booking_acceptance_case")
        self.enterContext(patch("frappe.enqueue"))
        self.floor = make_location()
        self.owner = self.user()
        self.other = self.user()
        self.start, self.end = make_calendar_slot()

    def key(self):
        return frappe.generate_hash(length=22)

    def user(self, *roles, operations=("View", "Book")):
        person = make_user(*(roles or ("Booking User",))).name
        grant(person, self.floor.name, *operations)
        return person

    def place(self, user, *resources, **data):
        frappe.set_user(user)
        return bookings.create(request(*resources, **data), self.key())

    def position(self, result, resource=None):
        filters = {"request": result["request"]}
        if resource:
            filters["resource"] = resource
        return frappe.get_doc("DN Booking Item", frappe.db.get_value("DN Booking Item", filters, "name"))

    def approval_policy(self, *members):
        group = frappe.get_doc({"doctype": "User Group", "name": code("Acceptance reviewers"),
                                "user_group_members": [{"user": user} for user in members]}).insert(
                                    ignore_permissions=True)
        return insert("DN Booking Policy", display_name=code("Acceptance approval"),
                      approval_groups_mode="Set", approval_groups=[{"user_group": group.name}],
                      rules=[{"setting": "approval_required", "mode": "Set", "value": "true"}])

    def task(self, result, approver):
        review = frappe.db.get_value("DN Booking Review", {"request": result["request"]}, "name")
        return frappe.db.get_value("Workflow Task", {"reference_doctype": "DN Booking Review",
                                                   "reference_name": review, "approver": approver}, "name")

    def holiday(self, date):
        calendar = frappe.get_doc({"doctype": "Holiday List", "holiday_list_name": code("Holiday"),
                                   "from_date": date - timedelta(days=7), "to_date": date + timedelta(days=7),
                                   "holidays": [{"holiday_date": date, "description": "Synthetic holiday"}]}).insert(
                                       ignore_permissions=True)
        self.floor.holiday_list = calendar.name
        self.floor.save(ignore_permissions=True)

    def expect_conflict(self, error, call, *args, **kwargs):
        with self.assertRaises(Conflict) as context:
            call(*args, **kwargs)
        self.assertEqual(context.exception.code, error)

    def process_waitlist(self, moment=None):
        get_all = frappe.get_all

        def fixture_only(doctype, *args, **kwargs):
            if doctype == "DN Waitlist Entry":
                kwargs["filters"] = {**kwargs.get("filters", {}), "booking_location": self.floor.name}
            return get_all(doctype, *args, **kwargs)

        with patch.object(frappe, "get_all", side_effect=fixture_only):
            if moment:
                with patch("dinext_booking.waitlist.now", return_value=moment):
                    waitlist.process()
            else:
                waitlist.process()

    def test_AT_04_conflict_on_equipment_recommends_only_eligible_replacement(self):
        desk = make_resource(self.floor.name)
        kit = make_resource(self.floor.name, capabilities=("Handover",))
        spare = make_resource(self.floor.name, category=kit.resource_type)
        hidden = make_resource(self.floor.name, category=kit.resource_type)
        insert("DN Booking Grant", subject_type="User", subject=self.owner, booking_location=self.floor.name,
               operation="Book", effect="Deny", resource=hidden.name, enabled=1)
        self.place(self.other, kit.name)
        self.expect_conflict("BUSY", self.place, self.owner, desk.name, kit.name)
        details = frappe.local.response["booking_error"]
        self.assertEqual(details["resource"], kit.name)
        self.assertEqual(details["alternatives"], [{"id": spare.name, "label": spare.display_name}])
        self.assertEqual(frappe.db.count("DN Booking Item", {"resource": desk.name}), 0)
        self.assertEqual(self.place(self.owner, desk.name, spare.name)["status"], "Confirmed")

    def test_ACL_02_ACL_06_ACL_07_session_user_owns_booking_and_other_users_cannot_mutate(self):
        desk = make_resource(self.floor.name)
        viewer = self.user(operations=("View",))
        stranger = make_user("Booking User").name
        with self.assertRaises(frappe.PermissionError):
            self.place(viewer, desk.name)
        frappe.set_user(stranger)
        self.assertEqual(availability.get(self.floor.name, iso(self.start), iso(self.end))["resources"], [])
        result = self.place(self.owner, desk.name, organizer=self.other, actor=self.other, owner=self.other)
        name = result["bookings"][0]
        self.assertEqual(frappe.db.get_value("DN Booking", name, "organizer"), self.owner)
        self.assertEqual(self.position(result).beneficiary, self.owner)
        frappe.set_user(self.other)
        with self.assertRaises(frappe.PermissionError):
            bookings.cancel(name, self.key())
        with self.assertRaises(frappe.PermissionError):
            bookings.extend(name, iso(self.end + timedelta(minutes=30)), self.key())
        self.assertEqual(frappe.db.get_value("DN Booking", name, "status"), "Confirmed")

    def test_ACL_05_mixed_group_rejects_the_entire_command(self):
        coordinator = self.user("Booking Coordinator", operations=("View", "Book for Others"))
        no_scope = make_user("Booking User").name
        first = make_resource(self.floor.name)
        second = make_resource(self.floor.name, category=first.resource_type)
        body = request(first.name, items=[{"resource": first.name, "beneficiary": self.owner},
                                          {"resource": second.name, "beneficiary": no_scope}])
        frappe.set_user(coordinator)
        with self.assertRaises(frappe.PermissionError):
            bookings.create(body, self.key())
        self.assertFalse(frappe.db.exists("DN Booking Item", {"resource": first.name}))

    def test_TIME_08_opening_break_holiday_and_temporary_closure(self):
        desk = make_resource(self.floor.name)
        weekday = WEEKDAYS[self.start.weekday()]
        policy = insert("DN Booking Policy", display_name=code("Office hours"), opening_mode="Set", hours=[
            {"weekday": weekday, "opens_at": "08:00:00", "closes_at": "10:30:00"},
            {"weekday": weekday, "opens_at": "11:00:00", "closes_at": "17:00:00"},
        ])
        desk.policy = policy.name
        desk.save()
        self.expect_conflict("OPENING_HOURS", self.place, self.owner, desk.name)
        frappe.set_user("Administrator")
        self.holiday(self.start.date())
        self.expect_conflict("HOLIDAY", self.place, self.owner, desk.name)
        frappe.set_user("Administrator")
        self.floor.holiday_list = None
        self.floor.save()
        later = self.end + timedelta(hours=1)
        assignments.close_scope("Administrator", self.floor.name, desk.name, iso(self.end), iso(later), "Test")
        self.expect_conflict("CLOSED", self.place, self.owner, desk.name, start=self.end, end=later)

    def test_FLOW_01_confirmed_bundle_needs_no_native_workflow_task(self):
        desk = make_resource(self.floor.name)
        result = self.place(self.owner, desk.name)
        self.assertEqual(result["status"], "Confirmed")
        self.assertFalse(frappe.db.exists("DN Booking Review", {"request": result["request"]}))
        self.assertEqual(self.position(result).status, "Confirmed")

    def test_FLOW_03_no_eligible_approver_does_not_create_a_hold(self):
        desk = make_resource(self.floor.name, policy=self.approval_policy(self.other).name)
        self.expect_conflict("APPROVAL_UNAVAILABLE", self.place, self.owner, desk.name)
        self.assertFalse(frappe.db.exists("DN Booking Item", {"resource": desk.name}))

    def test_AT_08_FLOW_04_FLOW_06_reject_entire_bundle_and_exclude_organizer(self):
        approver = self.user("Booking Approver", operations=("View", "Approve"))
        grant(self.owner, self.floor.name, "Approve")
        frappe.get_doc("User", self.owner).add_roles("Booking Approver")
        first = make_resource(self.floor.name, policy=self.approval_policy(approver, self.owner).name)
        second = make_resource(self.floor.name)
        result = self.place(self.owner, first.name, second.name)
        self.assertIsNone(self.task(result, self.owner))
        task = self.task(result, approver)
        self.assertTrue(task)
        with self.assertRaises(frappe.PermissionError):
            workflow.vote(task, action="Approve", request_id=self.key())
        frappe.set_user(approver)
        workflow.vote(task, action="Reject", comment="Synthetic unavailability", request_id=self.key())
        statuses = frappe.get_all("DN Booking Item", {"request": result["request"]}, pluck="status")
        self.assertEqual(statuses, ["Cancelled", "Cancelled"])

    def test_FLOW_07_availability_ignores_expired_hold_without_scheduler(self):
        approver = self.user("Booking Approver", operations=("View", "Approve"))
        desk = make_resource(self.floor.name, policy=self.approval_policy(approver).name)
        result = self.place(self.owner, desk.name)
        item = self.position(result)
        frappe.set_user(self.other)
        slot = (self.floor.name, iso(self.start), iso(self.end))
        self.assertEqual(availability.get(*slot)["resources"][0]["state"], "held")
        after_deadline = item.hold_until + timedelta(seconds=1)
        with patch("dinext_booking.availability.now", return_value=after_deadline):
            self.assertEqual(availability.get(*slot)["resources"][0]["state"], "free")
        self.assertEqual(frappe.db.get_value("DN Booking Item", item.name, "status"), "Held")

    def test_FLOW_10_database_rollback_removes_all_rows_after_second_insert_fails(self):
        first, second = (make_resource(self.floor.name).name for _ in range(2))
        add = reservations.insert
        seen = []

        def fail_second(doctype, **values):
            if doctype == "DN Booking Item":
                seen.append(values["resource"])
                if len(seen) == 2:
                    raise RuntimeError("Injected storage failure on the second position")
            return add(doctype, **values)

        key = self.key()
        frappe.set_user(self.owner)
        frappe.db.savepoint("incomplete_bundle")
        with patch("dinext_booking.reservations.insert", side_effect=fail_second):
            try:
                with self.assertRaisesRegex(RuntimeError, "second position"):
                    bookings.create(request(first, second), key)
                self.assertTrue(frappe.db.exists("DN Booking Item", {"resource": first}))
            finally:
                frappe.db.rollback(save_point="incomplete_bundle")
        self.assertEqual(seen, [first, second])
        self.assertFalse(frappe.db.exists("DN Booking Item", {"resource": ("in", seen)}))
        self.assertFalse(frappe.db.exists("DN Booking Command", {"actor": self.owner, "request_id": key}))
        self.assertFalse(frappe.db.exists("DN Booking", {"organizer": self.owner}))
        self.assertEqual(bookings.create(request(first, second), key)["status"], "Confirmed")

    def test_SERIES_01_SERIES_02_SERIES_04_SERIES_06_ten_occurrences_holiday_and_single_edit(self):
        desk = make_resource(self.floor.name)
        data = request(desk.name)
        holiday = (self.start + timedelta(weeks=1)).date()
        self.holiday(holiday)
        rule = "FREQ=WEEKLY;COUNT=11"
        preview = recurrence.preview(self.owner, data, rule, skip_holidays=True)
        self.assertEqual(preview["skipped"], [holiday.isoformat()])
        self.assertEqual(len(preview["occurrences"]), 10)
        self.assertTrue(all(not item["conflict"] for item in preview["occurrences"]))
        self.assertEqual(recurrence.preview(self.owner, data, rule)["occurrences"][1]["conflict"]["code"], "HOLIDAY")
        frappe.set_user(self.owner)
        result = recurrence.create(self.owner, self.key(), data, rule, skip_holidays=True)
        expected = [self.start + timedelta(weeks=n) for n in range(11) if n != 1]
        self.assertEqual(len(result["bookings"]), 10)
        target = result["bookings"][3]
        expected[3] += timedelta(hours=1)
        recurrence.update(self.owner, self.key(), target, "one",
                          request(desk.name, start=expected[3], end=expected[3] + timedelta(hours=1)))
        self.assertEqual([bookings.get(name)["starts_at"] for name in result["bookings"]],
                         [iso(moment) for moment in expected])
        self.expect_conflict("SERIES_LIMIT", recurrence.preview, self.owner, data, "FREQ=DAILY;COUNT=53")
        beyond = recurrence.preview(self.owner, data, "FREQ=WEEKLY;COUNT=20", skip_holidays=True)
        self.assertEqual(beyond["occurrences"][-1]["conflict"]["code"], "HORIZON")

    def test_SERIES_07_SERIES_08_group_matches_seven_and_rejects_eight_or_duplicate(self):
        members = [self.owner, self.other, *(self.user() for _ in range(6))]
        owner = self.user("Booking Coordinator", operations=("View", "Book for Others"))
        desk = make_resource(self.floor.name)
        desks = [desk, *(make_resource(self.floor.name, category=desk.resource_type) for _ in range(6))]
        frappe.set_user(owner)
        args = (self.floor.name, iso(self.start), iso(self.end))
        self.assertEqual(availability.suggest_group(*args, members, desk.resource_type), [])
        with self.assertRaises(frappe.ValidationError):
            availability.suggest_group(*args, [members[0], members[0]], desk.resource_type)
        result = availability.suggest_group(*args, members[:7], desk.resource_type)
        self.assertEqual({row["resource"] for row in result}, {desk.name for desk in desks})
        self.assertEqual({row["beneficiary"] for row in result}, set(members[:7]))
        self.assertEqual(bookings.create(request(desk.name, items=result), self.key())["status"], "Confirmed")

    def test_VISIT_01_VISIT_02_check_in_boundary_includes_earliest_excludes_deadline(self):
        policy = make_policy(requires_check_in=True, early_minutes=10, late_minutes=15)
        desk = make_resource(self.floor.name, policy=policy.name)
        item = self.position(self.place(self.owner, desk.name))
        early = self.start - timedelta(minutes=10)
        with patch("dinext_booking.attendance.now", return_value=early - timedelta(seconds=1)):
            self.expect_conflict("CHECK_IN_EARLY", bookings.check_in, item.name, self.key())
        with patch("dinext_booking.attendance.now", return_value=self.start + timedelta(minutes=15)):
            self.expect_conflict("CHECK_IN_LATE", bookings.check_in, item.name, self.key())
        with patch("dinext_booking.attendance.now", return_value=early):
            arrival = bookings.check_in(item.name, self.key())
        self.assertEqual(arrival["checked_in_at"], iso(early))

    def test_VISIT_05_qr_lookup_is_read_only(self):
        policy = make_policy(requires_check_in=True, requires_qr=True)
        desk = make_resource(self.floor.name, policy=policy.name)
        item = self.position(self.place(self.owner, desk.name))
        with patch("dinext_booking.attendance.now", return_value=self.start):
            before = frappe.db.get_value("DN Booking Item", item.name, ["status", "modified", "checked_in_at"])
            self.assertEqual(bookings.get_qr(desk.qr_token)["items"][0]["id"], item.name)
            self.assertEqual(bookings.get_qr(desk.qr_token)["items"][0]["booking"], item.booking)
        self.assertEqual(frappe.db.get_value("DN Booking Item", item.name, ["status", "modified", "checked_in_at"]),
                         before)
        self.assertFalse(frappe.db.exists("DN Booking Log", {"booking": item.booking, "action": "Checked In"}))

    def test_VISIT_06_release_uses_original_buffer_then_allows_rebooking(self):
        desk = make_resource(self.floor.name, policy=make_policy(requires_check_in=True, buffer_after=15).name)
        item = self.position(self.place(self.owner, desk.name))
        released = self.start + timedelta(minutes=15)
        with patch("dinext_booking.attendance.now", return_value=self.start):
            bookings.check_in(item.name, self.key())
        with patch("dinext_booking.attendance.now", return_value=released):
            bookings.check_out(item.name, self.key())
        self.assertEqual(frappe.db.get_value("DN Booking Item", item.name, "busy_until"), released + timedelta(minutes=15))
        self.expect_conflict("BUSY", self.place, self.other, desk.name, start=released, end=self.end)
        self.assertEqual(self.place(self.other, desk.name, start=released + timedelta(minutes=15),
                                    end=self.end)["status"], "Confirmed")

    def test_VISIT_08_revoked_first_user_does_not_receive_offer(self):
        desk = make_resource(self.floor.name)
        slot = (self.floor.name, iso(self.start), iso(self.end), desk.name)
        first = waitlist.join(self.owner, *slot)["entry"]
        second = waitlist.join(self.other, *slot)["entry"]
        grant(self.owner, self.floor.name, "Book", deny=True)
        self.process_waitlist()
        self.assertEqual(frappe.db.get_value("DN Waitlist Entry", first, "status"), "Waiting")
        self.assertEqual(frappe.db.get_value("DN Waitlist Entry", second, "status"), "Offered")

    def test_VISIT_09_declined_and_expired_offers_both_release_capacity(self):
        desk = make_resource(self.floor.name)
        slot = (self.floor.name, iso(self.start), iso(self.end), desk.name)
        first = waitlist.join(self.owner, *slot)["entry"]
        second = waitlist.join(self.other, *slot)["entry"]
        self.process_waitlist()
        self.assertEqual(waitlist.respond(self.owner, first, False)["status"], "Declined")
        self.process_waitlist()
        expiry = frappe.db.get_value("DN Waitlist Entry", second, "offer_until")
        self.assertTrue(expiry)
        with patch("dinext_booking.waitlist.now", return_value=expiry):
            self.expect_conflict("OFFER_EXPIRED", waitlist.respond, self.other, second, True)
        self.process_waitlist(expiry)
        self.assertEqual(frappe.db.get_value("DN Waitlist Entry", second, "status"), "Expired")
        self.assertEqual(self.place(self.owner, desk.name)["status"], "Confirmed")

    def test_VISIT_10_no_show_for_desk_preserves_issued_equipment(self):
        desk = make_resource(self.floor.name, policy=make_policy(requires_check_in=True).name)
        camera = make_resource(self.floor.name, capabilities=("Handover",))
        result = self.place(self.owner, desk.name, camera.name)
        kit = self.position(result, camera.name)
        operator = self.user("Booking Operator", operations=("View", "Operate"))
        frappe.set_user(operator)
        with patch("dinext_booking.equipment.now", return_value=self.start):
            equipment.issue(kit.name, self.key())
        get_all = frappe.get_all

        def scoped(doctype, *args, **kwargs):
            if doctype == "DN Booking Item":
                kwargs["filters"] = {**kwargs.get("filters", {}), "booking_location": self.floor.name}
            return get_all(doctype, *args, **kwargs)

        with (patch("dinext_booking.jobs.now", return_value=self.start + timedelta(minutes=15)),
              patch.object(frappe, "get_all", side_effect=scoped)):
            jobs.reconcile_use()
        self.assertEqual(self.position(result, desk.name).status, "No Show")
        self.assertEqual(self.position(result, camera.name).status, "Issued")
        self.assertEqual(frappe.db.get_value("DN Resource", camera.name, "current_holder"), self.owner)

    def test_EQUIP_01_EQUIP_02_EQUIP_03_EQUIP_04_EQUIP_05_EQUIP_07_chain_of_custody(self):
        cart = make_resource(self.floor.name, capabilities=("Handover", "Relocation", "Transfer"))
        donor, destination = (make_resource(self.floor.name) for _ in range(2))
        operator = self.user("Booking Operator", operations=("View", "Operate"))
        grant(self.owner, self.floor.name, "Operate")
        item = self.position(self.place(self.owner, cart.name))
        with patch("dinext_booking.equipment.now", return_value=self.start):
            with self.assertRaises(frappe.PermissionError):
                equipment.issue(item.name, self.key(), place=donor.name)
            frappe.set_user(operator)
            issued = equipment.issue(item.name, self.key(), place=donor.name)
            self.assertEqual((issued["status"], issued["custodian"]), ("Issued", self.owner))
            self.expect_conflict("ISSUE_STATE", equipment.issue, item.name, self.key())
            equipment.transfer(item.name, self.key(), place=destination.name)
            denied = self.user(operations=("View",))
            with self.assertRaises(frappe.PermissionError):
                equipment.transfer(item.name, self.key(), beneficiary=denied)
            equipment.transfer(item.name, self.key(), beneficiary=self.other, place=destination.name)
            self.assertEqual(frappe.db.get_value("DN Resource", cart.name, "current_holder"), self.other)
            key = self.key()
            returned = equipment.return_items([item.name], key)
            self.assertEqual(equipment.return_items([item.name], key), returned)
            self.assertEqual(equipment.return_items([item.name], self.key())[0]["status"], "Returned")
        history = frappe.get_all("DN Equipment Handover", {"item": item.name},
                                 ["action", "operator", "at_resource", "beneficiary"])
        self.assertCountEqual([row.action for row in history], ["Issue", "Move", "Transfer", "Return"])
        entries = {row.action: row for row in history}
        self.assertEqual((entries["Issue"].operator, entries["Issue"].at_resource, entries["Issue"].beneficiary),
                         (operator, donor.name, self.owner))
        self.assertEqual(entries["Move"].at_resource, destination.name)
        self.assertEqual(entries["Transfer"].beneficiary, self.other)

    def test_EQUIP_08_damage_marks_resource_unavailable(self):
        kit = make_resource(self.floor.name, capabilities=("Handover",))
        operator = self.user("Booking Operator", operations=("View", "Operate"))
        item = self.position(self.place(self.owner, kit.name))
        frappe.set_user(operator)
        with patch("dinext_booking.equipment.now", return_value=self.start):
            equipment.issue(item.name, self.key())
            equipment.return_items([item.name], self.key(), condition="Damage", note="Synthetic damage")
        self.assertEqual(frappe.db.get_value("DN Resource", kit.name, "operational_status"), "Maintenance")
        self.assertTrue(frappe.db.exists("DN Equipment Handover", {"item": item.name, "action": "Damage"}))
        with self.assertRaises(Conflict):
            self.place(self.other, kit.name, start=self.end, end=self.end + timedelta(hours=1))

    def test_CFG_07_CFG_08_company_defaults_and_resource_override(self):
        template = frappe.get_doc("Company", self.floor.company)
        other = frappe.get_doc({"doctype": "Company", "company_name": code("Company"),
                                "abbr": frappe.generate_hash(length=5).upper(), "is_group": 1,
                                "country": template.country, "default_currency": template.default_currency})
        other.insert(ignore_permissions=True)
        another = make_location(company=other.name)
        desk = make_resource(self.floor.name)
        equivalent = make_resource(another.name, category=desk.resource_type)
        for profile, minutes in ((self.floor, 30), (another, 45)):
            policy = make_policy(min_minutes=minutes)
            insert("DN Policy Binding", company=profile.company, resource_type=desk.resource_type,
                   policy=policy.name, enabled=1)
        self.assertEqual(effective(desk)["min_minutes"], 30)
        self.assertEqual(effective(equivalent)["min_minutes"], 45)
        quarter = self.start + timedelta(minutes=30)
        self.assertEqual(self.place("Administrator", desk.name, start=self.start, end=quarter)["status"], "Confirmed")
        self.expect_conflict("DURATION", self.place, "Administrator", equivalent.name, start=self.start, end=quarter)
        override = make_policy(min_minutes=15)
        equivalent.policy = override.name
        equivalent.save(ignore_permissions=True)
        self.assertEqual(effective(equivalent, include_sources=True)["sources"]["min_minutes"], override.name)
        self.assertEqual(self.place("Administrator", equivalent.name, start=self.start, end=quarter)["status"], "Confirmed")

    def test_CFG_10_client_role_uses_configured_operations_and_scoped_grant(self):
        role = frappe.get_doc({"doctype": "Role", "role_name": code("Custom portal role"),
                               "desk_access": 0}).insert().name
        self.addCleanup(frappe.clear_document_cache, "DN Booking Settings", "DN Booking Settings")
        configuration = frappe.get_doc("DN Booking Settings")
        for operation in ("View", "Book"):
            configuration.append("role_actions", {"role": role, "operation": operation})
            insert("DN Booking Grant", subject_type="Role", subject=role, booking_location=self.floor.name,
                   operation=operation, effect="Allow", enabled=1)
        configuration.save()
        desk = make_resource(self.floor.name)
        person = make_user(role).name
        self.assertEqual(frappe.db.get_value("User", person, "user_type"), "Website User")
        self.assertEqual(self.place(person, desk.name)["status"], "Confirmed")
        self.assertFalse(Access(person).can("Operate", self.floor.name, desk))

    def test_CFG_11_original_policy_accounting_survives_policy_edit(self):
        policy = make_policy(buffer_after=15, requires_check_in=True)
        desk = make_resource(self.floor.name, policy=policy.name)
        item = self.position(self.place(self.owner, desk.name))
        frappe.set_user("Administrator")
        for rule in policy.rules:
            rule.value = "0"
        policy.save()
        self.assertEqual(effective(desk)["buffer_after"], 0)
        self.assertTrue(json_value(item.reload().policy_snapshot)["requires_check_in"])
        self.assertEqual(item.busy_until - item.ends_at, timedelta(minutes=15))

    def test_VIEW_08_VIEW_09_utilization_counts_cancelled_no_shows_and_zero_capacity(self):
        policy = insert("DN Booking Policy", display_name=code("Report capacity"), opening_mode="Set", hours=[
            {"weekday": WEEKDAYS[self.start.weekday()], "opens_at": "10:00:00", "closes_at": "14:00:00"},
        ])
        main = make_resource(self.floor.name, policy=policy.name)
        zero = make_resource(self.floor.name, policy=policy.name, category=main.resource_type)
        no_show = self.position(self.place(self.owner, main.name))
        change("DN Booking Item", no_show.name, status="No Show", completed_at=self.start + timedelta(minutes=15))
        cancelled = self.place(self.other, main.name, start=self.end, end=self.end + timedelta(hours=1))
        bookings.cancel(cancelled["bookings"][0], self.key())
        noon = self.end + timedelta(hours=1)
        assignments.close_scope("Administrator", self.floor.name, main.name, iso(noon), iso(noon + timedelta(hours=1)),
                                "Synthetic partial closure")
        assignments.close_scope("Administrator", self.floor.name, zero.name,
                                iso(self.start), iso(self.start + timedelta(hours=4)), "Synthetic full closure")
        result = reporting.utilization(Access("Administrator"), self.floor.name, self.start.date(), self.start.date())
        by_resource = {row["resource"]: row for row in result}
        stats = by_resource[main.name]
        self.assertEqual((stats["capacity"], stats["planned"], stats["recorded"], stats["no_shows"]), (180, 60, 0, 1))
        self.assertEqual(by_resource[zero.name]["capacity"], 0)
        self.assertIsNone(by_resource[zero.name]["planned_percent"])
        self.assertIsNone(by_resource[zero.name]["recorded_percent"])
