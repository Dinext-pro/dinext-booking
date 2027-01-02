"""Scoped utilization and operating records."""

from collections import Counter, defaultdict
from datetime import datetime, time, timedelta

import frappe
from dinext_booking.i18n import _
from frappe.utils import get_system_timezone, getdate

from .access import Access
from .availability import query
from .catalog import capabilities, viewable_resources, visible_resources
from .core import as_local, from_input, iso, json_value, now, tz
from .policies import WEEKDAYS, effective, location_timezone, locations, seconds_in_day


def merge_seconds(intervals):
    if not intervals:
        return 0
    first, last = sorted(intervals)[0]
    seconds = 0
    for start, end in sorted(intervals)[1:]:
        if start <= last:
            last = max(last, end)
        else:
            seconds += (last - first).total_seconds()
            first, last = start, end
    return seconds + (last - first).total_seconds()


def _intersection(a, b, c, d):
    left, right = max(a, c), min(b, d)
    return (left, right) if left < right else None


def _subtract(windows, blocked):
    for first, last in sorted(blocked):
        residual = []
        for start, end in windows:
            if end <= first or last <= start:
                residual.append((start, end))
            else:
                if start < first:
                    residual.append((start, first))
                if end > last:
                    residual.append((last, end))
        windows = residual
    return windows


def _days(location, from_date, to_date):
    zone = location_timezone(location)
    span = (getdate(to_date) - getdate(from_date)).days + 1
    if not 1 <= span <= 93:
        frappe.throw(_("Choose a report period of up to 93 days."))
    return [getdate(from_date) + timedelta(days=i) for i in range(span)], zone


def _bounds(days, timezone):
    return (from_input(datetime.combine(days[0], time()), timezone),
            from_input(datetime.combine(days[-1] + timedelta(days=1), time()), timezone))


def booking_analytics(scope, group_by, from_date=None, to_date=None):
    """Count positions in active versions or enabled resources the viewer can report on."""
    days, zone = None, None
    if group_by != "Resource Type":
        end = getdate(to_date) if to_date else as_local(now(), location_timezone(None)).date()
        start = getdate(from_date) if from_date else end - timedelta(days=13)
        days, zone = _days(None, start, end)

    enabled = frappe.get_all("DN Resource", filters={"enabled": 1},
                             fields=["name", "booking_location", "resource_type"])
    visible = viewable_resources(scope, enabled)
    permitted = scope.permitted_resources("View Reports", visible)
    resources = {resource.name: resource for resource in visible if resource.name in permitted}
    if not resources:
        return {}

    if group_by == "Resource Type":
        return Counter(resource.resource_type for resource in resources.values())

    start, end = _bounds(days, zone)
    item, booking = frappe.qb.DocType("DN Booking Item"), frappe.qb.DocType("DN Booking")
    items = (
        frappe.qb.from_(item)
        .join(booking).on((item.booking == booking.name) & (item.version == booking.active_version))
        .select(item.resource, item.booking_location, item.starts_at, item.status)
        .where(item.resource.isin(tuple(resources)) & (item.starts_at >= start) & (item.starts_at < end))
        .run(as_dict=True)
    )
    counts = Counter(dict.fromkeys(days, 0)) if group_by == "Day" else Counter()
    moved = {}
    for position in items:
        resource = resources[position.resource]
        if position.booking_location != resource.booking_location:
            key = (resource.name, position.booking_location)
            if key not in moved:
                moved[key] = all(scope.can(action, position.booking_location, resource)
                                 for action in ("View", "View Reports"))
            if not moved[key]:
                continue
        if group_by == "Day":
            counts[as_local(position.starts_at, zone).date()] += 1
        elif group_by == "Status":
            counts[position.status] += 1
        else:
            counts[position.booking_location] += 1
    return counts


