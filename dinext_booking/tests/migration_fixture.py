"""Synthetic persistence check used by the bench dedicated to CI."""
from datetime import timedelta
from unittest.mock import patch

import frappe
from dinext_booking import reservations
from dinext_booking.access import Access
from dinext_booking.api.v1 import bookings
from dinext_booking.core import digest, insert, iso, now
from dinext_booking.i18n import _
from dinext_booking.maps.service import get_background, published
from dinext_booking.tests.factories import code, make_policy, make_resource, request
from dinext_booking.tests.ui_test_helpers import _test_context, seed


def _background_digest(scope, plan):
    previous = frappe.local.response
    frappe.local.response = frappe._dict()
    try:
        get_background(scope, plan)
        return digest(frappe.local.response.filecontent.hex())
    finally:
        frappe.local.response = previous


def prepare_recovery():
    _test_context()
    fixture = seed()
    policy = insert("DN Booking Policy", display_name="CI recovery policy",
                    rules=[{"setting": "max_minutes", "mode": "Set", "value": "123"}])
    resource = frappe.get_doc("DN Resource", fixture["resource"])
    resource.policy = policy.name
    resource.save(ignore_permissions=True)
    frappe.set_user(fixture["portal"])
    try:
        booking = reservations.create({
            "timezone": "UTC", "starts_at": fixture["starts_at"], "ends_at": fixture["ends_at"],
            "items": [{"resource": resource.name}],
        }, "booking-ci-recovery")["bookings"][0]
    finally:
        frappe.set_user("Administrator")
    live = make_resource(fixture["location"], policy=make_policy(requires_check_in=True, allow_cross_day=True).name)
    clock = now()
    start = clock.replace(minute=clock.minute // 15 * 15, second=0, microsecond=0)
    original_end = start + timedelta(hours=2)
    extended_end = original_end + timedelta(minutes=30)
    frappe.set_user(fixture["portal"])
    try:
        with patch("dinext_booking.reservations.now", return_value=start - timedelta(minutes=15)):
            active = bookings.create(request(live.name, start=start, end=original_end),
                                     "booking-ci-recovery-active")["bookings"][0]
        item = bookings.get(active)["items"][0]["id"]
        with patch("dinext_booking.attendance.now", return_value=start):
            arrival = bookings.check_in(item, "booking-ci-recovery-arrival")
        bookings.extend(active, iso(extended_end), "booking-ci-recovery-extend")
    finally:
        frappe.set_user("Administrator")
    key, translated = code("Recovery translation"), "Настройка клиента сохранена"
    frappe.get_doc({"doctype": "Translation", "language": "ru", "source_text": key,
                    "translated_text": translated, "context": "Dinext Booking"}).insert(ignore_permissions=True)
    scope = Access(fixture["portal"])
    return {
        "active": active, "active_item": item, "active_end": iso(extended_end),
        "active_arrival": arrival["checked_in_at"], "translation": key, "translated": translated,
        "booking": booking, "policy": policy.name, "resource": resource.name,
        "location": fixture["location"], "user": fixture["portal"], "plan": fixture["published_plan"],
        "png_digest": _background_digest(scope, fixture["published_plan"]),
    }


def verify_recovery(reference):
    _test_context()
    scope = Access(reference["user"])
    assert frappe.db.get_value("User", scope.user, "user_type") == "Website User"
    assert scope.can("Book", reference["location"], frappe.get_doc("DN Resource", reference["resource"]))
    assert frappe.db.get_value("DN Resource", reference["resource"], "policy") == reference["policy"]
    plan = published(scope, reference["location"])
    assert plan["id"] == reference["plan"]
    assert {shape["resource"] for shape in plan["objects"]} == {reference["resource"]}
    assert _background_digest(scope, plan["id"]) == reference["png_digest"]
    doc, items, _is_manager = reservations.require_booking(scope.user, reference["booking"])
    assert doc.status == "Confirmed"
    assert [item.resource for item in items] == [reference["resource"]]
    assert '"max_minutes":123' in items[0].policy_snapshot
    active, positions, _is_manager = reservations.require_booking(scope.user, reference["active"])
    assert active.status == "In Use"
    assert len(positions) == 1
    assert positions[0].name == reference["active_item"]
    assert positions[0].status == "Checked In"
    assert iso(positions[0].checked_in_at) == reference["active_arrival"]
    assert iso(positions[0].ends_at) == reference["active_end"]
    assert _(reference["translation"], lang="ru") == reference["translated"]
    assert _(reference["translation"], lang="en") == reference["translation"]
    return "Confirmed and extended reservations, scoped access, client settings and private map preserved."
