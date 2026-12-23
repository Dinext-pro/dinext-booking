"""Simultaneous booking commands through independent MariaDB connections."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

import frappe
from dinext_common.workflow_approval import api as workflow
from dinext_common.workflow_approval.engine import WorkflowApprovalConflictError
from frappe.tests.utils import FrappeTestCase

from dinext_booking import assignments, reservations, waitlist
from dinext_booking.api.v1 import bookings
from dinext_booking.core import Conflict, change, insert, iso, now, writing
from dinext_booking.tests.factories import code, grant, make_location, make_policy, make_resource, make_user, request
from dinext_booking.tests.workflow_fixtures import remove_review_records


class TestConcurrentBooking(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.enterContext(patch("frappe.enqueue"))
        self.floor = make_location().name
        self.users = []
        self.resources = []
        self.policies = []
        self.groups = []
        self.addCleanup(self.clean_fixture)

    def user(self, *roles, operations=("View", "Book")):
        name = make_user(*(roles or ("Booking User",))).name
        self.users.append(name)
        grant(name, self.floor, *operations)
        return name

    def resource(self, *, policy=None, capabilities=("Map", "Waitlist")):
        doc = make_resource(self.floor, policy=policy, capabilities=capabilities)
        self.resources.append(doc)
        return doc.name

    def create(self, *resources):
        return reservations.create(request(*resources), frappe.generate_hash(length=22))

    def race(self, *calls):
        frappe.db.commit()
        site, sites_path = frappe.local.site, frappe.local.sites_path
        barrier = Barrier(len(calls))

        def run(person, execute):
            frappe.init(site=site, sites_path=sites_path, force=True)
            frappe.connect()
            frappe.flags.in_test = True
            try:
                frappe.set_user(person)
                barrier.wait(timeout=60)
                result = execute()
                frappe.db.commit()
                return "ok", result
            except Conflict as exc:
                frappe.db.rollback()
                return "conflict", exc.code
            except Exception:
                frappe.db.rollback()
                raise
            finally:
                frappe.destroy()

        with ThreadPoolExecutor(max_workers=len(calls)) as pool:
            futures = [pool.submit(run, user, execute) for user, execute in calls]
            try:
                return [future.result(timeout=150) for future in futures]
            finally:
                frappe.db.rollback()

    def clean_fixture(self):
        frappe.db.rollback()
        frappe.set_user("Administrator")
        users = self.users
        resources = [r.name for r in self.resources]
        bookings = frappe.get_all("DN Booking", filters={"organizer": ("in", users)}, pluck="name")
        requests = frappe.get_all("DN Booking Request", filters={"organizer": ("in", users)}, pluck="name")
        with writing():
            remove_review_records(requests)
            for doctype, filters in (
                ("DN Booking Outbox", {"recipient": ("in", users)}),
                ("DN Booking Log", {"booking": ("in", bookings)}),
                ("DN Booking Command", {"actor": ("in", users)}),
                ("DN Booking Item", {"resource": ("in", resources)}),
                ("DN Booking Version", {"booking": ("in", bookings)}),
                ("DN Booking Request", {"name": ("in", requests)}),
                ("DN Booking", {"name": ("in", bookings)}),
                ("DN Waitlist Entry", {"booking_location": self.floor}),
                ("DN Closure", {"booking_location": self.floor}),
                ("DN Booking Grant", {"booking_location": self.floor}),
            ):
                frappe.db.delete(doctype, filters)
            for doctype, names in (
                ("DN Resource", resources),
                ("DN Resource Type", {r.resource_type for r in self.resources}),
                ("DN Booking Policy", self.policies),
                ("User Group", self.groups),
                ("DN Booking Location", [self.floor]),
                ("Location", [self.floor]),
                ("User", users),
            ):
                for name in names:
                    if frappe.db.exists(doctype, name):
                        frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
        frappe.db.commit()

    def test_AT_03_RACE_01_one_winner_with_two_ten_and_fifty_distinct_users(self):
        users = [self.user() for _ in range(50)]
        for count in (2, 10, 50):
            with self.subTest(concurrent_users=count):
                resource = self.resource()
                results = self.race(*[(person, lambda: self.create(resource)) for person in users[:count]])
                self.assertCountEqual([state for state, _ in results], ["ok"] + ["conflict"] * (count - 1))
                self.assertEqual({detail for state, detail in results if state == "conflict"}, {"BUSY"})
                self.assertEqual(frappe.db.count("DN Booking Item", {"resource": resource}), 1)

    def test_RACE_02_independent_resources_both_confirm(self):
        one, two = self.user(), self.user()
        a, b = self.resource(), self.resource()
        outcomes = self.race((one, lambda: self.create(a)), (two, lambda: self.create(b)))
        self.assertEqual([detail["status"] for _, detail in outcomes], ["Confirmed", "Confirmed"])

    def test_RACE_03_shared_equipment_leaves_one_complete_bundle(self):
        one, two = self.user(), self.user()
        a, b, kit = self.resource(), self.resource(), self.resource(capabilities=("Handover",))
        outcomes = self.race((one, lambda: self.create(a, kit)), (two, lambda: self.create(b, kit)))
        self.assertCountEqual([state for state, _ in outcomes], ["ok", "conflict"])
        self.assertIn(("conflict", "BUSY"), outcomes)
        self.assertEqual(frappe.db.count("DN Booking Item", {"booking_location": self.floor}), 2)
        self.assertEqual(frappe.db.count("DN Booking Item", {"resource": kit}), 1)

    def test_RACE_04_opposite_orders_leave_one_complete_bundle(self):
        one, two = self.user(), self.user()
        a, b = self.resource(), self.resource()
        outcomes = self.race((one, lambda: self.create(a, b)), (two, lambda: self.create(b, a)))
        self.assertCountEqual([state for state, _ in outcomes], ["ok", "conflict"])
        self.assertIn(("conflict", "BUSY"), outcomes)
        self.assertEqual(frappe.db.count("DN Booking Item", {"booking_location": self.floor}), 2)

    def test_RACE_05_closure_and_booking_are_mutually_exclusive(self):
        person = self.user()
        resource = self.resource()
        slot = request(resource)
        results = self.race(
            (person, lambda: self.create(resource)),
            ("Administrator", lambda: assignments.close_scope(
                "Administrator", self.floor, resource, slot["starts_at"], slot["ends_at"], "Synthetic closure")),
        )
        self.assertCountEqual([state for state, _ in results], ["ok", "conflict"])
        self.assertIn(next(value for state, value in results if state == "conflict"), {"CLOSED", "BOOKING_CONFLICT"})
        self.assertEqual(frappe.db.count("DN Booking Item", {"resource": resource}) +
                         frappe.db.count("DN Closure", {"resource": resource}), 1)

    def test_RACE_06_cancel_and_rebook_never_double_book(self):
        one, two = self.user(), self.user()
        resource = self.resource()
        frappe.set_user(one)
        original = self.create(resource)["bookings"][0]
        outcomes = self.race(
            (one, lambda: reservations.cancel_booking(one, original)),
            (two, lambda: self.create(resource)),
        )
        self.assertEqual(outcomes[0][0], "ok")
        self.assertEqual(frappe.db.get_value("DN Booking", original, "status"), "Cancelled")
        if outcomes[1][0] == "conflict":
            self.assertEqual(outcomes[1][1], "BUSY")
            frappe.set_user(two)
            self.create(resource)
            frappe.db.commit()
        self.assertEqual(frappe.db.count("DN Booking Item", {"resource": resource, "status": "Confirmed"}), 1)

    def review_policy(self, approver, *, requires_check_in=False):
        group = frappe.get_doc({"doctype": "User Group", "name": code("Race approvers"),
                                "user_group_members": [{"user": approver}]}).insert().name
        self.groups.append(group)
        policy = insert("DN Booking Policy", display_name=code("Race approval"),
                        approval_groups_mode="Set", approval_groups=[{"user_group": group}],
                        rules=[{"setting": "approval_required", "mode": "Set", "value": "true"},
                               {"setting": "requires_check_in", "mode": "Set",
                                "value": str(requires_check_in).lower()},
                               {"setting": "allow_cross_day", "mode": "Set", "value": "true"}]).name
        self.policies.append(policy)
        return policy

    def test_RACE_07_concurrent_vote_cannot_confirm_expiring_hold(self):
        user = self.user()
        approver = self.user("Booking Approver", operations=("View", "Approve"))
        resource = self.resource(policy=self.review_policy(approver))
        frappe.set_user(user)
        result = self.create(resource)
        review = frappe.db.get_value("DN Booking Review", {"request": result["request"]}, "name")
        task = frappe.db.get_value("Workflow Task", {"reference_doctype": "DN Booking Review",
                                                   "reference_name": review, "approver": approver}, "name")
        deadline = now() - timedelta(seconds=1)
        change("DN Booking Request", result["request"], hold_until=deadline)
        position = frappe.db.get_value("DN Booking Item", {"request": result["request"]}, "name")
        change("DN Booking Item", position, hold_until=deadline)

        def vote():
            try:
                return workflow.vote(task, action="Approve", request_id=frappe.generate_hash(length=22))
            except WorkflowApprovalConflictError:
                frappe.db.rollback()
                return "closed"

        outcomes = self.race(("Administrator", lambda: reservations.finish_request(result["request"], "Expired")),
                             (approver, vote))
        self.assertEqual(outcomes[0][0], "ok")
        self.assertIn(outcomes[1], (("conflict", "HOLD_EXPIRED"), ("ok", "closed")))
        self.assertEqual(frappe.db.get_value("DN Booking Request", result["request"], "status"), "Expired")
        self.assertEqual(frappe.db.get_value("DN Booking Item", position, "status"), "Cancelled")

    def test_RACE_08_two_waitlist_workers_make_one_offer(self):
        one, two = self.user(), self.user()
        resource = self.resource()
        payload = request(resource)
        for person in (one, two):
            waitlist.join(person, self.floor, payload["starts_at"], payload["ends_at"], resource)
        get_all = frappe.get_all

        def only_fixture(doctype, *args, **kwargs):
            if doctype == "DN Waitlist Entry":
                kwargs["filters"] = {**kwargs.get("filters", {}), "booking_location": self.floor}
            return get_all(doctype, *args, **kwargs)

        with patch.object(frappe, "get_all", side_effect=only_fixture):
            outcomes = self.race(("Administrator", waitlist.process), ("Administrator", waitlist.process))
        self.assertEqual([state for state, _ in outcomes], ["ok", "ok"])
        self.assertCountEqual(frappe.get_all("DN Waitlist Entry", filters={"booking_location": self.floor},
                                            pluck="status"), ["Offered", "Waiting"])

    def test_RACE_09_quota_applies_across_resources(self):
        person = self.user()
        policy = make_policy(max_active=1).name
        self.policies.append(policy)
        a, b = self.resource(policy=policy), self.resource(policy=policy)
        outcomes = self.race((person, lambda: self.create(a)), (person, lambda: self.create(b)))
        self.assertCountEqual([state for state, _ in outcomes], ["ok", "conflict"])
        self.assertIn(("conflict", "ACTIVE_LIMIT"), outcomes)
        self.assertEqual(frappe.db.count("DN Booking Item", {"beneficiary": person}), 1)

    def test_RACE_10_simultaneous_replay_creates_one_receipt_and_item(self):
        user = self.user()
        resource = self.resource()
        key = frappe.generate_hash(length=22)

        def issue():
            return reservations.create(request(resource), key)

        outcomes = self.race((user, issue), (user, issue))
        self.assertEqual(outcomes[0][0], "ok")
        self.assertEqual(outcomes[0], outcomes[1])
        self.assertEqual(frappe.db.count("DN Booking Item", {"resource": resource}), 1)
        self.assertEqual(frappe.db.count("DN Booking Command", {"actor": user, "request_id": key}), 1)

    def test_VISIT_07_check_out_races_native_extension_approval(self):
        user = self.user()
        approver = self.user("Booking Approver", operations=("View", "Approve"))
        check_in = make_policy(requires_check_in=True, allow_cross_day=True).name
        self.policies.append(check_in)
        resource = self.resource(policy=check_in, capabilities=("Map", "Check In"))
        review_policy = self.review_policy(approver, requires_check_in=True)
        clock = now()
        start = clock.replace(minute=clock.minute // 15 * 15, second=0, microsecond=0)
        end = start + timedelta(minutes=90)
        extension = end + timedelta(minutes=30)
        frappe.set_user(user)
        with patch("dinext_booking.reservations.now", return_value=start - timedelta(minutes=15)):
            created = bookings.create(request(resource, start=start, end=end), frappe.generate_hash(length=22))
        booking = created["bookings"][0]
        position = bookings.get(booking)["items"][0]["id"]
        with patch("dinext_booking.attendance.now", return_value=start):
            bookings.check_in(position, frappe.generate_hash(length=22))
        frappe.set_user("Administrator")
        doc = frappe.get_doc("DN Resource", resource)
        doc.policy = review_policy
        doc.save(ignore_permissions=True)
        frappe.set_user(user)
        result = bookings.extend(booking, iso(extension), frappe.generate_hash(length=22))
        review = frappe.db.get_value("DN Booking Review", {"request": result["request"]}, "name")
        task = frappe.db.get_value("Workflow Task", {"reference_doctype": "DN Booking Review",
                                                   "reference_name": review, "approver": approver}, "name")

        def vote():
            try:
                return workflow.vote(task, action="Approve", request_id=frappe.generate_hash(length=22))
            except WorkflowApprovalConflictError:
                frappe.db.rollback()
                return "closed"

        outcomes = self.race((user, lambda: bookings.check_out(position, frappe.generate_hash(length=22))),
                             (approver, vote))
        self.assertEqual(outcomes[0], ("ok", {"item": position, "status": "Released"}))
        decision = frappe.db.get_value("DN Booking Request", result["request"], "status")
        self.assertIn(decision, ("Approved", "Cancelled"))
        self.assertEqual(frappe.db.get_value("DN Booking", booking, "proposed_version"), None)
        self.assertEqual(frappe.db.get_value("DN Booking Item", position, "status"), "Released")
        self.assertEqual(frappe.db.get_value("DN Booking Item", position, "ends_at"),
                         extension if decision == "Approved" else end)
        self.assertEqual(frappe.db.count("DN Booking Item", {"request": result["request"], "status": "Cancelled"}), 1)
