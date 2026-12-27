"""Availability and occupancy queries shared by previews and writes."""

from collections import defaultdict
from datetime import timedelta

import frappe
from dinext_booking.i18n import _

from .access import Access
from .catalog import capabilities
from .core import fail, intersects, json_value, now, utc
from .policies import as_local, check_window, effective, locations

ACTIVE_STATES = ("Held", "Confirmed", "Checked In", "Issued", "Overdue")
CUSTODY = ("Issued", "Overdue")
BUFFER_STATES = ("Released", "Returned", "Completed")
TIMED_STATES = tuple(status for status in ACTIVE_STATES + BUFFER_STATES if status not in CUSTODY)
POSITION_FIELDS = ("name", "resource", "booking", "version", "beneficiary", "status", "hold_until",
                   "busy_from", "busy_until", "starts_at", "ends_at")
ASSET_UNAVAILABLE = {"In Maintenance", "Out of Order", "Sold", "Scrapped"}


def query(doctype, field_name, ids, fields=None, *, lock=False, where=None):
    if not ids:
        return []
    table = frappe.qb.DocType(doctype)
    command = frappe.qb.from_(table).select(*(table[f] for f in fields) if fields else ("*",))
    command = command.where(table[field_name].isin(tuple(ids)))
    if where:
        command = command.where(where(table))
    if lock:
        command = command.for_update()
    return command.run(as_dict=True)


class Occupancy:
    def __init__(self, resources, start, end, *, clock=None, lock=False, location_scope=None):
        self.clock = clock or now()
        self.resources = {r.name: r for r in resources}
        self.positions = defaultdict(list)
        self.assignments = defaultdict(list)
        self.releases = defaultdict(list)
        self.closures = defaultdict(list)
        self.offers = defaultdict(list)
        self.scope = location_scope or {
            place: locations(place) for place in {r.booking_location for r in resources}
        }
        keys = self.resources.keys()
        places = {l.name for layer in self.scope.values() for l in layer}
        timed = query("DN Booking Item", "resource", keys, POSITION_FIELDS, lock=lock, where=lambda t: (
            t.status.isin(TIMED_STATES) & (t.busy_from < end) & (t.busy_until > start)
        ))
        custody = query("DN Booking Item", "resource", keys, POSITION_FIELDS, lock=lock,
                        where=lambda t: t.status.isin(CUSTODY))
        for item in [*timed, *custody]:
            self.positions[item.resource].append(item)
        for closure in query("DN Closure", "booking_location", places, lock=lock, where=lambda t: (
            (t.enabled == 1) & (t.starts_at < end) & (t.ends_at > start)
        )):
            self.closures[closure.booking_location].append(closure)
        for assign in query("DN Assignment", "resource", keys, lock=lock, where=lambda t: (
            (t.enabled == 1) & (t.valid_from < end) & (t.valid_until.isnull() | (t.valid_until > start))
        )):
            self.assignments[assign.resource].append(assign)
        assign_keys = {a.name for rows in self.assignments.values() for a in rows}
        for release in query("DN Assignment Release", "assignment", assign_keys, lock=lock, where=lambda t: (
            (t.enabled == 1) & (t.starts_at < end) & (t.ends_at > start)
        )):
            self.releases[release.assignment].append(release)
        for offer in query("DN Waitlist Entry", "offered_resource", keys, lock=lock, where=lambda t: (
            (t.status == "Offered") & (t.offer_until > self.clock) & (t.busy_from < end) & (t.busy_until > start)
        )):
            self.offers[offer.offered_resource].append(offer)
        assets = {r.asset for r in resources if r.asset}
        self.assets = {
            a.name: a.status for a in query("Asset", "name", assets, ["name", "status"])
        }
        for repair in query("Asset Repair", "asset", assets, ["asset"], where=lambda t: (
            (t.repair_status == "Pending") & (t.docstatus < 2)
        )):
            self.assets[repair.asset] = "In Maintenance"

    def active_positions(self, name, start, end, *, ignore_versions=()):
        for item in self.positions[name]:
            if item.version in ignore_versions:
                continue
            if item.status == "Held" and (not item.hold_until or item.hold_until <= self.clock):
                continue
            if item.status in CUSTODY and item.busy_until <= self.clock:
                if end > self.clock:
                    yield item
                continue
            if intersects(item.busy_from, item.busy_until, start, end):
                yield item

    def closed(self, resource, start, end):
        return any(
            (not closure.resource or closure.resource == resource.name)
            and intersects(closure.starts_at, closure.ends_at, start, end)
            for profile in self.scope.get(resource.booking_location, ())
            for closure in self.closures[profile.name]
        )

    def assigned(self, resource, user, start, end):
        for rule in self.assignments[resource.name]:
            if rule.beneficiary == user.user or rule.user_group in user.subjects["User Group"]:
                continue
            first = max(start, rule.valid_from)
            last = min(end, rule.valid_until) if rule.valid_until else end
            if first < last and not covered(first, last, self.releases[rule.name]):
                return True
        return False

    def reason(self, resource, user, start, end, *, ignore_versions=(), ignore_offer=None):
        if not resource.enabled or resource.operational_status != "Active" or not self.scope.get(resource.booking_location):
            return "UNAVAILABLE"
        if any(not profile.enabled for profile in self.scope[resource.booking_location]):
            return "UNAVAILABLE"
        if resource.asset and self.assets.get(resource.asset, "Out of Order") in ASSET_UNAVAILABLE:
            return "UNAVAILABLE"
        if self.closed(resource, start, end):
            return "CLOSED"
        if self.assigned(resource, user, start, end):
            return "ASSIGNED"
        if any(o.name != ignore_offer and intersects(o.busy_from, o.busy_until, start, end)
               for o in self.offers[resource.name]):
            return "OFFERED"
        found = list(self.active_positions(resource.name, start, end, ignore_versions=ignore_versions))
        if found:
            return "HELD" if all(x.status == "Held" for x in found) else "BUSY"
        return None


