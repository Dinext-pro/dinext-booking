"""One transaction for reservations, versions and resource allocations."""

from collections import defaultdict
from datetime import timedelta

import frappe
from dinext_booking.i18n import _

from . import availability as av
from .access import Access
from .catalog import capabilities, visible_resources
from .core import (
    Conflict, actor, change, command, fail, from_input, insert, iso, json_value, lock_many, now, row, settings,
    stable_json, utc,
)
from .policies import check_window, effective_many

MAX_INTERVALS_PER_COMMAND = 1000
TERMINAL = frozenset({"Returned", "Released", "No Show", "Cancelled", "Completed"})


def normalized(data, who):
    data = json_value(data, expected=dict)
    zone = data.get("timezone")
    start = from_input(data.get("starts_at"), zone)
    end = from_input(data.get("ends_at"), zone)
    items = data.get("items")
    if not isinstance(items, list) or not 0 < len(items) <= MAX_INTERVALS_PER_COMMAND:
        frappe.throw(_("Select at least one resource within the request limit."))
    out = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("resource"), str) or not item["resource"]:
            frappe.throw(_("Choose a valid resource."))
        beneficiary = item.get("beneficiary") or who
        if not isinstance(beneficiary, str) or not isinstance(item.get("destination") or "", str):
            frappe.throw(_("Choose a valid booking recipient and destination."))
        out.append({
            "resource": item["resource"],
            "beneficiary": beneficiary, "destination": item.get("destination") or None,
            "starts_at": from_input(item["starts_at"], zone) if item.get("starts_at") else start,
            "ends_at": from_input(item["ends_at"], zone) if item.get("ends_at") else end,
        })
    if start >= end or any(x["starts_at"] >= x["ends_at"] for x in out):
        fail("INVALID_INTERVAL", _("The end must be after the start."))
    count = data.get("participant_count") or 0
    if type(count) is not int or count < 0:
        frappe.throw(_("Enter a valid participant count."))
    return {"starts_at": start, "ends_at": end, "timezone": zone, "items": out,
            "purpose": str(data.get("purpose") or "")[:1000],
            "project": data.get("project") or None, "event": data.get("event") or None,
            "create_event": bool(data.get("create_event")), "subject": str(data.get("subject") or "")[:140],
            "participants": data.get("participants") or [], "participant_count": count}


def version_items(version, *, lock=False):
    return av.query("DN Booking Item", "version", [version], lock=lock) if version else []


def request_versions(request, *, lock=False):
    return av.query("DN Booking Version", "request", [request], lock=lock)


def check_actor_project(project, user):
    if not project:
        return
    if not settings().enable_projects or not frappe.has_permission("Project", "read", doc=project, user=user):
        frappe.throw(_("The selected project is unavailable."), frappe.PermissionError)


def _compatible(rows):
    """Enforce configured add-ons in the submitted bundle."""
    catalog = {r["resource_type"] for r in rows}
    rules = frappe.get_all("DN Resource Compatibility", filters={
        "enabled": 1, "primary_type": ("in", catalog),
    }, fields=[
        "primary_type", "add_on_type", "booking_location", "same_location", "min_items", "max_items",
        "preparation_minutes", "return_minutes",
    ])
    for primary in rows:
        applicable = [r for r in rules if r.primary_type == primary["resource_type"] and (
            not r.booking_location or r.booking_location == primary["booking_location"]
        )]
        if not applicable:
            continue
        for rule in applicable:
            added = [item for item in rows if item is not primary and item["resource_type"] == rule.add_on_type and (
                not rule.same_location or item["booking_location"] == primary["booking_location"]
            )]
            if len(added) < rule.min_items or rule.max_items and len(added) > rule.max_items:
                fail("COMPATIBILITY", _("The requested resource combination does not match its booking rules."))
            for item in added:
                item["busy_from"] = min(item["busy_from"], primary["starts_at"] - timedelta(minutes=rule.preparation_minutes))
                item["busy_until"] = max(item["busy_until"], primary["ends_at"] + timedelta(minutes=rule.return_minutes))


