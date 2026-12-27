"""Materialize a bounded set of local-calendar occurrences."""

import re

import frappe
from dateutil.rrule import rrulestr
from dinext_booking.i18n import _

from .access import Access
from .availability import snapshot
from .core import as_local, command, fail, from_input, insert, iso, json_value, lock_many, now, stable_json
from .policies import location_timezone
from .reservations import MAX_INTERVALS_PER_COMMAND, apply, normalized, prepare, require_booking

PARTS = {"FREQ", "INTERVAL", "BYDAY", "BYMONTHDAY", "BYSETPOS", "COUNT", "UNTIL"}


def _rule(value):
    text = str(value or "").strip().upper().removeprefix("RRULE:")
    if len(text) > 200 or not re.fullmatch(r"[A-Z0-9=,;+-]+", text):
        frappe.throw(_("Enter a valid finite recurrence rule."))
    fields = {}
    for token in text.split(";"):
        if token.count("=") != 1:
            frappe.throw(_("Enter a valid finite recurrence rule."))
        key, data = token.split("=")
        if key in fields or key not in PARTS:
            frappe.throw(_("This recurrence setting is not supported."))
        fields[key] = data
    if fields.get("FREQ") not in ("DAILY", "WEEKLY", "MONTHLY") or len({"COUNT", "UNTIL"} & fields.keys()) != 1:
        frappe.throw(_("Recurring bookings need a supported frequency and an end."))
    if "UNTIL" in fields and not re.fullmatch(r"\d{8}(T\d{6})?", fields["UNTIL"]):
        frappe.throw(_("Use a local calendar date for the recurrence end."))
    if "UNTIL" in fields and len(fields["UNTIL"]) == 8:
        fields["UNTIL"] += "T235959"
    return ";".join(f"{key}={data}" for key, data in fields.items())


def _shift(data, start):
    delta = start - data["starts_at"]
    return {**data, "starts_at": start, "ends_at": data["ends_at"] + delta,
            "items": [{**item, "starts_at": item["starts_at"] + delta, "ends_at": item["ends_at"] + delta}
                      for item in data["items"]]}


