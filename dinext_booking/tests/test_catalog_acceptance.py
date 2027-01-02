import json
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_booking import reservations
from dinext_booking.access import Access
from dinext_booking.api.v1 import availability, bookings, choices, equipment, reports, resources
from dinext_booking.catalog import allowed_locations
from dinext_booking.core import insert, iso, json_value, stable_json
from dinext_booking.maps import service
from dinext_booking.tests.factories import (
    code, grant, make_calendar_slot, make_location, make_policy, make_resource, make_user, request,
)
from dinext_booking.tests.integration_fixtures import make_project


class TestCatalogAcceptance(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.addCleanup(frappe.set_user, "Administrator")
        self.addCleanup(setattr, frappe.local, "message_log", [])
        frappe.db.savepoint("booking_catalog_test")
        self.addCleanup(frappe.db.rollback, save_point="booking_catalog_test")
        self.location = make_location()
        self.reader = make_user("Booking User", "Booking Analyst")
        grant(self.reader.name, self.location.name, "View", "Book", "View Reports")
        self.start, self.end = make_calendar_slot()
        self.date = self.start.date().isoformat()

    def test_CFG_01_an_empty_location_has_no_implied_resources_or_plan(self):
        frappe.set_user(self.reader.name)
        place = self.location.name
        self.assertIn(place, [entry["id"] for entry in allowed_locations(Access(self.reader.name))])
        self.assertEqual(resources.search(place), {"resources": [], "filters": []})
        self.assertEqual(availability.get(place, iso(self.start), iso(self.end))["resources"], [])
        self.assertIsNone(service.published(Access(self.reader.name), place))
        self.assertEqual(reports.summary(place, self.date, self.date), [])

    def test_desk_report_choices_exclude_locations_and_types_outside_scope(self):
        from frappe.desk.search import search_link

        hidden = make_location()
        grant(self.reader.name, hidden.name, "View")
        allowed = make_resource(self.location.name)
        denied = make_resource(self.location.name)
        insert("DN Booking Grant", subject_type="User", subject=self.reader.name, operation="View Reports",
               resource=denied.name, effect="Deny", enabled=1)
        frappe.set_user(self.reader.name)
        locations = search_link("DN Booking Location", "",
                                query="dinext_booking.api.v1.choices.locations", filters={"kind": "usage"})
        self.assertIn(self.location.name, {entry["value"] for entry in locations})
        self.assertNotIn(hidden.name, {entry["value"] for entry in locations})
        types = search_link("DN Resource Type", "", query="dinext_booking.api.v1.choices.resource_types",
                            filters={"location": self.location.name})
        self.assertEqual([entry["value"] for entry in types], [allowed.resource_type])

    def test_desk_assignment_report_filters_the_period(self):
        resource = make_resource(self.location.name)
        selected = insert("DN Assignment", resource=resource.name, beneficiary=self.reader.name,
                          valid_from=self.start, enabled=1)
        insert("DN Assignment", resource=resource.name, beneficiary=self.reader.name,
               valid_from=self.start - timedelta(days=3), valid_until=self.start - timedelta(days=2), enabled=1)
        frappe.set_user(self.reader.name)
        rows = reports.operating(self.location.name, self.date, self.date, "assignments")
        self.assertEqual([(row["item"], row["label"], row["status"]) for row in rows],
                         [(selected.name, resource.display_name, "Assigned")])

    def test_recipients_follow_the_selected_resource_policy_and_grants(self):
        coordinator = make_user("Booking Coordinator")
        grant(coordinator.name, self.location.name, "View", "Book for Others")
        denied = make_user("Booking User")
        grant(denied.name, self.location.name, "View")
        allowed_resource = make_resource(self.location.name, policy=make_policy(allow_group=True).name)
        private_resource = make_resource(self.location.name, policy=make_policy(allow_group=False).name)
        frappe.set_user(coordinator.name)
        self.assertEqual([entry["id"] for entry in
                          choices.booking_recipients(allowed_resource.name, self.reader.name)], [self.reader.name])
        self.assertEqual(choices.booking_recipients(allowed_resource.name, denied.name), [])
        self.assertEqual(choices.booking_recipients(private_resource.name, self.reader.name), [])

    def test_AT_13_booking_user_role_preserves_an_existing_website_account_type(self):
        visitor = make_user()
        self.assertEqual(visitor.user_type, "Website User")
        visitor.add_roles("Booking User")
        visitor.reload()
        self.assertIn("Booking User", {record.role for record in visitor.roles})
        self.assertEqual(visitor.user_type, "Website User")
        self.assertFalse(frappe.db.exists("Employee", {"user_id": visitor.name}))

    def test_CFG_03_all_office_types_keep_their_identity_and_capabilities_when_renamed(self):
        path = Path(__file__).parents[1] / "setup_templates" / "office.json"
        templates = json.loads(path.read_text())["types"]
        expected = {}
        for template in templates:
            resource = make_resource(self.location.name, capabilities=tuple(template["capabilities"]))
            category = frappe.get_doc("DN Resource Type", resource.resource_type)
            category.display_name = code("Renamed " + template["label"])
            category.save(ignore_permissions=True)
            expected[resource.name] = (category.name, category.display_name, set(template["capabilities"]))
        self.assertEqual(len(expected), 4)
        frappe.set_user(self.reader.name)
        found = resources.search(self.location.name)["resources"]
        self.assertEqual({entry["id"] for entry in found}, set(expected))
        for entry in found:
            category, name, flags = expected[entry["id"]]
            self.assertEqual((entry["type"], entry["type_label"], set(entry["capabilities"])), (category, name, flags))
            usage = reports.summary(self.location.name, self.date, self.date, resource_type=category)
            self.assertEqual([row["resource"] for row in usage], [entry["id"]])
        body = request(*expected, start=self.start, end=self.end)
        result = bookings.create(body, frappe.generate_hash(length=22))
        self.assertEqual(result["status"], "Confirmed")
        self.assertEqual({item["resource"] for item in bookings.get(result["bookings"][0])["items"]}, set(expected))

    def test_CFG_05_custom_handover_type_supports_actual_issue(self):
        instrument = make_resource(self.location.name, capabilities=("Map", "Handover"))
        operator = make_user("Booking Operator")
        grant(operator.name, self.location.name, "Operate")
        frappe.set_user(self.reader.name)
        result = bookings.create(request(instrument.name, start=self.start, end=self.end), frappe.generate_hash(length=22))
        item_id = bookings.get(result["bookings"][0])["items"][0]["id"]
        snapshot = frappe.db.get_value("DN Booking Item", item_id, "policy_snapshot")
        self.assertTrue(json_value(snapshot)["handover"])
        frappe.set_user(operator.name)
        with patch("dinext_booking.equipment.now", return_value=self.start):
            issued = equipment.issue(item_id, frappe.generate_hash(length=22))
        self.assertEqual((issued["status"], issued["custodian"]), ("Issued", self.reader.name))
        record = frappe.db.get_value("DN Equipment Handover", {"item": item_id, "action": "Issue"},
                                     ["resource", "beneficiary", "operator", "booking_location"], as_dict=True)
        self.assertEqual(dict(record), {"resource": instrument.name, "beneficiary": self.reader.name,
                                        "operator": operator.name, "booking_location": self.location.name})
        frappe.set_user(self.reader.name)
        self.assertEqual(equipment.list_my()[0]["item"], item_id)

    def test_ACL_08_busy_only_omits_a_real_subject_project_and_beneficiary(self):
        project, _ = make_project(self.location.company)
        resource = make_resource(self.location.name, capabilities=("Map", "Project"))
        secret = code("Private reservation")
        # Book a real project and confirm that the data exists before checking the other user's projection.
        with (patch("dinext_booking.reservations.settings", return_value=frappe._dict(enable_projects=1)),
              patch("dinext_booking.notifications.channels", return_value=[])):
            data = request(resource.name, start=self.start, end=self.end, purpose=secret, project=project.name)
            result = reservations.create(data, frappe.generate_hash(length=22))
        booking = frappe.get_doc("DN Booking", result["bookings"][0])
        version = frappe.get_doc("DN Booking Version", booking.active_version)
        self.assertEqual((booking.project, version.purpose, booking.organizer), (project.name, secret, "Administrator"))
        frappe.set_user(self.reader.name)
        state = availability.get(self.location.name, iso(self.start), iso(self.end))["resources"][0]
        self.assertEqual(state["state"], "busy")
        self.assertTrue({"occupants", "purpose", "project", "organizer", "email"}.isdisjoint(state))
        payload = stable_json(state)
        for protected in (project.name, secret, "Administrator"):
            self.assertNotIn(protected, payload)
        with self.assertRaises(frappe.PermissionError):
            bookings.get(booking.name)