def ensure_distinct_intervals(items):
    by_resource = defaultdict(list)
    for item in items:
        for other in by_resource[item["resource"]]:
            if av.item_conflicts(item, other):
                fail("DUPLICATE_RESOURCE", _("A resource appears more than once at the same time in this request."))
        by_resource[item["resource"]].append(item)


def prepare(who, occurrences, *, ignore_versions=(), lock=True, offer=None, locked_resources=None):
    if not occurrences or sum(len(x["items"]) for x in occurrences) > MAX_INTERVALS_PER_COMMAND:
        frappe.throw(_("The request exceeds the supported size."))
    scope, clock = Access(who), now()
    entries = [entry for data in occurrences for entry in data["items"]]
    resource_names = {entry["resource"] for entry in entries}
    if locked_resources is not None:
        resources = {name: locked_resources[name] for name in resource_names}
    elif lock:
        resources = lock_many("DN Resource", resource_names)
    else:
        resources = {name: frappe.get_doc("DN Resource", name) for name in resource_names}
    recipient_ids = {entry["beneficiary"] for entry in entries}
    enabled = set(frappe.get_all("User", filters={"name": ("in", sorted(recipient_ids)), "enabled": 1}, pluck="name"))
    if recipient_ids - enabled:
        frappe.throw(_("The booking recipient is unavailable."))
    recipients = {user: scope if user == who else Access(user) for user in recipient_ids}
    location_scopes = {place: scope.ancestors(place) for place in {r.booking_location for r in resources.values()}}
    policies = effective_many(resources.values(), location_scopes)
    holiday_cache = {}
    all_rows, group_sets = [], []
    for data in occurrences:
        check_actor_project(data["project"], who)
        rows = []
        groups = set()
        for x in data["items"]:
            resource = resources[x["resource"]]
            _recipient, policy, flags = av.snapshot(resource, x, scope, recipient=recipients[x["beneficiary"]],
                                                    policy=policies[resource.name])
            if len(occurrences) > 1 and ("Recurrence" not in flags or not policy["allow_series"]):
                fail("SERIES_NOT_ALLOWED", _("This resource does not allow recurring bookings."))
            if data["participant_count"] and "Capacity" in flags and data["participant_count"] > resource.capacity:
                fail("CAPACITY", _("The selected resource cannot accommodate that many participants."))
            if policy["allow_series"] and policy["series_limit"] < len(occurrences):
                fail("SERIES_LIMIT", _("The series exceeds the maximum number of occurrences."))
            check_window(x["starts_at"], x["ends_at"], policy, clock=clock,
                         purpose=data["purpose"], project=data["project"], holiday_cache=holiday_cache)
            if policy["approval_required"]:
                if not policy["groups"]:
                    fail("APPROVAL_UNAVAILABLE", _("No approval group is configured for this resource."))
                groups.update(policy["groups"])
            rows.append({
                **x, "booking_location": resource.booking_location, "resource_type": resource.resource_type,
                "busy_from": x["starts_at"] - timedelta(minutes=policy["buffer_before"]),
                "busy_until": x["ends_at"] + timedelta(minutes=policy["buffer_after"]),
                "policy_snapshot": policy,
            })
        _compatible(rows)
        all_rows.extend(rows)
        group_sets.append(groups)
    ensure_distinct_intervals(all_rows)
    oc = av.Occupancy(list(resources.values()), min(x["busy_from"] for x in all_rows),
                      max(x["busy_until"] for x in all_rows), clock=clock, lock=lock,
                      location_scope=location_scopes)
    for item in all_rows:
        try:
            av.conflict_check(oc, resources[item["resource"]], recipients[item["beneficiary"]],
                              item["busy_from"], item["busy_until"], ignore_versions=ignore_versions, ignore_offer=offer)
        except Conflict as error:
            error.resource = item["resource"]
            raise
    if lock:
        av.quota_check(all_rows, ignore_versions=ignore_versions, clock=clock)
    return all_rows, group_sets


