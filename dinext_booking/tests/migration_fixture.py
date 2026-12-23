"""Synthetic persistence check used by the bench dedicated to CI."""
import frappe
from dinext_booking import reservations
from dinext_booking.access import Access
from dinext_booking.core import digest, insert
from dinext_booking.maps.service import get_background, published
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
    scope = Access(fixture["portal"])
    return {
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
    doc, items, _ = reservations.require_booking(scope.user, reference["booking"])
    assert doc.status == "Confirmed"
    assert [item.resource for item in items] == [reference["resource"]]
    assert '"max_minutes":123' in items[0].policy_snapshot
    return "Confirmed booking, scoped access, custom policy and private map preserved."
