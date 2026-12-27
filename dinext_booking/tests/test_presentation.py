from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from dinext_booking.api.v1.availability import _avatar_image
from dinext_booking.attendance import available_actions
from dinext_booking.www.booking import desk_route


class TestBookingPresentation(TestCase):
    def test_desk_links_preserve_the_target_and_filter_redirect_arguments(self):
        for section in ("my", "favorites", "waitlist", "assignments", "equipment"):
            with self.subTest(section=section):
                url = desk_route(f"/booking/{section}", {"location": "Floor & 2", "redirect-to": "/other"})
                parsed = urlsplit(url)
                self.assertEqual(parsed.path, "/app/resource-booking")
                self.assertEqual(parse_qs(parsed.query), {"location": ["Floor & 2"], "view": [section]})
        for section in ("reservation", "resource"):
            url = desk_route(f"/booking/{section}/Code & A", {})
            self.assertEqual(parse_qs(urlsplit(url).query), {section: ["Code & A"]})
        self.assertEqual(desk_route("/booking", {}), "/app/resource-booking")

    def test_avatars_only_use_public_local_profile_images(self):
        for image in (None, "", "/private/files/name.jpg", "https://example.invalid/external.png",
                      "//external.test/file", "/files/%2e%2e/private/files/name.png", "/files/me.jpg?token=secret"):
            self.assertIsNone(_avatar_image(image))
        self.assertEqual(_avatar_image("/files/Иван%20И.jpg"), "/files/Иван%20И.jpg")

    def test_display_only_applicable_attendance_actions(self):
        start = datetime(2026, 1, 6, 12)
        rules = dict(early_minutes=15, late_minutes=10, requires_check_in=True, requires_qr=True,
                     allow_checkout=True, handover=False)
        item = SimpleNamespace(status="Confirmed", starts_at=start, ends_at=start+timedelta(hours=1),
                               policy_snapshot=rules)
        with patch("dinext_booking.attendance.now", return_value=start):
            self.assertFalse(available_actions(item)["can_check_in"])
            self.assertTrue(available_actions(item, qr=True)["can_check_in"])
            self.assertFalse(available_actions(item)["can_check_out"])
            item.status = "Checked In"
            self.assertTrue(available_actions(item)["can_check_out"])
            self.assertFalse(available_actions(item, qr=True)["can_check_in"])
            item.status = "Confirmed"
            rules.update(requires_check_in=False, requires_qr=False)
            self.assertTrue(available_actions(item)["can_check_out"])
            rules.update(handover=True)
            self.assertFalse(available_actions(item)["can_check_out"])
        rules.update(handover=False, requires_check_in=True)
        with patch("dinext_booking.attendance.now", return_value=start+timedelta(minutes=10)):
            self.assertFalse(available_actions(item)["can_check_in"])
        with patch("dinext_booking.attendance.now", return_value=start-timedelta(minutes=16)):
            self.assertFalse(available_actions(item)["can_check_in"])
