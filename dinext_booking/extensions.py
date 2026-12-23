"""Reserve extra time without replacing active attendance or custody records."""

from datetime import timedelta

import frappe

from dinext_booking import approvals, availability, reservations
from dinext_booking.access import Access
from dinext_booking.core import change, command, fail, from_input, insert, iso, json_value, lock_many, now, row, stable_json
from dinext_booking.i18n import _
from dinext_booking.integrations import calendar
from dinext_booking.notifications import publish
from dinext_booking.policies import check_window


def effective_end(version):
    return version.get("effective_ends_at") or version.ends_at


def _retained(items):
    return [item for item in items if item.status not in reservations.TERMINAL]


def _eligible(item, clock):
    policy = json_value(item.policy_snapshot, expected=dict)
    if not policy.get("allow_extend") or item.ends_at <= clock:
        return False
    if item.status in ("Checked In", "Issued"):
        return True
    return item.status == "Confirmed" and (
        not policy["requires_check_in"] or clock < item.starts_at + timedelta(minutes=policy["late_minutes"])
    )


def permitted(booking, items, *, clock=None):
    retained = _retained(items)
    clock = clock or now()
    return bool(booking.active_version and not booking.proposed_version and retained
                and all(_eligible(item, clock) for item in retained))


def extend(who, name, end, request_id):
    existing, items, _is_manager = reservations.require_booking(who, name, mutate=True)
    if not existing.active_version:
        fail("BOOKING_STATE", _("Only a confirmed booking can be extended."))
    timezone = frappe.db.get_value("DN Booking Version", existing.active_version, "timezone")
    new_end = from_input(end, timezone)

    def perform():
        booking, current_items, _is_manager = reservations.require_booking(who, name, mutate=True, lock=True)
        if booking.active_version != existing.active_version:
            fail("BOOKING_CHANGED", _("The booking changed. Refresh it before extending."))
        resources = lock_many("DN Resource", [item.resource for item in current_items])
        current_items = _retained(reservations.version_items(booking.active_version, lock=True))
        version = row("DN Booking Version", booking.active_version)
        clock = now()
        if not permitted(booking, current_items, clock=clock) or new_end <= effective_end(version):
            fail("EXTEND_DISABLED", _("This booking cannot be extended to the selected time."))
        if clock < version.starts_at and all(item.status == "Confirmed" for item in current_items):
            delta = new_end - effective_end(version)
            data = reservations.normalized({
                "starts_at": iso(version.starts_at), "ends_at": iso(new_end), "timezone": version.timezone,
                "purpose": version.purpose, "project": booking.project, "participant_count": version.participant_count,
                "items": [{"resource": item.resource, "beneficiary": item.beneficiary,
                           "destination": item.destination, "starts_at": iso(item.starts_at),
                           "ends_at": iso(item.ends_at + delta)} for item in current_items],
            }, booking.organizer)
            return reservations.apply(booking.organizer, [data], bookings=[name], series=booking.series)
        planned, groups = _plan(booking, version, current_items, resources, new_end, clock)
        if groups:
            approvals.ensure_candidates(groups, planned, booking.organizer)
        deadline = min(
            min(item.ends_at for item in current_items),
            clock + timedelta(minutes=min(line["policy_snapshot"]["hold_minutes"] for line in planned)),
        ) if groups else None
        request = insert("DN Booking Request", organizer=booking.organizer, operation="Extend", series=booking.series,
                         purpose=version.purpose, status="Pending Approval" if groups else "Approved",
                         hold_until=deadline)
        if groups:
            _hold(booking, version, request.name, planned, new_end, deadline)
            approvals.start_reviews(request.name, sorted(groups), deadline)
        else:
            _apply(booking, version, request.name, planned, new_end, who)
        return {"request": request.name, "bookings": [name],
                "status": "Pending Approval" if groups else "Confirmed", "hold_until": iso(deadline)}

    return command("extend", who, request_id, [name, new_end.isoformat()], perform,
                   users={existing.organizer, *(item.beneficiary for item in items)})


