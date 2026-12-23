import math
from datetime import timedelta

import frappe
from dinext_booking.i18n import _

from dinext_booking import availability as av
from dinext_booking.access import Access
from dinext_booking.catalog import capabilities, project_resource, visible_resources
from dinext_booking.core import actor, fail, from_input, iso, json_value
from dinext_booking.policies import check_window, effective_many, location_timezone


@frappe.whitelist(methods=["GET"])
def get(location: str, starts_at: str, ends_at: str, resource_type: str | None = None):
    scope = Access(actor())
    zone = location_timezone(location, ancestors=scope.ancestors(location))
    start, end = from_input(starts_at, zone), from_input(ends_at, zone)
    if not start < end or end - start > timedelta(days=31):
        fail("INVALID_INTERVAL", _("Choose a valid availability period of up to 31 days."))
    resources = visible_resources(scope, location, resource_type)
    location_scopes = {place: scope.ancestors(place) for place in {r.booking_location for r in resources}}
    policies = effective_many(resources, location_scopes)
    before = max((p["buffer_before"] for p in policies.values()), default=0)
    after = max((p["buffer_after"] for p in policies.values()), default=0)
    occupancy = av.Occupancy(resources, start - timedelta(minutes=before), end + timedelta(minutes=after),
                            location_scope=location_scopes)
    holiday_cache, window_reasons = {}, {}
    result = []
    for r in resources:
        policy = policies[r.name]
        left, right = start - timedelta(minutes=policy["buffer_before"]), end + timedelta(minutes=policy["buffer_after"])
        reason = occupancy.reason(r, scope, left, right)
        position = list(occupancy.active_positions(r.name, left, right))
        if not reason:
            key = id(policy)
            if key not in window_reasons:
                messages = frappe.local.message_log[:]
                try:
                    check_window(start, end, policy, validate_metadata=False, clock=occupancy.clock,
                                 holiday_cache=holiday_cache)
                except frappe.ValidationError as error:
                    window_reasons[key] = getattr(error, "code", "UNAVAILABLE")
                    frappe.local.response.pop("booking_error", None)
                    frappe.local.message_log[:] = messages
                else:
                    window_reasons[key] = None
            reason = window_reasons[key]
        status = ("mine" if any(p.beneficiary == scope.user and p.status != "Held" for p in position) else
                  "partial" if reason == "BUSY" and position and all(
                      p.busy_from > left or p.busy_until < right for p in position
                  ) else {"BUSY": "busy", "HELD": "held", "OFFERED": "held", "ASSIGNED": "assigned",
                          None: "free"}.get(reason, "unavailable"))
        data = {**project_resource(r, scope), "state": status, "reason": reason}
        if scope.names_visible(r):
            data["occupants"] = [frappe.db.get_value("User", who, "full_name") for who in sorted({
                p.beneficiary for p in position if p.status in ("Confirmed", "Checked In") and scope.same_occupant_scope(r, p.beneficiary)
            })]
        result.append(data)
    return {"timezone": zone, "starts_at": iso(start), "ends_at": iso(end), "resources": result}


@frappe.whitelist(methods=["GET"])
def suggest(location: str, starts_at: str, ends_at: str, resource_type: str | None = None):
    data = get(location, starts_at, ends_at, resource_type)
    free = [r for r in data["resources"] if r["state"] == "free" and r["can_book"]][:12]
    if free:
        return {"resources": free, "interval": [data["starts_at"], data["ends_at"]]}
    start = from_input(data["starts_at"])
    end = from_input(data["ends_at"])
    for step in (30, 60, 90, 120, 180, 240):
        d = timedelta(minutes=step)
        data = get(location, iso(start + d), iso(end + d), resource_type)
        free = [r for r in data["resources"] if r["state"] == "free" and r["can_book"]][:12]
        if free:
            return {"resources": free, "interval": [data["starts_at"], data["ends_at"]]}
    return {"resources": [], "interval": None}


@frappe.whitelist(methods=["POST"])
def suggest_group(location: str, starts_at: str, ends_at: str, users, resource_type: str | None = None):
    from dinext_booking.maps.service import published
    scope = Access(actor())
    scope.require("Book for Others", location)
    users = json_value(users, expected=list)
    if not 0 < len(users) <= 100 or any(not isinstance(user, str) or not user for user in users):
        frappe.throw(_("Choose a valid set of distinct recipients."))
    if len(users) != len(set(users)):
        frappe.throw(_("Choose a valid set of distinct recipients."))
    dest = get(location, starts_at, ends_at, resource_type)
    ids = {r["id"] for r in dest["resources"] if r["state"] == "free"}
    resources = {r.name: r for r in visible_resources(scope, location, resource_type) if r.name in ids}
    plan = published(scope, location) or {}
    shapes = {r["resource"]: r for r in plan.get("objects", []) if r.get("resource")}
    group_resources = [doc for doc in resources.values() if "Group Booking" in capabilities(doc.resource_type)]
    location_scopes = {place: scope.ancestors(place) for place in {r.booking_location for r in resources.values()}}
    group_ok = {name for name, policy in effective_many(group_resources, location_scopes).items() if policy["allow_group"]}
    eligible = {}
    for member in users:
        if not frappe.db.get_value("User", member, "enabled"):
            return []
        other = Access(member)
        operation = "Book" if member == scope.user else "Book for Others"
        eligible[member] = [name for name, doc in resources.items() if (
            (member == scope.user or name in group_ok)
            and scope.can(operation, doc.booking_location, doc)
            and other.can("View", doc.booking_location, doc, ancestors=location_scopes[doc.booking_location])
            and other.can("Book", doc.booking_location, doc, ancestors=location_scopes[doc.booking_location])
        )]
        if not eligible[member]:
            return []
    anchor = min(users, key=lambda member: len(eligible[member]))
    origin = shapes.get(eligible[anchor][0], {})

    def distance(name):
        shape = shapes.get(name, {})
        return (not shape or shape.get("layer_key") != origin.get("layer_key"), math.hypot(
            (shape.get("x") or 0) - (origin.get("x") or 0), (shape.get("y") or 0) - (origin.get("y") or 0)
        ), name)

    for options in eligible.values():
        options.sort(key=distance)
    holders = {}

    def assign(member, searched):
        for name in eligible[member]:
            if name in searched:
                continue
            searched.add(name)
            if name not in holders or assign(holders[name], searched):
                holders[name] = member
                return True
        return False

    if any(not assign(member, set()) for member in sorted(users, key=lambda member: len(eligible[member]))):
        return []
    assignments = {member: name for name, member in holders.items()}
    return [{"resource": assignments[member], "beneficiary": member} for member in users]