def covered(start, end, releases):
    for record in sorted(releases, key=lambda r: r.starts_at):
        if record.starts_at <= start < record.ends_at:
            start = record.ends_at
        if start >= end:
            return True
    return False


def snapshot(resource, entry, organizer, *, recipient=None, policy=None):
    if recipient is None:
        if not frappe.db.exists("User", {"name": entry["beneficiary"], "enabled": 1}):
            frappe.throw(_("The booking recipient is unavailable."))
        recipient = organizer if organizer.user == entry["beneficiary"] else Access(entry["beneficiary"])
    scope = organizer.ancestors(resource.booking_location)
    organizer.require("View", resource.booking_location, resource, ancestors=scope)
    organizer.require("Book" if organizer.user == recipient.user else "Book for Others",
                      resource.booking_location, resource, ancestors=scope)
    recipient.require("View", resource.booking_location, resource, ancestors=scope)
    recipient.require("Book", resource.booking_location, resource, ancestors=scope)
    category = frappe.get_cached_doc("DN Resource Type", resource.resource_type)
    if not category.enabled:
        fail("UNAVAILABLE", _("Resource {0} is unavailable."), resource.display_name)
    flags = capabilities(resource.resource_type)
    policy = effective(resource) if policy is None else policy.copy()
    if organizer.user != recipient.user and ("Group Booking" not in flags or not policy["allow_group"]):
        fail("GROUP_NOT_ALLOWED", _("This resource does not allow booking for others."))
    if entry.get("destination"):
        dest = frappe.get_doc("DN Resource", entry["destination"])
        if "Relocation" not in flags:
            fail("DESTINATION", _("This resource cannot be delivered to another place."))
        organizer.require("View", dest.booking_location, dest)
        recipient.require("View", dest.booking_location, dest)
        if frappe.get_cached_value("DN Booking Location", resource.booking_location, "company") != (
            frappe.get_cached_value("DN Booking Location", dest.booking_location, "company")
        ):
            fail("DESTINATION", _("Choose a destination in the same company."))
    policy["requires_check_in"] = bool(policy["requires_check_in"] and "Check In" in flags)
    policy["requires_qr"] = bool(policy["requires_qr"] and "QR" in flags and policy["requires_check_in"])
    policy["handover"] = "Handover" in flags
    policy["waitlist_enabled"] = bool(policy["waitlist_enabled"] and "Waitlist" in flags)
    return recipient, policy, flags


def conflict_check(occupancy, resource, recipient, start, end, *, ignore_versions=(), ignore_offer=None):
    reason = occupancy.reason(resource, recipient, start, end, ignore_versions=ignore_versions, ignore_offer=ignore_offer)
    if reason:
        fail(reason, _("Resource {0} is no longer available for the selected period."), resource.display_name)


def item_conflicts(a, b):
    return intersects(a["busy_from"], a["busy_until"], b["busy_from"], b["busy_until"])


def quota_check(planned, *, ignore_versions=(), clock=None):
    clock = clock or now()
    limits = ("max_active", "no_parallel_key", "max_minutes_day", "max_minutes_week")
    keys = {doc["beneficiary"] for doc in planned if any(doc["policy_snapshot"][limit] for limit in limits)}
    if not keys:
        return
    rows = defaultdict(list)
    for item in query("DN Booking Item", "beneficiary", keys, lock=True, where=lambda t: (
        t.status.isin(ACTIVE_STATES) & (
            t.status.isin(CUSTODY) | ((t.busy_until > clock) & (t.status != "Held"))
            | ((t.status == "Held") & (t.hold_until > clock))
        )
    )):
        if item.version not in ignore_versions:
            item.policy_snapshot = json_value(item.policy_snapshot, expected=dict)
            rows[item.beneficiary].append(item)
    for entry in planned:
        if entry["beneficiary"] not in keys:
            continue
        others = rows[entry["beneficiary"]]
        policy = entry["policy_snapshot"]
        if policy["max_active"]:
            allocations = {line.get("extends_item") or line.get("name") or id(line) for line in others}
            if len(allocations) >= policy["max_active"]:
                fail("ACTIVE_LIMIT", _("The recipient's active booking limit has been reached."))
        key = policy["no_parallel_key"]
        if key and any(key == item["policy_snapshot"].get("no_parallel_key") and item_conflicts(item, entry)
                       for item in others):
            fail("PARALLEL_LIMIT", _("The recipient already has a booking of this category at that time."))
        for days, limit in ((1, policy["max_minutes_day"]), (7, policy["max_minutes_week"])):
            if not limit:
                continue
            local = as_local(entry["starts_at"], policy["timezone"])
            midnight = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(
                days=local.weekday() if days == 7 else 0
            )
            left, right = utc(midnight), utc(midnight + timedelta(days=days))
            total = sum(
                max(0, (min(right, item["ends_at"]) - max(left, item["starts_at"])).total_seconds())
                for item in [*others, entry]
            )
            if total > limit * 60:
                fail("PERIOD_LIMIT", _("The recipient's booking time limit has been reached."))
        others.append(entry)