def utilization(scope, location, from_date, to_date, resource_type=None):
    scope.require("View Reports", location)
    days, _ = _days(location, from_date, to_date)
    resources = [r for r in visible_resources(scope, location, resource_type)
                 if scope.can("View Reports", r.booking_location, r)]
    if not resources:
        return []
    places = {r.booking_location for r in resources}
    ancestors = {place: {profile.name for profile in locations(place)} for place in places}
    bounds = [_bounds(days, location_timezone(place)) for place in places]
    start, end = min(a for a, _ in bounds), max(b for _, b in bounds)
    by_resource = defaultdict(list)
    ids = [r.name for r in resources]
    for item in query("DN Booking Item", "resource", ids, where=lambda t: (
        (t.starts_at < end) & (t.ends_at > start) & t.status.notin(("Cancelled", "Held"))
    )):
        by_resource[item.resource].append(item)
    closures = query("DN Closure", "booking_location", set().union(*ancestors.values()), where=lambda t: (
        (t.enabled == 1) & (t.starts_at < end) & (t.ends_at > start)
    ))
    data = []
    for resource in resources:
        policy = effective(resource)
        zone = policy["timezone"]
        holidays = set()
        if policy["holiday_list"] and not policy["allow_holidays"]:
            holidays = set(frappe.get_all("Holiday", filters={"parent": policy["holiday_list"],
                           "holiday_date": ("between", [days[0], days[-1]])}, pluck="holiday_date"))
        windows = []
        for day in days:
            if day in holidays:
                continue
            if not policy["hours"]:
                slots = [(0, 86400)]
            else:
                slots = [(seconds_in_day(a), seconds_in_day(b)) for d, a, b in policy["hours"]
                         if d == WEEKDAYS[day.weekday()]]
            zero = datetime.combine(day, time())
            windows.extend((from_input(zero + timedelta(seconds=a), zone),
                            from_input(zero + timedelta(seconds=b), zone)) for a, b in slots)
        closed = [(r.starts_at, r.ends_at) for r in closures if r.booking_location in ancestors[resource.booking_location]
                  and (not r.resource or r.resource == resource.name)]
        windows = _subtract(windows, closed)
        planned, recorded = [], []
        no_show = checked = 0
        for item in by_resource[resource.name]:
            if item.status == "No Show":
                no_show += 1
            checkin = json_value(item.policy_snapshot, expected=dict)["requires_check_in"]
            checked += int(bool(checkin and item.starts_at < now()))
            for a, b in windows:
                if interval := _intersection(a, b, item.starts_at, item.ends_at):
                    planned.append(interval)
                if item.checked_in_at and (finish := min(item.completed_at or now(), item.ends_at)) > item.checked_in_at:
                    if interval := _intersection(a, b, item.checked_in_at, finish):
                        recorded.append(interval)
        capacity = merge_seconds(windows) / 60
        booked = merge_seconds(planned) / 60
        used = merge_seconds(recorded) / 60
        data.append({
            "resource": resource.name, "label": resource.display_name, "capacity": capacity, "planned": booked,
            "recorded": used, "planned_percent": round(booked / capacity * 100, 2) if capacity else None,
            "recorded_percent": round(used / capacity * 100, 2) if capacity else None, "no_shows": no_show,
            "check_in_count": checked,
        })
    return data


RESOURCE_REPORTS = {"queue", "assignments", "closures", "incidents"}


def report_operations(kind):
    if kind == "usage":
        return ("View Reports",)
    if kind in RESOURCE_REPORTS:
        return ("View Reports", "Manage Resources")
    return ("View Reports", "Operate" if kind == "equipment" else "Manage Bookings")


def can_open_report(scope, location, kind):
    return (kind not in RESOURCE_REPORTS or scope.can("View", location)) and any(
        scope.can(operation, location) for operation in report_operations(kind)
    )


