import frappe

from dinext_booking.availability import ASSET_UNAVAILABLE
from dinext_booking.core import now


def _flag(asset, key):
    if not asset or "dinext_booking" not in frappe.get_installed_apps():
        return
    resources = frappe.get_all("DN Resource", filters={"asset": asset, "enabled": 1}, pluck="name")
    if not resources:
        return
    from dinext_booking.notifications import notify
    items = frappe.get_all("DN Booking Item", filters={
        "resource": ("in", resources), "ends_at": (">", now()), "status": ("in", ["Confirmed", "Held"]),
    }, fields=["booking", "beneficiary"])
    for item in items:
        organizer = frappe.db.get_value("DN Booking", item.booking, "organizer")
        notify([organizer, item.beneficiary], "Location Closed", key, booking=item.booking)


def flag_conflicts(doc, method=None):
    if doc.status in ASSET_UNAVAILABLE and doc.has_value_changed("status"):
        _flag(doc.name, f"{doc.name}:{doc.modified}")


def flag_repair(doc, method=None):
    if doc.repair_status == "Pending" and doc.has_value_changed("repair_status"):
        _flag(doc.asset, f"{doc.name}:{doc.modified}")



@frappe.whitelist(methods=["GET"])
def asset_context(asset: str):
    from dinext_booking.access import Access
    from dinext_booking.core import actor

    user = actor()
    frappe.has_permission("Asset", "read", doc=asset, user=user, throw=True)
    name = frappe.db.get_value("DN Resource", {"asset":asset,"enabled":1}, "name")
    if not name:
        return None
    resource = frappe.get_doc("DN Resource",name)
    Access(user).require("View",resource.booking_location,resource)
    return {"resource":name,"location":resource.booking_location,"label":resource.display_name}