def expand(who, data, rule, exceptions=None, skip_holidays=False):
    raw = json_value(data, expected=dict)
    item = normalized(raw, who)
    rule = _rule(rule)
    scope = Access(who)
    resources = [frappe.get_doc("DN Resource", i["resource"]) for i in item["items"]]
    policies = []
    for resource, entry in zip(resources, item["items"]):
        _recipient, policy, flags = snapshot(resource, entry, scope)
        if not policy["allow_series"] or "Recurrence" not in flags:
            fail("SERIES_NOT_ALLOWED", _("This resource does not allow recurring bookings."))
        policies.append(policy)
    if item["event"]:
        frappe.throw(_("Create a separate calendar event for each occurrence of a series."))
    zone = location_timezone(resources[0].booking_location)
    item["timezone"] = zone
    earliest = as_local(item["starts_at"], zone).replace(tzinfo=None)
    first = item["starts_at"]
    limit = min([MAX_INTERVALS_PER_COMMAND // len(item["items"]), *(p["series_limit"] for p in policies)])
    exclusions = set(json_value(exceptions or "[]", expected=list))
    occurrences, skipped = [], []
    try:
        repeat = rrulestr(rule, dtstart=earliest)
    except (ValueError, TypeError, OverflowError):
        frappe.throw(_("Enter a valid finite recurrence rule."))
    calendars = {p["holiday_list"] for p in policies if p["holiday_list"]}
    holidays = set(frappe.get_all("Holiday", filters={"parent": ("in", calendars)}, pluck="holiday_date")) if calendars else set()
    for n, local in enumerate(repeat):
        if n >= limit:
            fail("SERIES_LIMIT", _("The series exceeds the maximum number of occurrences."))
        if local.date().isoformat() in exclusions or (skip_holidays and local.date() in holidays):
            skipped.append(local)
            continue
        start = first if local == earliest else from_input(local, zone)
        occurrences.append(_shift(item, start))
    if not occurrences:
        fail("SERIES_EMPTY", _("No booking occurrences remain in this series."))
    return occurrences, skipped, rule


def preview(who, data, rule, exceptions=None, skip_holidays=False):
    occurrences, skipped, _ = expand(who, data, rule, exceptions, skip_holidays)
    preview_rows = []
    for item in occurrences:
        messages = frappe.local.message_log[:]
        try:
            prepare(who, [item], lock=False)
            conflict = None
        except frappe.ValidationError as exc:
            conflict = {"code": getattr(exc, "code", "INVALID_BOOKING"), "message": str(exc)}
            frappe.local.response.pop("booking_error", None)
            frappe.local.message_log[:] = messages
        preview_rows.append({"starts_at": iso(item["starts_at"]), "ends_at": iso(item["ends_at"]), "conflict": conflict})
    return {"occurrences": preview_rows, "skipped": [value.date().isoformat() for value in skipped]}


def create(who, request_id, data, rule, exceptions=None, skip_holidays=False):
    occurrences, skipped, rule = expand(who, data, rule, exceptions, skip_holidays)

    def perform():
        series = insert("DN Booking Series", organizer=who, rrule=rule, timezone=occurrences[0]["timezone"],
                        first_start=occurrences[0]["starts_at"], last_start=occurrences[-1]["starts_at"],
                        occurrence_count=len(occurrences), template=stable_json(json_value(data)))
        for value in skipped:
            insert("DN Booking Exception", series=series.name, original_start=from_input(value, series.timezone), action="Skip")
        result = apply(who, occurrences, series=series.name)
        return {**result, "series": series.name}
    return command("create_series", who, request_id, [data, rule, exceptions, skip_holidays], perform,
                   users={x["beneficiary"] for d in occurrences for x in d["items"]})


def update(who, request_id, booking, mode, data=None, cancel=False):
    from .reservations import cancel_booking
    source = require_booking(who, booking, mutate=True)[0]
    if not source.series or mode not in ("one", "future", "all"):
        fail("SERIES_SCOPE", _("Select a booking and an edit scope for its series."))
    docs = frappe.get_all("DN Booking", filters={
        "series": source.series, "status": ("in", ["Confirmed", "Pending Approval"]),
    }, fields=["name", "active_version", "proposed_version"])
    positions = [frappe.get_doc("DN Booking Version", d.active_version or d.proposed_version) for d in docs]
    anchor = next((v for v in positions if v.booking == booking), None)
    if anchor is None:
        fail("SERIES_SCOPE", _("The selected occurrence cannot be changed."))
    targets = sorted([v for v in positions if (v.booking == booking if mode == "one" else (
        v.starts_at >= (anchor.starts_at if mode == "future" else now())
    ))], key=lambda v: v.starts_at)
    for v in targets:
        require_booking(who, v.booking, mutate=True)
    base = normalized(data, source.organizer) if not cancel else None
    series_zone = frappe.db.get_value("DN Booking Series", source.series, "timezone")

    def perform():
        if cancel:
            for v in targets:
                cancel_booking(who, v.booking)
                insert("DN Booking Exception", series=source.series, booking=v.booking,
                       original_start=v.starts_at, action="Cancel")
            return {"bookings": [v.booking for v in targets], "status": "Cancelled"}
        if not targets:
            fail("SERIES_SCOPE", _("No future occurrences match the requested change."))
        moved, existing = [], []
        anchor_local = as_local(anchor.starts_at, series_zone).replace(tzinfo=None)
        move_zone = base["timezone"] or series_zone
        new_local = as_local(base["starts_at"], move_zone).replace(tzinfo=None)
        for v in targets:
            delta = as_local(v.starts_at, series_zone).replace(tzinfo=None) - anchor_local
            shifted = from_input(new_local + delta, move_zone) if delta else base["starts_at"]
            moved.append(_shift({**base, "timezone": move_zone, "event": None}, shifted))
            existing.append(v.booking)
            insert("DN Booking Exception", series=source.series, booking=v.booking, original_start=v.starts_at, action="Move")
        lock_many("DN Booking", existing)
        return apply(source.organizer, moved, bookings=existing, series=source.series)
    return command("update_series", who, request_id, [booking, mode, data, cancel], perform,
                   users={source.organizer, *(x["beneficiary"] for x in base["items"])} if base else {source.organizer})