def apply(who, occurrences, *, series=None, bookings=None, offer=None):
    """Create or revise all of the submitted occurrences in a single transaction."""
    from . import approvals
    from .integrations import calendar

    current = [row("DN Booking", booking) for booking in bookings] if bookings else []
    superseded = [b.active_version for b in current if b.active_version]
    older_rows = [item for version in superseded for item in version_items(version)]
    if any(i.status in ("Issued", "Overdue", "Checked In") for i in older_rows):
        fail("IN_USE", _("Complete current use before moving this booking."))
    resources = lock_many("DN Resource", {i.resource for i in older_rows} |
                          {i["resource"] for data in occurrences for i in data["items"]})
    planned, groups = prepare(who, occurrences, ignore_versions=superseded, offer=offer, locked_resources=resources)
    groups = set().union(*groups)
    expiry = None
    if groups:
        approvals.ensure_candidates(groups, planned, who)
        expiry = min(min(x["starts_at"] for x in planned),
                     now() + timedelta(minutes=min(x["policy_snapshot"]["hold_minutes"] for x in planned)))
    state = "Pending Approval" if groups else "Approved"
    r = insert("DN Booking Request", organizer=who, operation="Reschedule" if bookings else "Create",
               status=state, hold_until=expiry, series=series, purpose=occurrences[0]["purpose"])
    offset, output = 0, []
    for index, data in enumerate(occurrences):
        b = current[index] if current else None
        if b and b.proposed_version:
            fail("PENDING_MOVE", _("Cancel the pending proposal before starting another move."))
        is_new = b is None
        if is_new:
            event_intent = {key: data[key] for key in ("create_event", "subject", "participants")}
            if (data["event"] or data["create_event"]) and not settings().enable_calendar:
                fail("CALENDAR_DISABLED", _("Calendar booking is disabled."))
            if data["event"]:
                event = calendar.validate_link(data["event"], who)
                if frappe.db.exists("DN Booking", {"event": data["event"]}):
                    fail("EVENT_LINKED", _("The event already has a booking."))
                event_intent["original_location"] = event.location
            b = insert("DN Booking", organizer=who, status=state, event=data["event"], series=series,
                       occurrence_key=f"{series}/{iso(data['starts_at'])}" if series else None, project=data["project"],
                       event_intent=stable_json(event_intent))
        draft = insert("DN Booking Version", booking=b.name, request=r.name,
                       version_number=(1 if is_new else frappe.db.count("DN Booking Version", {"booking": b.name}) + 1),
                       starts_at=data["starts_at"], ends_at=data["ends_at"], timezone=data["timezone"], purpose=data["purpose"],
                       participant_count=data["participant_count"])
        for info in planned[offset:offset + len(data["items"])]:
            values = {key: val for key, val in info.items() if key != "resource_type"}
            values["policy_snapshot"] = stable_json(values["policy_snapshot"])
            insert("DN Booking Item", version=draft.name, request=r.name, booking=b.name,
                   status="Held" if groups else "Confirmed", hold_until=expiry, **values)
        offset += len(data["items"])
        change("DN Booking", b.name, proposed_version=draft.name)
        if not groups:
            confirm_version(b.name, draft.name, who, already_confirmed=True)
        output.append(b.name)
    if groups:
        approvals.start_reviews(r.name, sorted(groups), expiry)
    return {"request": r.name, "bookings": output, "status": "Pending Approval" if groups else "Confirmed",
            "hold_until": iso(expiry)}


def log_booking(booking, action, who, *, resource=None, details=None):
    insert("DN Booking Log", booking=booking, resource=resource, actor=who, action=action,
           occurred_at=now(), details=stable_json(details or {}))


def confirm_version(booking, version, who, *, already_confirmed=False):
    from .integrations.calendar import sync_from_booking
    from .notifications import publish

    existing = row("DN Booking", booking)
    previous = existing.active_version
    if previous and previous != version:
        for item in version_items(previous, lock=True):
            if item.status not in TERMINAL:
                change("DN Booking Item", item.name, status="Cancelled", completed_at=now())
    if not already_confirmed:
        for item in version_items(version, lock=True):
            change("DN Booking Item", item.name, status="Confirmed", hold_until=None)
    change("DN Booking", booking, active_version=version, proposed_version=None, status="Confirmed")
    sync_from_booking(booking, version, who)
    log_booking(booking, "Rescheduled" if previous else "Confirmed", who)
    publish(booking, "Rescheduled" if previous else "Confirmed", version)


