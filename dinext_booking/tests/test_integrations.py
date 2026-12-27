import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import frappe
from frappe.desk.calendar import update_event
from frappe.tests.utils import FrappeTestCase
from frappe.utils import nowdate, now_datetime

from dinext_booking import hooks, notifications, reservations
from dinext_booking.api.v1 import bookings, incidents
from dinext_booking.core import Conflict, change, insert, settings
from dinext_booking.i18n import _
from dinext_booking.integrations import assets, calendar, helpdesk, projects
from dinext_booking.tests.factories import code, grant, make_calendar_slot, make_location, make_resource, make_user, request
from dinext_booking.tests.integration_fixtures import make_event, make_project, token, without_project_messages


def move_native_event(event, delta):
    update_event(json.dumps({
        "doctype": "Event", "name": event.name,
        "starts_on": str(event.starts_on + delta), "ends_on": str(event.ends_on + delta),
    }), json.dumps({"start": "starts_on", "end": "ends_on"}))


class TestBookingIntegrations(FrappeTestCase):
    def setUp(self):
        frappe.set_user("Administrator")
        frappe.db.savepoint("booking_integrations")
        self.addCleanup(frappe.db.rollback, save_point="booking_integrations")
        self.addCleanup(frappe.set_user, "Administrator")
        self.addCleanup(setattr, frappe.local, "message_log", [])
        self.enterContext(patch("frappe.enqueue"))
        self.enterContext(patch("frappe.sendmail"))
        self.location = make_location()
        self.start, self.end = make_calendar_slot()

    def reserve(self, *resources, **options):
        return reservations.create(request(*resources, start=self.start, end=self.end, **options),
                                   token())["bookings"][0]

    def native_asset(self):
        account = frappe.db.get_value("Account", {
            "company": self.location.company, "account_type": "Fixed Asset", "is_group": 0,
        }, "name")
        self.assertTrue(account, "A fixed asset account is required for the synthetic asset")
        category = frappe.get_doc({
            "doctype": "Asset Category", "asset_category_name": code("Asset Category"),
            "enable_cwip_accounting": 0, "non_depreciable_category": 1,
            "accounts": [{"company_name": self.location.company, "fixed_asset_account": account}],
        }).insert()
        item = frappe.get_doc({
            "doctype": "Item", "item_code": code("Asset Item"), "item_group": "All Item Groups",
            "stock_uom": "Nos", "is_stock_item": 0, "is_fixed_asset": 1, "asset_category": category.name,
        }).insert()
        return frappe.get_doc({
            "doctype": "Asset", "asset_name": code("Asset"), "item_code": item.name,
            "company": self.location.company, "location": self.location.location,
            "purchase_date": nowdate(), "available_for_use_date": nowdate(),
            "calculate_depreciation": 0, "is_existing_asset": 1, "purchase_amount": 100, "gross_purchase_amount": 100,
        }).insert()

    def native_repair(self, asset):
        return frappe.get_doc({
            "doctype": "Asset Repair", "asset": asset, "failure_date": now_datetime(),
            "company": self.location.company, "repair_status": "Pending",
        }).insert()

    def require_provider(self, app):
        if app not in frappe.get_installed_apps():
            self.skipTest(f"{app} is verified on the installed-provider site")

    def test_INT_01_native_event_creation_is_idempotent(self):
        room = make_resource(self.location.name, capabilities=("Calendar",))
        attendee = make_user("Booking User")
        subject = code("Event")
        data = request(room.name, start=self.start, end=self.end, create_event=True,
                       participants=[attendee.name], subject=subject)
        command = token()
        result = reservations.create(data, command)
        self.assertEqual(reservations.create(data, command), result)
        booking = frappe.get_doc("DN Booking", result["bookings"][0])
        event = frappe.get_doc("Event", booking.event)
        self.assertEqual(frappe.db.count("Event", {"subject": subject}), 1)
        self.assertEqual((event.event_type, event.location), ("Private", room.display_name))
        self.assertEqual([row.reference_docname for row in event.event_participants], [attendee.name])

    def test_AT_05_AT_06_INT_02_INT_03_native_calendar_updates_and_conflict_rollback(self):
        room = make_resource(self.location.name, capabilities=("Calendar",))
        alternate = make_resource(self.location.name, category=room.resource_type)
        reference = ("Company", self.location.company)
        event = make_event(self.start, self.end, location="Original meeting point", reference=reference)
        booking = self.reserve(room.name, event=event.name)
        event.reload()
        self.assertEqual(event.location, room.display_name)
        self.assertEqual((event.reference_doctype, event.reference_docname), reference)
        self.assertEqual(calendar.event_context(event.name)["booking"], booking)

        hour = timedelta(hours=1)
        move_native_event(event, hour)
        first_move = frappe.get_doc("DN Booking", booking).active_version
        self.assertEqual(frappe.db.get_value("DN Booking Version", first_move, "starts_at"), self.start + hour)
        self.assertEqual(frappe.db.count("DN Booking Version", {"booking": booking}), 2)

        bookings.reschedule(booking, request(alternate.name, start=self.start + hour, end=self.end + hour), token())
        event.reload()
        self.assertEqual(event.location, alternate.display_name)
        self.assertEqual(frappe.db.count("DN Booking Version", {"booking": booking}), 3)
        self.assertEqual(frappe.db.count("DN Booking", {"event": event.name}), 1)
        self.assertEqual(frappe.db.count("Event", {"subject": event.subject}), 1)

        reservations.create(request(alternate.name, start=self.start + 2 * hour, end=self.end + 2 * hour), token())
        prior = (event.starts_on, event.ends_on)
        active = frappe.db.get_value("DN Booking", booking, "active_version")
        with self.assertRaises(Conflict) as conflict:
            move_native_event(event, hour)
        self.assertEqual(conflict.exception.code, "BUSY")
        event.reload()
        self.assertEqual((event.starts_on, event.ends_on), prior)
        self.assertEqual(frappe.db.get_value("DN Booking", booking, "active_version"), active)
        self.assertEqual([i.status for i in reservations.version_items(active)], ["Confirmed"])

    def test_INT_04_protects_linked_event_then_releases_the_room_and_preserves_meeting(self):
        room = make_resource(self.location.name, capabilities=("Calendar",))
        event = make_event(self.start, self.end, location="Original meeting point")
        booking = self.reserve(room.name, event=event.name)
        with self.assertRaises(frappe.ValidationError):
            frappe.delete_doc("Event", event.name)
        self.assertTrue(frappe.db.exists("Event", event.name))

        result = bookings.cancel(booking, token(), keep_event=1)
        self.assertEqual(result["status"], "Cancelled")
        self.assertFalse(frappe.db.get_value("DN Booking", booking, "event"))
        event.reload()
        self.assertEqual((event.status, event.location), ("Open", "Original meeting point"))
        self.assertEqual(frappe.db.get_value("DN Booking", self.reserve(room.name), "status"), "Confirmed")
        frappe.delete_doc("Event", event.name)
        self.assertFalse(frappe.db.exists("Event", event.name))

    def test_INT_04_cancelling_native_event_releases_booking(self):
        room = make_resource(self.location.name, capabilities=("Calendar",))
        event = make_event(self.start, self.end)
        booking = self.reserve(room.name, event=event.name)
        event.reload()
        event.status = "Cancelled"
        event.save()
        self.assertEqual(frappe.db.get_value("DN Booking", booking, "status"), "Cancelled")
        self.assertEqual(frappe.db.get_value("DN Booking", self.reserve(room.name), "status"), "Confirmed")

    def test_INT_04_withdrawing_pending_room_retains_the_existing_meeting_location(self):
        approver = make_user("Booking Approver")
        grant(approver.name, self.location.name, "View", "Approve")
        group = frappe.get_doc({"doctype": "User Group", "name": code("Approvers"),
                                "user_group_members": [{"user": approver.name}]}).insert()
        policy = insert("DN Booking Policy", display_name=code("Calendar Approval"),
                        approval_groups_mode="Set", approval_groups=[{"user_group": group.name}],
                        rules=[{"setting": "approval_required", "mode": "Set", "value": "true"}])
        room = make_resource(self.location.name, capabilities=("Calendar",), policy=policy.name)
        event = make_event(self.start, self.end, location="Original meeting point")
        booking = self.reserve(room.name, event=event.name)
        self.assertEqual(frappe.db.get_value("DN Booking", booking, "status"), "Pending Approval")
        self.assertEqual(bookings.cancel(booking, token(), keep_event=1)["status"], "Cancelled")
        self.assertFalse(frappe.db.get_value("DN Booking", booking, "event"))
        event.reload()
        self.assertEqual((event.status, event.location), ("Open", "Original meeting point"))

    def test_AT_10_INT_05_live_project_team_and_per_recipient_access(self):
        self.require_provider("dinext_projects")
        coordinator = make_user("Booking Coordinator", "System Manager")
        first = make_user("Booking User")
        second = make_user("Booking User")
        expired = make_user("Booking User")
        role = frappe.get_doc({"doctype": "Project Role", "role_name": code("Project Role"), "enabled": 1}).insert()
        yesterday = (now_datetime() - timedelta(days=1)).date()
        project, _ = make_project(self.location.company, role=role.name, members=[
            (first.name, None), (second.name, None), (expired.name, yesterday),
        ])
        frappe.share.add("Project", project.name, coordinator.name, read=1)
        grant(coordinator.name, self.location.name, "View", "Book for Others")
        grant(first.name, self.location.name, "View", "Book")
        grant(second.name, self.location.name, "View")
        resource_type = ("Group Booking",)
        one = make_resource(self.location.name, capabilities=resource_type)
        two = make_resource(self.location.name, category=one.resource_type)

        frappe.set_user(coordinator.name)
        self.assertEqual({entry["id"] for entry in projects.team(project.name)}, {first.name, second.name})
        data = request(start=self.start, end=self.end, project=project.name, items=[
            {"resource": one.name, "beneficiary": first.name}, {"resource": two.name, "beneficiary": second.name},
        ])
        frappe.db.savepoint("team_access")
        with self.assertRaises(frappe.PermissionError):
            reservations.create(data, token())
        frappe.db.rollback(save_point="team_access")
        self.assertFalse(frappe.db.exists("DN Booking Item", {"resource": one.name}))
        self.assertFalse(frappe.db.exists("DN Booking Item", {"resource": two.name}))

        frappe.set_user("Administrator")
        grant(second.name, self.location.name, "Book")
        project.reload()
        project.custom_ts_details[2].pt_valid_for = None
        with without_project_messages():
            project.save()
        frappe.set_user(coordinator.name)
        self.assertEqual({entry["id"] for entry in projects.team(project.name)}, {first.name, second.name, expired.name})
        result = reservations.create(data, token())
        version = frappe.db.get_value("DN Booking", result["bookings"][0], "active_version")
        self.assertEqual({i.beneficiary for i in reservations.version_items(version)}, {first.name, second.name})

    def test_INT_06_meeting_notes_and_dms_keep_provider_permissions(self):
        self.require_provider("dinext_projects")
        self.require_provider("dinext_dms")
        from dinext_dms import constants as dms
        from dinext_dms.ingestion import ingest
        from dinext_dms.revisions import register_archive

        project, _ = make_project(self.location.company)
        notes = frappe.get_doc({"doctype": "Meeting Notes", "project": project.name}).insert(
            set_name=code("Meeting Notes"),
        )
        room = make_resource(self.location.name, capabilities=("Group Booking",))
        participant = make_user("Booking Coordinator")
        grant(participant.name, self.location.name, "View", "Book")
        frappe.share.add("Project", project.name, participant.name, read=1)
        data = request(start=self.start, end=self.end, project=project.name,
                       items=[{"resource": room.name, "beneficiary": participant.name}])
        booking = reservations.create(data, token())["bookings"][0]
        link = projects.link_meeting(booking, notes.name)
        self.assertEqual(projects.link_meeting(booking, notes.name), link)

        category = frappe.get_doc({
            "doctype": dms.CATEGORY, "category_name": code("DMS Category"), dms.CATEGORY_MODE: dms.ARCHIVE,
        }).insert()
        storage = Path(self.enterContext(TemporaryDirectory(prefix="booking-dms-")))
        self.enterContext(patch("dinext_dms.storage._blob_path",
                                side_effect=lambda version, kind, checksum: storage / f"{version}-{kind}-{checksum}"))
        material = ingest(title=code("DMS material"), filename="synthetic-notes.txt", content=b"Project notes",
                          operation_id=token(), company=self.location.company, category=category.name,
                          management_mode=dms.ARCHIVE, primary_doctype="Project", primary_name=project.name)
        register_archive(material.name, token())
        visible = projects.booking_materials(booking)
        self.assertEqual(visible["meeting_notes"], [notes.name])
        self.assertEqual([entry["revision"] for entry in visible["documents"]], [material.name])

        frappe.set_user(participant.name)
        limited = projects.booking_materials(booking)
        self.assertFalse(limited["meeting_notes"])
        self.assertFalse(limited["documents"])
        with self.assertRaises(frappe.PermissionError):
            projects.link_meeting(booking, notes.name)
        frappe.set_user("Administrator")
        frappe.share.add("Meeting Notes", notes.name, participant.name, read=1)
        frappe.set_user(participant.name)
        limited = projects.booking_materials(booking)
        self.assertEqual(limited["meeting_notes"], [notes.name])
        self.assertFalse(limited["documents"])

    def test_AT_18_installed_helpdesk_creates_ticket_as_reporter(self):
        self.require_provider("helpdesk")
        from helpdesk.helpdesk.doctype.hd_ticket.hd_ticket import HDTicket

        resource = make_resource(self.location.name)
        reporter = make_user("Booking User", "HD Customer")
        grant(reporter.name, self.location.name, "View")
        frappe.set_user(reporter.name)
        with (patch.object(helpdesk, "settings", return_value=frappe._dict(enable_helpdesk=True)),
              patch.object(HDTicket, "capture_ticket_created_telemetry_events")):
            submission = token()
            result = incidents.create(resource.name, "Synthetic equipment failure", submission)
            self.assertEqual(incidents.create(resource.name, "Synthetic equipment failure", submission), result)
        self.assertTrue(result["ticket"], "The installed Helpdesk API did not create the ticket")
        incident = frappe.get_doc("DN Resource Incident", result["incident"])
        ticket = frappe.get_doc("HD Ticket", result["ticket"])
        self.assertEqual((incident.status, incident.reported_by, incident.ticket), ("Open", reporter.name, ticket.name))
        self.assertEqual(ticket.raised_by, reporter.name)
        self.assertTrue(frappe.has_permission("HD Ticket", "read", doc=ticket))

    def test_AT_19_INT_09_EXT_03_required_apps_only_keep_booking_and_incident_available(self):
        resource = make_resource(self.location.name)
        member = make_user("Booking User")
        grant(member.name, self.location.name, "View", "Book")
        frappe.set_user(member.name)
        with (patch.object(helpdesk, "settings", return_value=frappe._dict(enable_helpdesk=True)),
              patch("frappe.get_installed_apps", return_value=hooks.required_apps + ["dinext_booking"])):
            available = helpdesk.enabled()
        self.assertFalse(available)
        with patch.object(helpdesk, "enabled", return_value=available):
            result = incidents.create(resource.name, "Synthetic provider unavailable", token())
            self.assertEqual(frappe.db.get_value("DN Booking", self.reserve(resource.name), "status"), "Confirmed")
        self.assertIsNone(result["ticket"])
        self.assertEqual(frappe.db.get_value("DN Resource Incident", result["incident"], "status"), "Open")

    def test_AT_18_helpdesk_failure_preserves_local_incident(self):
        self.require_provider("helpdesk")
        resource = make_resource(self.location.name)
        reporter = make_user("Booking User")
        grant(reporter.name, self.location.name, "View")
        frappe.set_user(reporter.name)
        with (patch.object(helpdesk, "settings", return_value=frappe._dict(enable_helpdesk=True)),
              patch("frappe.log_error") as error):
            result = incidents.create(resource.name, "Synthetic report without Helpdesk create permission", token())
        self.assertIsNone(result["ticket"])
        self.assertEqual(frappe.db.get_value("DN Resource Incident", result["incident"], "reported_by"), reporter.name)
        error.assert_called_once()

    def test_AT_25_INT_07_INT_08_INT_10_I18N_07_raven_recovers_from_durable_outbox(self):
        self.require_provider("raven")
        from raven.raven_bot.doctype.raven_bot.raven_bot import RavenBot

        resource = make_resource(self.location.name)
        recipient = make_user("Booking User", lang="ru")
        grant(recipient.name, self.location.name, "View", "Book")
        bot = frappe.get_doc({"doctype": "Raven Bot", "bot_name": code("Raven Bot"), "is_ai_bot": 0}).insert()
        insert("DN Booking Notification Rule", event="Confirmed", channel="Raven", enabled=1)
        config = frappe._dict(enabled=1, enable_raven=1, raven_bot=None, scheduler_batch=50)
        frappe.set_user(recipient.name)
        with (patch.object(notifications, "settings", return_value=config), patch("frappe.log_error"),
              patch.object(RavenBot, "send_direct_message", autospec=True) as send):
            booking = self.reserve(resource.name)
            name = frappe.db.get_value("DN Booking Outbox", {
                "booking": booking, "recipient": recipient.name, "channel": "Raven",
            }, "name")
            self.assertTrue(name)
            notifications._deliver(name)
            pending = frappe.get_doc("DN Booking Outbox", name)
            self.assertEqual((pending.status, pending.attempts), ("Pending", 1))
            send.assert_not_called()
            config.raven_bot = bot.name
            send.side_effect = ConnectionError("Synthetic Raven outage")
            with patch.object(notifications, "now", return_value=pending.next_attempt_at):
                notifications._deliver(name)
            pending.reload()
            self.assertEqual((pending.status, pending.attempts), ("Pending", 2))
            self.assertEqual(frappe.db.get_value("DN Booking", booking, "status"), "Confirmed")
            send.reset_mock()
            send.side_effect = None
            with patch.object(notifications, "now", return_value=pending.next_attempt_at):
                notifications._deliver(name)
                notifications._deliver(name)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[0].name, bot.name)
            self.assertEqual(send.call_args.args[1], recipient.name)
            self.assertEqual(send.call_args.kwargs["text"], _("Your booking was confirmed.", lang="ru"))
        self.assertEqual(frappe.db.get_value("DN Booking Outbox", name, "status"), "Sent")

    def test_EQUIP_09_native_asset_repair_notifies_existing_bookings_and_blocks_new_ones(self):
        asset = self.native_asset()
        resource = make_resource(self.location.name, capabilities=("Handover",))
        change("DN Resource", resource.name, asset=asset.name)
        booking = self.reserve(resource.name)
        repair = self.native_repair(asset.name)
        self.assertEqual(frappe.db.get_value("Asset", asset.name, "status"), "Out of Order")
        self.assertTrue(frappe.db.exists("DN Booking Outbox", {
            "booking": booking, "event": "Location Closed", "recipient": "Administrator",
        }))
        self.assertEqual(frappe.db.get_value("DN Booking", booking, "status"), "Confirmed")
        with self.assertRaises(Conflict) as conflict:
            reservations.create(request(resource.name, start=self.end, end=self.end + timedelta(hours=1)), token())
        self.assertEqual(conflict.exception.code, "UNAVAILABLE")
        repair.repair_status = "Completed"
        repair.completion_date = now_datetime()
        repair.save()
        self.assertNotEqual(frappe.db.get_value("Asset", asset.name, "status"), "Out of Order")

    def test_EXT_02_all_document_hooks_and_outbox_scheduler_are_registered(self):
        events = frappe.get_doc_hooks()
        for doctype, configured in hooks.doc_events.items():
            for event, handler in configured.items():
                self.assertIn(handler, events[doctype][event])
                self.assertTrue(callable(frappe.get_attr(handler)))
        self.assertIn("dinext_booking.notifications.drain", frappe.get_hooks("scheduler_events")["cron"]["* * * * *"])

    def test_EXT_04_paused_booking_leaves_native_calendar_and_repair_working(self):
        room = make_resource(self.location.name, capabilities=("Calendar",))
        event = make_event(self.start, self.end)
        booking = self.reserve(room.name, event=event.name)
        version = frappe.db.get_value("DN Booking", booking, "active_version")
        asset = self.native_asset()
        tool = make_resource(self.location.name, capabilities=("Handover",))
        change("DN Resource", tool.name, asset=asset.name)
        asset_booking = self.reserve(tool.name)
        event.reload()
        later = event.starts_on + timedelta(hours=1)
        config = frappe._dict(settings().as_dict())
        config.enabled = 0
        with (patch.object(calendar, "settings", return_value=config),
              patch.object(assets, "settings", return_value=config),
              patch("dinext_booking.core.settings", return_value=config)):
            with self.assertRaises(frappe.PermissionError):
                bookings.get(booking)
            move_native_event(event, timedelta(hours=1))
            self.native_repair(asset.name)
        event.reload()
        self.assertEqual(event.starts_on, later)
        self.assertEqual(frappe.db.get_value("DN Booking", booking, "active_version"), version)
        self.assertFalse(frappe.db.exists("DN Booking Outbox", {"booking": asset_booking, "event": "Location Closed"}))

    def test_EXT_05_unlinked_event_project_and_asset_can_use_native_operations(self):
        event = make_event(self.start, self.end)
        hour = timedelta(hours=1)
        later = event.starts_on + hour
        move_native_event(event, hour)
        self.assertEqual(frappe.db.get_value("Event", event.name, "starts_on"), later)
        frappe.delete_doc("Event", event.name)
        project, _ = make_project(self.location.company)
        renamed = code("Project")
        project.project_name = renamed
        project.save()
        self.assertEqual(frappe.db.get_value("Project", project.name, "project_name"), renamed)
        self.assertFalse(frappe.db.exists("DN Booking", {"project": project.name}))
        asset = self.native_asset()
        self.native_repair(asset.name)
        self.assertEqual(frappe.db.get_value("Asset", asset.name, "status"), "Out of Order")
        self.assertFalse(frappe.db.exists("DN Resource", {"asset": asset.name}))
