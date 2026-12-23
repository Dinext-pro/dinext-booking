"""Offers reserve a resource through the same availability read model."""

from datetime import timedelta

import frappe
from dinext_booking.i18n import _

from . import availability as av
from .access import Access
from .catalog import capabilities, visible_resources
from .core import Conflict, as_local, change, fail, from_input, insert, iso, now, row, settings
from .notifications import notify
from .policies import check_window, effective, location_timezone
from .reservations import apply, normalized


def join(user, location, start, end, resource=None, resource_type=None):
    scope = Access(user)
    zone = location_timezone(location)
    start, end = from_input(start, zone), from_input(end, zone)
    if start >= end or start <= now():
        fail("INVALID_INTERVAL", _("Choose a valid future period."))
    if resource:
        candidate = frappe.get_doc("DN Resource", resource)
        if candidate.booking_location != location:
            frappe.throw(_("Select a resource in the selected location."))
        scope.require("View", location, candidate)
        scope.require("Book", location, candidate)
        candidates = [candidate]
    else:
        scope.require("View", location)
        candidates = visible_resources(scope, location, resource_type)
    if not candidates or not any("Waitlist" in capabilities(r.resource_type) and scope.can("Book", r.booking_location, r)
                                 and effective(r)["waitlist_enabled"] for r in candidates):
        fail("WAITLIST_DISABLED", _("A waiting list is not available for this selection."))
    match = frappe.get_all("DN Waitlist Entry", filters={
        "beneficiary": user, "booking_location": location, "starts_at": start, "ends_at": end,
        "status": ("in", ["Waiting", "Offered"]),
    }, fields=["name", "resource", "resource_type"])
    existing = next((m.name for m in match if (m.resource or None) == resource and
                     (m.resource_type or None) == resource_type), None)
    if existing:
        return {"entry": existing}
    entry = insert("DN Waitlist Entry", beneficiary=user, booking_location=location, resource=resource,
                   resource_type=resource_type, starts_at=start, ends_at=end, status="Waiting")
    return {"entry": entry.name}


def respond(user, entry, accept):
    pointer = frappe.db.get_value("DN Waitlist Entry", entry, ["offered_resource", "beneficiary"], as_dict=True)
    if not pointer or pointer.beneficiary != user:
        frappe.throw(_("The waiting list entry is unavailable."), frappe.PermissionError)
    if pointer.offered_resource:
        row("DN Resource", pointer.offered_resource)
    document = row("DN Waitlist Entry", entry)
    if document.status not in ("Waiting", "Offered"):
        return {"entry": entry, "status": document.status, "booking": document.booking}
    if not accept:
        change("DN Waitlist Entry", entry, status="Declined")
        return {"entry": entry, "status": "Declined"}
    if document.status != "Offered" or not document.offer_until or document.offer_until <= now():
        fail("OFFER_EXPIRED", _("This waiting list offer has expired."))
    data = normalized({"starts_at": iso(document.offered_start or document.starts_at), "ends_at": iso(document.ends_at),
                       "timezone": location_timezone(document.booking_location),
                       "items": [{"resource": document.offered_resource}]}, user)
    result = apply(user, [data], offer=entry)
    change("DN Waitlist Entry", entry, status="Accepted", booking=result["bookings"][0])
    return {"entry": entry, "status": "Accepted", "booking": result["bookings"][0]}


def _offer_start(entry, policy, clock):
    if entry.starts_at > clock:
        return entry.starts_at
    candidate = clock + timedelta(minutes=policy["offer_minutes"])
    if candidate.second or candidate.microsecond:
        candidate = candidate.replace(second=0, microsecond=0) + timedelta(minutes=1)
    while candidate < entry.ends_at:
        local = as_local(candidate, policy["timezone"])
        if (local.hour * 60 + local.minute) % policy["step_minutes"] == 0:
            return candidate
        candidate += timedelta(minutes=1)
    return None


def process():
    if not settings().enabled:
        return
    clock = now()
    for name in frappe.get_all("DN Waitlist Entry", filters={"status": "Offered", "offer_until": ("<=", clock)},
                               pluck="name", limit=settings().scheduler_batch):
        entry = row("DN Waitlist Entry", name)
        if entry.status == "Offered" and entry.offer_until <= clock:
            change("DN Waitlist Entry", name, status="Expired")
    waiting = frappe.get_all("DN Waitlist Entry", filters={"status": "Waiting"}, fields=[
        "name", "beneficiary", "booking_location", "resource", "resource_type", "starts_at", "ends_at",
    ], limit=settings().scheduler_batch, order_by="creation asc, name asc")
    for entry in waiting:
        if entry.ends_at <= clock:
            if row("DN Waitlist Entry", entry.name).status == "Waiting":
                change("DN Waitlist Entry", entry.name, status="Expired")
            continue
        scope = Access(entry.beneficiary)
        if not frappe.db.get_value("User", entry.beneficiary, "enabled"):
            change("DN Waitlist Entry", entry.name, status="Cancelled")
            continue
        candidates = visible_resources(scope, entry.booking_location, entry.resource_type)
        for candidate in candidates:
            if entry.resource and candidate.name != entry.resource:
                continue
            if not scope.can("Book", candidate.booking_location, candidate) or (
                "Waitlist" not in capabilities(candidate.resource_type)
            ):
                continue
            resource = row("DN Resource", candidate.name)
            entry_current = row("DN Waitlist Entry", entry.name)
            if entry_current.status != "Waiting":
                break
            policy = effective(resource)
            if not policy["waitlist_enabled"]:
                continue
            starts_at = _offer_start(entry, policy, clock)
            if not starts_at:
                continue
            try:
                check_window(starts_at, entry.ends_at, policy, clock=clock, validate_metadata=False)
            except Conflict:
                frappe.local.response.pop("booking_error", None)
                continue
            start = starts_at - timedelta(minutes=policy["buffer_before"])
            end = entry.ends_at + timedelta(minutes=policy["buffer_after"])
            oc = av.Occupancy([resource], start, end, clock=clock, lock=True)
            if oc.reason(resource, scope, start, end):
                continue
            change("DN Waitlist Entry", entry.name, status="Offered", offered_resource=resource.name,
                   offered_start=starts_at, busy_from=start, busy_until=end,
                   offer_until=min(starts_at, clock + timedelta(minutes=policy["offer_minutes"])))
            notify([entry.beneficiary], "Waitlist Offer", entry.name)
            break