def finish_request(request_name, outcome, *, user=None):
    from . import approvals
    from .notifications import publish

    pointers = request_versions(request_name)
    bookings = lock_many("DN Booking", [version.booking for version in pointers])
    r = row("DN Booking Request", request_name)
    if r.status != "Pending Approval":
        return r.status
    clock = now()
    if r.hold_until and clock >= r.hold_until:
        outcome = "Expired"
    versions = request_versions(request_name, lock=True)
    allocations = [item for v in versions for item in version_items(v.name)]
    current = [item for booking in bookings.values() for item in version_items(booking.active_version)]
    lock_many("DN Resource", [item.resource for item in [*allocations, *current]])
    if outcome == "Approved" and r.operation == "Extend":
        from .extensions import approve

        approve(r.name, versions[0], clock, user or r.organizer)
    elif outcome == "Approved":
        for version in versions:
            booking = row("DN Booking", version.booking)
            for item in version_items(version.name, lock=True):
                resource = row("DN Resource", item.resource)
                organizer_scope = Access(booking.organizer)
                recipient_scope = Access(item.beneficiary)
                organizer_scope.require("View", resource.booking_location, resource)
                organizer_scope.require("Book" if item.beneficiary == booking.organizer else "Book for Others",
                                        resource.booking_location, resource)
                recipient_scope.require("Book", resource.booking_location, resource)
                occ = av.Occupancy([resource], item.busy_from, item.busy_until, lock=True)
                av.conflict_check(occ, resource, recipient_scope, item.busy_from, item.busy_until,
                                  ignore_versions=(version.name, booking.active_version))
        for version in versions:
            confirm_version(version.booking, version.name, r.organizer)
    else:
        for version in versions:
            booking = row("DN Booking", version.booking)
            for item in version_items(version.name, lock=True):
                if item.status == "Held":
                    change("DN Booking Item", item.name, status="Cancelled", completed_at=clock, hold_until=None)
            if booking.proposed_version == version.name:
                values = {"proposed_version": None}
                if not booking.active_version:
                    values["status"] = "Cancelled"
                change("DN Booking", booking.name, **values)
            log_booking(booking.name, outcome, user or r.organizer)
            publish(booking.name, outcome, version.name, version=version.name)
        approvals.close_reviews(request_name)
    change("DN Booking Request", r.name, status=outcome)
    return outcome


def require_booking(who, name, *, mutate=False, lock=False):
    booking = row("DN Booking", name) if lock else frappe.get_doc("DN Booking", name)
    items = version_items(booking.active_version or booking.proposed_version)
    scope = Access(who)
    admin = bool(items) and all(scope.can("Manage Bookings", item.booking_location,
                                         frappe.get_doc("DN Resource", item.resource)) for item in items)
    self_access = who == booking.organizer or any(item.beneficiary == who for item in items)
    if mutate and who != booking.organizer and not admin or not (admin or self_access):
        frappe.throw(_("You do not have permission to manage this booking."), frappe.PermissionError)
    return booking, items, admin


def create(data, request_id):
    who = actor()
    parsed = normalized(data, who)
    try:
        return command("create", who, request_id, parsed, lambda: apply(who, [parsed]),
                       users={i["beneficiary"] for i in parsed["items"]})
    except Conflict as error:
        if len(parsed["items"]) > 1 and getattr(error, "resource", None):
            response = frappe.local.response.get("booking_error", {}).copy()
            messages = frappe.local.message_log[:]
            try:
                response["alternatives"] = bundle_alternatives(who, parsed, error.resource)
                response["resource"] = error.resource
            finally:
                frappe.local.response["booking_error"] = response
                frappe.local.message_log[:] = messages
        raise


