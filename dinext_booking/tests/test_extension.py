from datetime import timedelta
from unittest.mock import patch

import frappe
from dinext_common.workflow_approval import api as workflow
from frappe.tests.utils import FrappeTestCase

from dinext_booking import jobs, reservations
from dinext_booking.api.v1 import availability, bookings, equipment
from dinext_booking.core import Conflict, insert, iso
from dinext_booking.tests.factories import (
    code, grant, make_calendar_slot, make_location, make_policy, make_resource, make_user, request,
)


class TestBookingExtension(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.addCleanup(frappe.set_user, "Administrator")
        self.enterContext(patch("frappe.enqueue"))
        self.floor = make_location()
        self.owner = make_user("Booking User").name
        grant(self.owner, self.floor.name, "View", "Book")
        self.start, self.end = make_calendar_slot()

    def reserve(self, resource):
        frappe.set_user(self.owner)
        result = bookings.create(request(resource), frappe.generate_hash(length=22))
        return bookings.get(result["bookings"][0])

    def check_in(self, booking):
        with patch("dinext_booking.attendance.now", return_value=self.start):
            return bookings.check_in(booking["items"][0]["id"], frappe.generate_hash(length=22))

    def review_policy(self, resource):
        frappe.set_user("Administrator")
        approver = make_user("Booking Approver").name
        grant(approver, self.floor.name, "View", "Approve")
        group = frappe.get_doc({"doctype": "User Group", "name": code("Extension reviewers"),
                                "user_group_members": [{"user": approver}]}).insert()
        policy = insert("DN Booking Policy", display_name=code("Extension policy"),
                        approval_groups_mode="Set", approval_groups=[{"user_group": group.name}],
                        rules=[{"setting": "approval_required", "mode": "Set", "value": "true"}])
        resource.policy = policy.name
        resource.save()
        frappe.set_user(self.owner)
        return approver

    def test_VISIT_07_extend_a_checked_in_reservation_and_replay(self):
        resource = make_resource(self.floor.name, policy=make_policy(requires_check_in=True).name)
        original = self.reserve(resource.name)
        position = original["items"][0]["id"]
        arrival = self.check_in(original)
        self.assertEqual(arrival["status"], "Checked In")
        self.assertTrue(bookings.get(original["booking"])["can_extend"])

        new_end = iso(self.end + timedelta(minutes=30))
        key = frappe.generate_hash(length=22)
        first = bookings.extend(original["booking"], new_end, key)
        self.assertEqual(bookings.extend(original["booking"], new_end, key), first)
        updated = bookings.get(original["booking"])
        self.assertEqual(updated["ends_at"], new_end)
        self.assertEqual(updated["items"][0]["id"], position)
        self.assertEqual(updated["items"][0]["status"], "Checked In")
        self.assertEqual(bookings.check_in(position, frappe.generate_hash(length=22)), arrival)

    def test_VISIT_07_final_buffer_conflict_keeps_all_original_positions(self):
        desk = make_resource(self.floor.name, policy=make_policy(requires_check_in=True).name)
        auxiliary = make_resource(self.floor.name, policy=make_policy(buffer_after=15).name)
        other = make_user("Booking User").name
        grant(other, self.floor.name, "View", "Book")
        frappe.set_user(self.owner)
        booking = bookings.create(request(desk.name, auxiliary.name), frappe.generate_hash(length=22))["bookings"][0]
        original = bookings.get(booking)
        desk_pos = next(row["id"] for row in original["items"] if row["resource"] == desk.name)
        with patch("dinext_booking.attendance.now", return_value=self.start):
            bookings.check_in(desk_pos, frappe.generate_hash(length=22))
        frappe.set_user(other)
        following = self.end + timedelta(minutes=30)
        bookings.create(request(auxiliary.name, start=following, end=following + timedelta(hours=1)),
                        frappe.generate_hash(length=22))
        frappe.set_user(self.owner)
        with patch("dinext_booking.extensions.now", return_value=self.start + timedelta(minutes=5)):
            with self.assertRaises(Conflict) as err:
                bookings.extend(booking, iso(following), frappe.generate_hash(length=22))
        self.assertEqual(err.exception.code, "BUSY")
        actual = bookings.get(booking)
        self.assertEqual(actual["ends_at"], original["ends_at"])
        self.assertFalse(actual["has_move"])
        self.assertEqual({i["id"]: i["ends_at"] for i in actual["items"]},
                         {i["id"]: i["ends_at"] for i in original["items"]})

    def test_VISIT_07_extending_issued_equipment_preserves_return_identity(self):
        item = make_resource(self.floor.name, capabilities=("Handover",))
        original = self.reserve(item.name)
        position_id = original["items"][0]["id"]
        operator = make_user("Booking Operator").name
        grant(operator, self.floor.name, "View", "Operate")
        frappe.set_user(operator)
        with patch("dinext_booking.equipment.now", return_value=self.start):
            equipment.issue(position_id, frappe.generate_hash(length=22))
        new_end = self.end + timedelta(minutes=30)
        frappe.set_user(self.owner)
        with patch("dinext_booking.extensions.now", return_value=self.start + timedelta(minutes=5)):
            bookings.extend(original["booking"], iso(new_end), frappe.generate_hash(length=22))
        with patch("dinext_booking.jobs.now", return_value=self.end + timedelta(minutes=1)):
            jobs.reconcile_use()
        self.assertEqual(equipment.list_my()[0]["item"], position_id)
        self.assertEqual(equipment.list_my()[0]["return_by"], iso(new_end))
        frappe.set_user(operator)
        with patch("dinext_booking.equipment.now", return_value=self.end + timedelta(minutes=10)):
            returned = equipment.return_items([position_id], frappe.generate_hash(length=22))
        self.assertEqual(returned[0]["status"], "Returned")

    def test_VISIT_07_approval_activates_only_the_new_end(self):
        resource = make_resource(self.floor.name, policy=make_policy(requires_check_in=True).name)
        original = self.reserve(resource.name)
        self.check_in(original)
        approver = self.review_policy(resource)
        new_end = iso(self.end + timedelta(minutes=30))
        with patch("dinext_booking.extensions.now", return_value=self.start + timedelta(minutes=5)):
            result = bookings.extend(original["booking"], new_end, frappe.generate_hash(length=22))
        self.assertEqual(result["status"], "Pending Approval")
        self.assertEqual(result["hold_until"], iso(self.end))
        pending = bookings.get(original["booking"])
        self.assertEqual(pending["ends_at"], original["ends_at"])
        self.assertTrue(pending["pending_extension"])
        visible = availability.get(self.floor.name, original["ends_at"], new_end)
        self.assertEqual(visible["resources"][0]["state"], "held")

        frappe.set_user(approver)
        review = frappe.db.get_value("DN Booking Review", {"request": result["request"]}, "name")
        task = frappe.db.get_value("Workflow Task", {"reference_doctype": "DN Booking Review",
                                                   "reference_name": review, "approver": approver}, "name")
        with patch("dinext_booking.extensions.now", return_value=self.start + timedelta(minutes=6)):
            workflow.vote(task, action="Approve", request_id=frappe.generate_hash(length=22))
        frappe.set_user(self.owner)
        effective = bookings.get(original["booking"])
        self.assertEqual(effective["ends_at"], new_end)
        self.assertFalse(effective["has_move"])
        self.assertEqual(effective["items"][0]["id"], original["items"][0]["id"])
        self.assertEqual(effective["items"][0]["status"], "Checked In")

    def test_VISIT_07_check_out_releases_pending_additional_time(self):
        resource = make_resource(self.floor.name, policy=make_policy(requires_check_in=True).name)
        original = self.reserve(resource.name)
        arrival = self.check_in(original)
        self.review_policy(resource)
        new_end = iso(self.end + timedelta(minutes=30))
        with patch("dinext_booking.extensions.now", return_value=self.start + timedelta(minutes=5)):
            result = bookings.extend(original["booking"], new_end, frappe.generate_hash(length=22))
        self.assertEqual(result["status"], "Pending Approval")
        with patch("dinext_booking.attendance.now", return_value=self.start + timedelta(minutes=15)):
            self.assertEqual(bookings.check_out(arrival["item"], frappe.generate_hash(length=22))["status"], "Released")
        released = bookings.get(original["booking"])
        self.assertFalse(released["has_move"])
        self.assertEqual(released["ends_at"], original["ends_at"])
        result = availability.get(self.floor.name, original["ends_at"], new_end)
        self.assertEqual(result["resources"][0]["state"], "free")

    def test_VISIT_07_expiry_releases_only_additional_time_and_keeps_original_identity(self):
        resource = make_resource(self.floor.name, policy=make_policy(requires_check_in=True).name)
        original = self.reserve(resource.name)
        self.check_in(original)
        active_items = bookings.get(original["booking"])["items"]
        self.assertTrue(active_items[0]["can_check_out"])
        self.review_policy(resource)
        extra = iso(self.end + timedelta(minutes=30))
        with patch("dinext_booking.extensions.now", return_value=self.start + timedelta(minutes=5)):
            request = bookings.extend(original["booking"], extra, frappe.generate_hash(length=22))
        booking_request = request["request"]
        with patch("dinext_booking.reservations.now", return_value=self.end):
            reservations.finish_request(booking_request, "Expired")
        outcome = bookings.get(original["booking"])
        self.assertEqual(outcome["ends_at"], original["ends_at"])
        self.assertEqual(outcome["items"], active_items)
        self.assertFalse(outcome["has_move"])
        self.assertEqual(frappe.db.get_value("DN Booking Request", booking_request, "status"), "Expired")

    def test_VISIT_07_pending_tail_does_not_consume_a_second_active_position(self):
        resource = make_resource(self.floor.name, policy=make_policy(requires_check_in=True).name)
        second = make_resource(self.floor.name, policy=make_policy(max_active=2).name)
        original = self.reserve(resource.name)
        self.check_in(original)
        self.review_policy(resource)
        with patch("dinext_booking.extensions.now", return_value=self.start + timedelta(minutes=5)):
            result = bookings.extend(original["booking"], iso(self.end + timedelta(minutes=30)),
                                     frappe.generate_hash(length=22))
        self.assertEqual(result["status"], "Pending Approval")
        self.assertEqual(self.reserve(second.name)["status"], "Confirmed")
