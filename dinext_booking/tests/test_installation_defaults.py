"""Installation, upgrades and the first real resource on a configured site."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_booking import install, notifications, policies
from dinext_booking.access import Access
from dinext_booking.api.v1 import bookings
from dinext_booking.core import insert
from dinext_booking.tests.factories import code, make_location, make_policy, make_user, request


class TestInstallationDefaults(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        self.addCleanup(frappe.set_user, "Administrator")
        self.addCleanup(setattr, frappe.local, "message_log", [])
        frappe.db.savepoint("booking_defaults")
        self.addCleanup(frappe.db.rollback, save_point="booking_defaults")
        self.template = install.office_template()

    def first_resource(self):
        place = frappe.get_doc({"doctype": "Location", "location_name": code("Location"), "is_group": 1}).insert()
        return dict(location=place.name, company=frappe.db.get_value("Company", {}, "name"),
                    resource_code=code("First desk"), resource_type=install.location_defaults()["resource_type"])

    def test_ready_catalog_and_editable_base_policy(self):
        settings = frappe.get_single("DN Booking Settings")
        self.assertTrue(settings.default_policy)
        policy = frappe.get_doc("DN Booking Policy", settings.default_policy)
        self.assertEqual({r.setting: policies.rule_value(r.setting, r.mode, r.value)
                          for r in policy.rules}, policies.defaults())
        self.assertTrue(settings.role_actions)
        self.assertTrue(settings.enable_portal)
        role = frappe.get_doc("Role Profile", install.site_label(self.template["role_profile"]))
        self.assertEqual([r.role for r in role.roles], ["Booking User"])
        for label in self.template["location_types"]:
            self.assertTrue(frappe.db.exists("DN Booking Location Type", install.site_label(label)))
        for row in self.template["types"]:
            name = install.site_label(row["label"])
            doc = frappe.get_doc("DN Resource Type", name)
            self.assertEqual({r.capability for r in doc.capabilities}, set(row["capabilities"]))
            scope_key = policies.binding_scope_key(resource_type=name)
            self.assertTrue(frappe.db.exists("DN Policy Binding", {"scope_key": scope_key, "enabled": 1}))
            self.assertEqual(frappe.db.count("DN Resource Type Feature", {"resource_type": name, "required": 0,
                                                                         "filterable": 1}), len(row["features"]))

    def test_upgrade_preserves_legacy_type_and_custom_site_policy(self):
        template = install.office_template()
        legacy, added = template["types"][:2]
        legacy["label"] = code("Existing type")
        added["label"] = code("New type")
        added["policy_label"] = code("New policy")
        template["base_policy"] = code("Base")
        existing = insert("DN Resource Type", display_name=legacy["label"], enabled=0)
        current = make_policy(min_minutes=45)
        settings = frappe.get_single("DN Booking Settings")
        settings.default_policy = current.name
        settings.save()
        with patch.object(install, "office_template", return_value=template):
            install.install_defaults()
            install.install_defaults()
        settings.reload()
        self.assertEqual(settings.default_policy, current.name)
        self.assertFalse(frappe.db.exists("DN Policy Binding", {"resource_type": existing.name}))
        self.assertFalse(frappe.db.exists("DN Resource Type Feature", {"resource_type": existing.name}))
        self.assertEqual(frappe.db.count("DN Policy Binding", {"resource_type": added["label"]}), 1)
        self.assertEqual(frappe.db.count("DN Booking Policy", {"display_name": template["base_policy"]}), 1)

    def test_repeated_setup_preserves_changes_and_creates_no_inventory(self):
        def counts():
            return {dt: frappe.db.count(dt) for dt in (
                "DN Booking Location Type", "DN Resource Type", "DN Resource Feature", "DN Resource Type Feature",
                "DN Booking Policy", "DN Policy Binding", "DN Booking Grant", "DN Booking Notification Rule",
                "Role Profile", "DN Booking Location", "DN Resource", "DN Booking", "User",
            )}

        custom = make_policy(min_minutes=45)
        settings = frappe.get_single("DN Booking Settings")
        settings.default_policy = custom.name
        settings.enable_calendar = 0
        settings.save()
        desk = frappe.get_doc("DN Resource Type", install.location_defaults()["resource_type"])
        desk.display_name = code("Custom name")
        desk.enabled = 0
        desk.save()
        before = counts()
        install.install_defaults()
        self.assertEqual(counts(), before)
        settings.reload()
        self.assertEqual(settings.default_policy, custom.name)
        self.assertFalse(settings.enable_calendar)
        desk.reload()
        self.assertFalse(desk.enabled)
        self.assertIsNone(install.location_defaults()["resource_type"])

    def test_repeated_location_import_uses_existing_types(self):
        location = make_location()
        before = frappe.db.count("DN Resource Type")
        types = install.import_office_template(location.name)
        self.assertEqual(types, install.import_office_template(location.name))
        self.assertEqual(frappe.db.count("DN Resource Type"), before)
        self.assertEqual(frappe.db.count("DN Policy Binding", {"booking_location": location.name}), len(types))
        for item in types:
            scope_key = policies.binding_scope_key(booking_location=location.name, resource_type=item)
            self.assertTrue(frappe.db.exists("DN Policy Binding", {"scope_key": scope_key}))

    def test_first_booking_personal_access_and_no_descendants(self):
        data = self.first_resource()
        resource = install.setup_location(**data, allow_booking_users=1)
        self.assertEqual(frappe.get_doc("DN Resource", resource).display_name, data["resource_code"])
        child = make_location(parent=data["location"])
        member, outsider = make_user("Booking User"), make_user()
        self.assertFalse(Access(outsider.name).can("View", data["location"]))
        self.assertFalse(Access(member.name).can("View", child.name))
        self.assertFalse(Access(member.name).can("View Occupants", data["location"]))
        frappe.set_user(member.name)
        result = bookings.create(request(resource), frappe.generate_hash(length=22))
        self.assertEqual(result["status"], "Confirmed")

    def test_setup_requires_admin_and_explicit_grant(self):
        data = self.first_resource()
        member = make_user("Booking User")
        with self.set_user(member.name), self.assertRaises(frappe.PermissionError):
            install.setup_location(**data, allow_booking_users=1)
        self.assertFalse(frappe.db.exists("DN Booking Location", data["location"]))
        install.setup_location(**data)
        self.assertFalse(Access(member.name).can("View", data["location"]))
        with self.assertRaises(frappe.ValidationError):
            install.setup_location(**data, allow_booking_users=1)
        self.assertFalse(frappe.db.exists("DN Booking Grant", {"booking_location": data["location"]}))

    def test_duplicate_code_and_disabled_type_cannot_create_a_location(self):
        data = self.first_resource()
        install.setup_location(**data)
        other = self.first_resource()
        with self.assertRaises(frappe.ValidationError):
            install.setup_location(**{**other, "resource_code": data["resource_code"]}, allow_booking_users=1)
        disabled = insert("DN Resource Type", display_name=code("Disabled"), enabled=0)
        with self.assertRaises(frappe.ValidationError):
            install.setup_location(**{**other, "resource_type": disabled.name}, allow_booking_users=1)
        self.assertFalse(frappe.db.exists("DN Booking Location", other["location"]))
        self.assertFalse(frappe.db.exists("DN Booking Grant", {"booking_location": other["location"]}))

    def test_notifications_respect_disabled_rules_and_account_type(self):
        visitor = make_user("Booking User")
        for event in notifications.EVENT_TEXT:
            self.assertEqual(notifications.channels(event, "Administrator"), [("Desk", None)])
            self.assertFalse(notifications.channels(event, visitor.name))
        rule = frappe.get_doc("DN Booking Notification Rule", {"event": "Confirmed", "channel": "Desk"})
        rule.enabled = 0
        rule.save()
        install.install_defaults()
        self.assertFalse(notifications.channels("Confirmed", "Administrator"))
        insert("DN Booking Notification Rule", event="Confirmed", channel="Email")
        self.assertEqual(notifications.channels("Confirmed", visitor.name), [("Email", None)])