def bundle_alternatives(who, data, occupied):
    resource = frappe.get_cached_doc("DN Resource", occupied)
    excluded = {item["resource"] for item in data["items"]}
    candidates = [candidate for candidate in visible_resources(Access(who), resource.booking_location,
                                                                 resource.resource_type)
                  if candidate.booking_location == resource.booking_location and candidate.name not in excluded]
    alternatives = []
    for candidate in candidates[:30]:
        items = [{**item, "resource": candidate.name} if item["resource"] == occupied else item
                 for item in data["items"]]
        try:
            prepare(who, [{**data, "items": items}], lock=False)
        except (frappe.ValidationError, frappe.PermissionError):
            continue
        alternatives.append({"id": candidate.name, "label": candidate.display_name})
        if len(alternatives) >= 6:
            break
    return alternatives


def move(booking, data, request_id):
    who = actor()
    current = require_booking(who, booking, mutate=True)[0]
    owner = current.organizer
    parsed = normalized(data, owner)

    def perform():
        b = require_booking(who, booking, mutate=True, lock=True)[0]
        if not b.active_version or b.status in ("Cancelled", "Completed", "No Show"):
            fail("BOOKING_STATE", _("This booking cannot be moved."))
        mutable = {**parsed, "project": b.project or parsed["project"]}
        return apply(owner, [mutable], bookings=[booking], series=b.series)
    return command("move", who, request_id, [booking, parsed], perform, users={
        owner, *(i["beneficiary"] for i in parsed["items"]),
    })


def withdraw_move(who, booking):
    current = require_booking(who, booking, mutate=True, lock=True)[0]
    if not current.active_version or not current.proposed_version:
        fail("NO_PENDING_MOVE", _("There is no pending move to withdraw."))
    proposal = row("DN Booking Version", current.proposed_version)
    finish_request(proposal.request, "Cancelled", user=who)
    return {"booking": booking, "status": current.status}


def status_from_items(booking):
    current = row("DN Booking", booking)
    states = {i.status for i in version_items(current.active_version)}
    if states & {"Issued", "Overdue", "Checked In"}:
        state = "Partially Completed" if states & TERMINAL else "In Use"
    elif "Confirmed" in states:
        state = "Partially Completed" if states & TERMINAL else "Confirmed"
    elif states == {"No Show"}:
        state = "No Show"
    elif states == {"Cancelled"}:
        state = "Cancelled"
    else:
        state = "Completed"
    change("DN Booking", booking, status=state)
    return state


def cancel_booking(who, booking, *, selected=None, keep_event=False, from_event=False):
    from .integrations.calendar import cancel_event, reconcile_cancelled_items
    from .notifications import publish

    b, items, admin = require_booking(who, booking, mutate=True, lock=True)
    if b.proposed_version:
        proposal = row("DN Booking Version", b.proposed_version)
        finish_request(proposal.request, "Cancelled", user=who)
        if not b.active_version:
            if not from_event:
                cancel_event(b, who, keep_event=keep_event)
            return {"booking": booking, "status": "Cancelled"}
    choices = [i for i in items if not selected or i.name in selected]
    if not choices or selected and len(choices) != len(set(selected)):
        frappe.throw(_("Choose positions belonging to the current booking."))
    lock_many("DN Resource", (i.resource for i in choices))
    for item in choices:
        item = row("DN Booking Item", item.name)
        policy = json_value(item.policy_snapshot, expected=dict)
        if not admin and item.status == "Confirmed" and policy["cancel_before_minutes"] and (
            now() > item.starts_at - timedelta(minutes=policy["cancel_before_minutes"])
        ):
            fail("CANCEL_WINDOW", _("The cancellation deadline for this resource has passed."))
        if item.status not in av.CUSTODY and item.status not in TERMINAL:
            change("DN Booking Item", item.name, status="Cancelled", completed_at=now())
    state = status_from_items(booking)
    if not from_event:
        if not selected:
            cancel_event(b, who, keep_event=keep_event)
        elif any("Calendar" in capabilities(frappe.db.get_value("DN Resource",i.resource,"resource_type")) for i in choices):
            reconcile_cancelled_items(b, b.active_version, who)
    log_booking(booking, "Cancelled", who, details={"items": [i.name for i in choices]})
    publish(booking, "Cancelled", f"{b.active_version}:{','.join(sorted(i.name for i in choices))}")
    return {"booking": booking, "status": state}
