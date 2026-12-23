from datetime import timedelta

import frappe
from dinext_booking.i18n import _

from .access import Access
from .availability import Occupancy, query
from .catalog import capabilities
from .core import change, fail, from_input, insert, iso, now, row
from .policies import location_timezone, locations


def assign(user, resource_name, start, end, beneficiary=None, group=None):
    resource = row("DN Resource", resource_name)
    Access(user).require("Manage Resources", resource.booking_location, resource)
    if "Assignment" not in capabilities(resource.resource_type):
        fail("ASSIGNMENT_DISABLED", _("This resource type does not support assignments."))
    if bool(beneficiary) == bool(group):
        frappe.throw(_("Assign the resource to one user or one group."))
    if beneficiary:
        Access(beneficiary).require("Book", resource.booking_location, resource)
    zone = location_timezone(resource.booking_location)
    start = from_input(start, zone)
    end = from_input(end, zone) if end else None
    if end and start >= end:
        fail("INVALID_INTERVAL", _("The end must be after the start."))
    bound = end or start + timedelta(days=36500)
    oc = Occupancy([resource], start, bound, lock=True)
    eligible = Access(beneficiary).subjects["User Group"] if beneficiary else set()
    if any(a.beneficiary != beneficiary or a.user_group != group for a in oc.assignments[resource.name]):
        fail("ASSIGNMENT_CONFLICT", _("There is already an assignment in the selected period."))
    if any(i.beneficiary != beneficiary and (not group or group not in Access(i.beneficiary).subjects["User Group"])
           for i in oc.active_positions(resource.name, start, bound)):
        fail("BOOKING_CONFLICT", _("Resolve existing reservations before assigning the resource."))
    result = insert("DN Assignment", resource=resource.name, beneficiary=beneficiary, user_group=group,
                    valid_from=start, valid_until=end, enabled=1)
    return {"assignment": result.name}


def release(user, assignment_name, start, end):
    existing = row("DN Assignment", assignment_name)
    resource = row("DN Resource", existing.resource)
    scope = Access(user)
    if existing.beneficiary != user and existing.user_group not in scope.subjects["User Group"]:
        scope.require("Manage Resources", resource.booking_location, resource)
    zone = location_timezone(resource.booking_location)
    start, end = from_input(start, zone), from_input(end, zone)
    if not existing.enabled or start >= end or start < existing.valid_from or (
        existing.valid_until and end > existing.valid_until
    ):
        fail("ASSIGNMENT_WINDOW", _("Choose a period within the active assignment."))
    document = insert("DN Assignment Release", assignment=existing.name, starts_at=start, ends_at=end, enabled=1)
    frappe.publish_realtime("dinext_booking_availability_changed", {}, after_commit=True)
    return {"release": document.name, "starts_at": iso(start), "ends_at": iso(end)}


def revoke_release(user, name):
    release_doc = row("DN Assignment Release", name)
    assignment = row("DN Assignment", release_doc.assignment)
    resource = row("DN Resource", assignment.resource)
    if assignment.beneficiary != user and assignment.user_group not in Access(user).subjects["User Group"]:
        Access(user).require("Manage Resources", resource.booking_location, resource)
    oc = Occupancy([resource], release_doc.starts_at, release_doc.ends_at, lock=True)
    if any(i.beneficiary != assignment.beneficiary and (
        not assignment.user_group or assignment.user_group not in Access(i.beneficiary).subjects["User Group"]
    ) for i in oc.active_positions(resource.name, release_doc.starts_at, release_doc.ends_at)):
        fail("BOOKING_CONFLICT", _("Resolve confirmed bookings before withdrawing this release."))
    change("DN Assignment Release", name, enabled=0)
    return {"release": name, "enabled": False}


def close_scope(user, location, resource_name, start, end, reason, emergency=False):
    from .notifications import notify
    from .core import lock_many

    scope = Access(user)
    if resource_name:
        resource = frappe.get_doc("DN Resource", resource_name)
        scope.require("Manage Resources", resource.booking_location, resource)
        location = resource.booking_location
        resources = [resource_name]
    else:
        scope.require("Manage Resources", location)
        resources = [r.name for r in frappe.get_all("DN Resource", fields=["name", "booking_location"])
                     if location in {p.name for p in locations(r.booking_location)}]
    zone = location_timezone(location)
    start, end = from_input(start, zone), from_input(end, zone)
    if start >= end:
        fail("INVALID_INTERVAL", _("The end must be after the start."))
    roster = list(lock_many("DN Resource", resources).values())
    occupancy = Occupancy(roster, start, end, lock=True)
    affected = {i.booking: i.beneficiary for r in roster for i in occupancy.active_positions(r.name, start, end)}
    if affected and not emergency:
        fail("BOOKING_CONFLICT", _("Resolve existing reservations or use an emergency closure."))
    closure = insert("DN Closure", resource=resource_name, booking_location=location,
                     starts_at=start, ends_at=end, reason=(reason or "")[:500], emergency=emergency, enabled=1)
    for booking, beneficiary in affected.items():
        notify([beneficiary, frappe.db.get_value("DN Booking", booking, "organizer")], "Location Closed", closure.name,
               booking=booking)
    frappe.publish_realtime("dinext_booking_availability_changed", {}, after_commit=True)
    return {"closure": closure.name, "affected_count": len(affected)}
