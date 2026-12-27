from datetime import timedelta
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from dinext_common.workflow_approval import api

from dinext_booking import approvals, reservations
from dinext_booking.api.v1.bookings import withdraw_move
from dinext_booking.core import Conflict, insert, iso
from dinext_booking.tests.factories import code, grant, make_calendar_slot, make_location, make_resource, make_user, request


class TestBookingWorkflow(FrappeTestCase):
    def test_FLOW_02_FLOW_05_FLOW_06_native_approval(self):
        frappe.set_user("Administrator")
        self.addCleanup(frappe.set_user, "Administrator")
        with patch("dinext_booking.notifications.frappe.enqueue"):
            loc = make_location()
            owner = make_user("Booking User")
            grant(owner.name, loc.name, "View", "Book")
            staff = []
            for _ in range(2):
                approver = make_user("Booking Approver")
                grant(approver.name, loc.name, "Approve", "View")
                group = frappe.get_doc({"doctype": "User Group", "name": code("Approvers"),
                                       "user_group_members": [{"user": approver.name}]}).insert(ignore_permissions=True)
                staff.append((approver.name, group.name))
            policy = insert("DN Booking Policy", display_name=code("Approval policy"),
                            approval_groups_mode="Set", approval_groups=[{"user_group": group} for _,group in staff],
                            rules=[{"setting": "approval_required", "mode": "Set", "value": "true"}])
            desk = make_resource(loc.name, policy=policy.name)
            frappe.set_user(owner.name)
            result = reservations.create(request(desk.name), frappe.generate_hash(length=20))
            self.assertEqual(result["status"], "Pending Approval")
            review_by_group = {r.approver_group:r.name for r in frappe.get_all(approvals.DOCTYPE, filters={
                "request": result["request"],
            }, fields=["name","approver_group"])}
            for i,(user,group) in enumerate(staff):
                frappe.set_user(user)
                name = review_by_group[group]
                task = frappe.db.get_value("Workflow Task", {"reference_doctype": approvals.DOCTYPE,
                                          "reference_name": name,"approver":user}, "name")
                self.assertTrue(task, "Dinext Common did not assign the expected review")
                api.vote(task, action="Approve" if i==0 else "Reject", comment="Occupied",
                         request_id=frappe.generate_hash(length=22))
                self.assertEqual(frappe.db.get_value("DN Booking Request", result["request"], "status"),
                                 "Pending Approval" if i==0 else "Rejected")
            self.assertEqual(frappe.db.get_value("DN Booking Item", {"resource":desk.name}, "status"), "Cancelled")

    def test_AT_07_FLOW_08_withdrawal_and_rejection_preserve_previous_version(self):
        frappe.set_user("Administrator")
        self.addCleanup(frappe.set_user, "Administrator")
        with patch("dinext_booking.notifications.frappe.enqueue"):
            floor = make_location()
            owner = make_user("Booking User")
            approver = make_user("Booking Approver")
            grant(owner.name, floor.name, "View", "Book")
            grant(approver.name, floor.name, "View", "Approve")
            group = frappe.get_doc({"doctype": "User Group", "name": code("Approvers"),
                                    "user_group_members": [{"user": approver.name}]}).insert(ignore_permissions=True)
            policy = insert("DN Booking Policy", display_name=code("Approval policy"), approval_groups_mode="Set",
                            approval_groups=[{"user_group": group.name}],
                            rules=[{"setting": "approval_required", "mode": "Set", "value": "true"}])
            initial = make_resource(floor.name)
            target = make_resource(floor.name, policy=policy.name)
            frappe.set_user(owner.name)
            booking = reservations.create(request(initial.name), frappe.generate_hash(length=22))["bookings"][0]
            previous = frappe.get_doc("DN Booking", booking).active_version

            for withdraw in (True, False):
                frappe.set_user(owner.name)
                proposal = reservations.move(booking, request(target.name), frappe.generate_hash(length=22))
                doc = frappe.get_doc("DN Booking", booking)
                self.assertEqual(proposal["status"], "Pending Approval")
                self.assertEqual(doc.active_version, previous)
                self.assertEqual(reservations.version_items(previous)[0].status, "Confirmed")
                self.assertEqual(reservations.version_items(doc.proposed_version)[0].status, "Held")
                if withdraw:
                    request_id = frappe.generate_hash(length=22)
                    self.assertEqual(withdraw_move(booking, request_id), withdraw_move(booking, request_id))
                else:
                    frappe.set_user(approver.name)
                    review = frappe.db.get_value(approvals.DOCTYPE, {"request": proposal["request"]}, "name")
                    task = frappe.db.get_value("Workflow Task", {"reference_doctype": approvals.DOCTYPE,
                                               "reference_name": review, "approver": approver.name}, "name")
                    api.vote(task, action="Reject", comment="Unavailable", request_id=frappe.generate_hash(length=22))
                self.assertEqual(frappe.db.get_value("DN Booking Request", proposal["request"], "status"),
                                 "Cancelled" if withdraw else "Rejected")
                self.assertEqual(reservations.version_items(doc.proposed_version)[0].status, "Cancelled")
                self.assertEqual(frappe.db.get_value("DN Booking", booking, "active_version"), previous)
                self.assertFalse(frappe.db.get_value("DN Booking", booking, "proposed_version"))

    def test_AT_05_AT_06_INT_01_INT_02_INT_03_linked_calendar(self):
        frappe.set_user("Administrator")
        with patch("dinext_booking.notifications.frappe.enqueue"):
            loc = make_location()
            room = make_resource(loc.name, capabilities=("Calendar","Map"))
            other = make_resource(loc.name, capabilities=("Calendar","Map"))
            start,end = make_calendar_slot()
            result=reservations.create(request(room.name, start=start,end=end,create_event=True,subject="Test Booking"),
                                       frappe.generate_hash(length=22))
            b=frappe.get_doc("DN Booking",result["bookings"][0])
            self.assertTrue(b.event)
            event=frappe.get_doc("Event",b.event)
            event.starts_on=event.starts_on+timedelta(hours=1)
            event.ends_on=event.ends_on+timedelta(hours=1)
            event.save()
            new_version=frappe.db.get_value("DN Booking",b.name,"active_version")
            self.assertNotEqual(new_version,b.active_version)
            self.assertEqual(frappe.db.get_value("DN Booking Version",new_version,"starts_at"),start+timedelta(hours=1))
            self.assertEqual(frappe.db.count("DN Booking",{"event":b.event}),1)
            reservations.create(request(room.name, start=start+timedelta(hours=2),end=end+timedelta(hours=2)),
                                frappe.generate_hash(length=22))
            event.reload()
            prior=(event.starts_on,event.ends_on)
            event.starts_on=event.starts_on+timedelta(hours=1)
            event.ends_on=event.ends_on+timedelta(hours=1)
            with self.assertRaises(Conflict):
                event.save()
            saved=frappe.get_doc("Event",event.name)
            self.assertEqual((saved.starts_on,saved.ends_on),prior)
            self.assertEqual(frappe.db.get_value("DN Booking",b.name,"active_version"),new_version)