def _plan(booking, version, items, resources, new_end, clock, *, proposal=None):
    delta = new_end - effective_end(version)
    if delta <= timedelta() or not items or any(not _eligible(item, clock) for item in items):
        fail("EXTEND_DISABLED", _("This booking cannot be extended to the selected time."))
    organizer = Access(booking.organizer)
    reservations.check_actor_project(booking.project, booking.organizer)
    if booking.event:
        calendar.require_event(booking.event, booking.organizer)
    planned, groups = [], set()
    for item in items:
        if item.resource not in resources:
            fail("BOOKING_CHANGED", _("The booking changed. Refresh it before extending."))
        resource = resources[item.resource]
        policy = availability.snapshot(resource, item, organizer)[1]
        if not policy["allow_extend"]:
            fail("EXTEND_DISABLED", _("This booking cannot be extended to the selected time."))
        end = item.ends_at + delta
        check_window(item.starts_at, end, policy, clock=clock, continuing=True,
                     purpose=version.purpose, project=booking.project)
        if policy["approval_required"]:
            if not policy["groups"]:
                fail("APPROVAL_UNAVAILABLE", _("No approval group is configured for this resource."))
            groups.update(policy["groups"])
        planned.append({
            "resource": item.resource, "resource_type": resource.resource_type,
            "booking_location": resource.booking_location, "beneficiary": item.beneficiary,
            "destination": item.destination, "starts_at": item.starts_at, "ends_at": end,
            "busy_from": item.busy_from,
            "busy_until": max(item.busy_until + delta, end + timedelta(minutes=policy["buffer_after"])),
            "policy_snapshot": policy, "extends_item": item.name, "previous_end": item.ends_at,
        })
    reservations._compatible(planned)
    reservations.ensure_distinct_intervals(planned)
    ignored = (booking.active_version, proposal)
    occupancy = availability.Occupancy(list(resources.values()), min(line["previous_end"] for line in planned),
                                      max(line["busy_until"] for line in planned), clock=clock, lock=True)
    for line in planned:
        availability.conflict_check(occupancy, resources[line["resource"]], Access(line["beneficiary"]),
                                    line["previous_end"], line["busy_until"], ignore_versions=ignored)
    availability.quota_check(planned, ignore_versions=ignored, clock=clock)
    return planned, groups


def _hold(booking, version, request, planned, end, deadline):
    proposal = insert("DN Booking Version", booking=booking.name, request=request,
                      version_number=frappe.db.count("DN Booking Version", {"booking": booking.name}) + 1,
                      starts_at=version.starts_at, ends_at=end, timezone=version.timezone, purpose=version.purpose,
                      participant_count=version.participant_count)
    for line in planned:
        insert("DN Booking Item", booking=booking.name, version=proposal.name, request=request,
               resource=line["resource"], beneficiary=line["beneficiary"], booking_location=line["booking_location"],
               destination=line["destination"], extends_item=line["extends_item"], starts_at=line["previous_end"],
               ends_at=line["ends_at"], busy_from=line["previous_end"], busy_until=line["busy_until"],
               policy_snapshot=stable_json(line["policy_snapshot"]), status="Held", hold_until=deadline)
    change("DN Booking", booking.name, proposed_version=proposal.name)


def approve(request, proposal, clock, who):
    booking = row("DN Booking", proposal.booking)
    if not booking.active_version or booking.proposed_version != proposal.name:
        fail("BOOKING_CHANGED", _("The booking changed. Refresh it before extending."))
    version = row("DN Booking Version", booking.active_version)
    held = reservations.version_items(proposal.name, lock=True)
    resources = lock_many("DN Resource", [item.resource for item in held])
    items = _retained(reservations.version_items(version.name, lock=True))
    old_ends = {item.extends_item: item.starts_at for item in held if item.status == "Held"}
    if {item.name: item.ends_at for item in items} != old_ends:
        fail("BOOKING_CHANGED", _("The booking changed. Refresh it before extending."))
    planned, required_groups = _plan(booking, version, items, resources, proposal.ends_at, clock, proposal=proposal.name)
    approved_groups = availability.query(approvals.DOCTYPE, "request", [request], ["approver_group", "workflow_state"])
    if required_groups - {review.approver_group for review in approved_groups if review.workflow_state == approvals.APPROVED}:
        fail("BOOKING_CHANGED", _("The booking changed. Refresh it before extending."))
    for item in held:
        change("DN Booking Item", item.name, status="Cancelled", hold_until=None, completed_at=clock)
    _apply(booking, version, request, planned, proposal.ends_at, who)


def _apply(booking, version, request, planned, end, who):
    for line in planned:
        change("DN Booking Item", line["extends_item"], ends_at=line["ends_at"], busy_until=line["busy_until"])
    change("DN Booking Version", version.name, effective_ends_at=end)
    change("DN Booking", booking.name, proposed_version=None)
    calendar.sync_from_booking(booking.name, version.name, booking.organizer)
    reservations.log_booking(booking.name, "Extended", who, details={
        "request": request, "previous_end": iso(effective_end(version)), "end": iso(end),
        "items": [{"item": line["extends_item"], "previous_end": iso(line["previous_end"]),
                   "end": iso(line["ends_at"])} for line in planned],
    })
    publish(booking.name, "Extended", request)


def abandon_if_pending(booking, who):
    if booking.proposed_version:
        proposal = row("DN Booking Version", booking.proposed_version)
        request = row("DN Booking Request", proposal.request)
        if request.operation == "Extend":
            reservations.finish_request(request.name, "Cancelled", user=who)