def operations(scope, location, from_date, to_date, kind=None):
    if not can_open_report(scope, location, kind):
        frappe.throw(_("You do not have access to this operation or location."), frappe.PermissionError)
    days, zone = _days(location, from_date, to_date)
    start, end = _bounds(days, zone)
    terms = report_operations(kind)
    if kind in RESOURCE_REPORTS:
        existing = frappe.get_all("DN Resource", filters={"booking_location": location},
                                  fields=["name", "display_name", "resource_type", "booking_location"])
        term = "View Reports" if scope.can("View Reports", location) else "Manage Resources"
        resources = {r.name: r for r in existing if scope.can("View", location, r) and scope.can(term, location, r)}
        return resource_operations(kind, location, zone, start, end, resources)
    resources = {r.name: r for r in visible_resources(scope, location) if any(
        scope.can(term, r.booking_location, r) for term in terms
    )}
    status = {
        "equipment": ("Confirmed", "Issued", "Overdue"),
        "arrivals": ("Confirmed", "Checked In"), "no-show": ("No Show",),
        "approvals": ("Held",),
    }.get(kind)
    data = query("DN Booking Item", "resource", resources.keys(), where=lambda t: (
        (t.starts_at < end) & ((t.ends_at > start) | t.status.isin(("Issued", "Overdue")))
        & (t.status.isin(status) if status else t.status.isnotnull())
    ))
    result, zones = [], {location: zone}
    for item in data:
        r = resources[item.resource]
        beneficiary = item.beneficiary
        term = terms[-1]
        if kind == "equipment" and not json_value(item.policy_snapshot).get("handover"):
            continue
        can_act = scope.can(term, r.booking_location, r)
        if item.booking_location != r.booking_location and not (
            scope.can("View", item.booking_location, r) and any(
                scope.can(action, item.booking_location, r) for action in terms
            )
        ):
            continue
        actions = []
        if kind == "equipment" and can_act:
            flags = capabilities(r.resource_type)
            current, holder = frappe.get_cached_value("DN Resource", r.name, ["current_location", "current_holder"])
            current = current or r.pickup_location or r.booking_location
            can_handle = current == r.booking_location or scope.can("Operate", current)
            if item.status == "Confirmed" and can_handle and "Handover" in flags:
                actions.append("issue")
            if item.status in ("Issued", "Overdue"):
                beneficiary = holder or beneficiary
                if can_handle:
                    actions.extend(("return", "damage"))
                    if "Transfer" in flags:
                        actions.append("transfer")
                if "Relocation" in flags:
                    actions.append("move")
        if item.booking_location not in zones:
            zones[item.booking_location] = location_timezone(
                item.booking_location, ancestors=scope.ancestors(item.booking_location)
            )
        result.append({"booking": item.booking, "item": item.name, "resource": r.name, "label": r.display_name,
                       "starts_at": iso(item.starts_at), "ends_at": iso(item.ends_at), "status": item.status,
                       "beneficiary": frappe.get_cached_value("User", beneficiary, "full_name")
                       if can_act else None, "actions": actions,
                       "timezone": zones[item.booking_location]})
    return sorted(result, key=lambda i: (i["starts_at"], i["resource"]))


def resource_operations(kind, location, zone, start, end, resources):
    """Project the selected location's configuration and exception records."""
    if kind == "assignments":
        rows = query("DN Assignment", "resource", resources, ["name", "resource", "valid_from", "valid_until"],
                     where=lambda t: (
            (t.enabled == 1) & (t.valid_from.isnull() | (t.valid_from < end))
            & (t.valid_until.isnull() | (t.valid_until > start))
        ))
        for row in rows:
            row.update(starts_at=row.valid_from, ends_at=row.valid_until, status="Assigned")
    elif kind == "incidents":
        # Creation is a Frappe timestamp in the site's time zone.
        system_zone = get_system_timezone()
        local_start, local_end = [as_local(point, system_zone).replace(tzinfo=None) for point in (start, end)]
        rows = query("DN Resource Incident", "resource", resources, ["name", "resource", "status", "creation"],
                     where=lambda t: (
            (t.creation >= local_start) & (t.creation < local_end)
        ))
        for row in rows:
            row.update(starts_at=from_input(row.creation.replace(tzinfo=tz(system_zone))), ends_at=None)
    elif kind == "closures":
        rows = query("DN Closure", "booking_location", [location], where=lambda t: (
            (t.enabled == 1) & (t.starts_at < end) & (t.ends_at > start)
        ))
        for row in rows:
            row.status = "Closed"
    else:
        rows = query("DN Waitlist Entry", "booking_location", [location], where=lambda t: (
            (t.starts_at < end) & (t.ends_at > start)
        ))
        for row in rows:
            row.resource = row.offered_resource or row.resource
    return [
        {"item": row.name, "resource": row.resource,
         "label": resources[row.resource].display_name if row.resource else location,
         "starts_at": iso(row.starts_at), "ends_at": iso(row.ends_at), "status": row.status,
         "timezone": zone}
        for row in sorted(rows, key=lambda row: (row.starts_at or datetime.min, row.name))
        if not row.resource or row.resource in resources
    ]
