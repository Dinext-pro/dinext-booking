from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_booking.notifications import _send


class TestBookingEmailLocalization(FrappeTestCase):
    def setUp(self):
        frappe.db.savepoint("booking_email_localization")
        self.addCleanup(lambda: frappe.db.rollback(save_point="booking_email_localization"))
        self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)

    def test_registered_email_uses_recipient_language_and_custom_template(self):
        frappe.db.set_single_value("System Settings", "language", "ru")
        template = frappe.get_doc(
            doctype="Email Template",
            name="Booking localization " + frappe.generate_hash(length=10),
            subject='{{ _("Booking update") }}',
            response_html='<p>Custom copy</p><p>{{ message|e }}</p>',
            use_html=1,
        ).insert(ignore_permissions=True)
        for language, title, message in [
            ("en", "Booking update", "Your booking was confirmed."),
            ("ru", "Изменение брони", "Ваша бронь подтверждена."),
            (None, "Изменение брони", "Ваша бронь подтверждена."),
        ]:
            with self.subTest(language=language):
                user = frappe.get_doc(
                    doctype="User", email=f"booking-mail-{frappe.generate_hash(length=10)}@example.invalid",
                    first_name="Booking Mail", language=language, send_welcome_email=0,
                ).insert(ignore_permissions=True)
                if language is None:
                    frappe.db.set_value("User", user.name, "language", None)
                frappe.local.lang = "ru" if language == "en" else "en"
                delivery = frappe._dict(
                    name="booking-mail-delivery", recipient=user.name, channel="Email", event="Confirmed",
                )
                with patch.object(frappe, "sendmail") as send:
                    _send(delivery)
                    self.assertEqual(send.call_args.kwargs["recipients"], [user.name])
                    self.assertEqual(send.call_args.kwargs["subject"], title)
                    self.assertEqual(send.call_args.kwargs["message"], message)
                    delivery.payload = frappe.as_json({"template": template.name})
                    _send(delivery)
                    self.assertEqual(send.call_args.kwargs["subject"], title)
                    self.assertEqual(send.call_args.kwargs["message"], f"<p>Custom copy</p><p>{message}</p>")
