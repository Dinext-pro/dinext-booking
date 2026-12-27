"""Resolve typed, sparse site policies in a deterministic order."""

from collections import defaultdict
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
import json

import frappe
from dinext_booking.i18n import _
from frappe.utils import get_system_timezone

from .core import as_local, digest, fail, now, settings

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


@lru_cache(maxsize=1)
def defaults():
    return json.loads((Path(__file__).parent / "setup_templates" / "defaults.json").read_text())


def rule_value(key, mode, value):
    if key not in defaults():
        frappe.throw(_("Unknown booking policy setting."))
    sample = defaults()[key]
    if mode == "Disable":
        if key in {"step_minutes", "series_limit", "offer_minutes", "hold_minutes"}:
            frappe.throw(_("This policy setting requires a positive value."))
        return False if type(sample) is bool else 0 if type(sample) is int else ""
    if type(sample) is bool:
        if value is True or str(value).lower() in {"1", "true"}:
            return True
        if value is False or str(value).lower() in {"0", "false"}:
            return False
    elif type(sample) is int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = -1
        if 0 <= parsed <= 525600 and (parsed > 0 or key not in {
            "step_minutes", "series_limit", "offer_minutes", "hold_minutes",
        }):
            return parsed
    elif isinstance(value, str) and len(value) <= 140:
        return value.strip()
    frappe.throw(_("Invalid value for booking policy setting {0}.").format(_(key)))


def locations(location):
    if not location:
        return []
    entry = frappe.get_cached_doc("DN Booking Location", location)
    physical = frappe.get_cached_doc("Location", entry.location)
    nodes = frappe.get_all(
        "Location", filters={"lft": ("<=", physical.lft), "rgt": (">=", physical.rgt)},
        pluck="name", order_by="lft asc",
    )
    profiles = frappe.get_all("DN Booking Location", filters={"location": ("in", nodes)}, fields=["name", "location"])
    by_location = {row.location: row.name for row in profiles}
    return [frappe.get_cached_doc("DN Booking Location", by_location[n]) for n in nodes if n in by_location]


def location_timezone(location, *, ancestors=None):
    profiles = locations(location) if ancestors is None else ancestors
    return next((p.timezone for p in reversed(profiles) if p.timezone), None) or get_system_timezone()


def effective(resource, *, include_sources=False):
    return _effective(resource, locations(resource.booking_location), _policy_bindings(), settings().default_policy,
                      include_sources=include_sources)


def effective_many(resources, location_scopes):
    """Resolve distinct policies for read projections within this operation."""
    if not resources:
        return {}
    bindings = _policy_bindings()
    site_policy = settings().default_policy
    resolved, result = {}, {}
    for resource in resources:
        item_policies = tuple(bindings.get((None, None, None, resource.name), ()))
        key = (resource.booking_location, resource.resource_type, resource.policy, item_policies)
        if key not in resolved:
            resolved[key] = _effective(resource, location_scopes[resource.booking_location], bindings, site_policy)
        result[resource.name] = resolved[key]
    return result


def binding_scope_key(company=None, booking_location=None, resource_type=None, resource=None):
    return digest([company or "", booking_location or "", resource_type or "", resource or ""])


def _policy_bindings():
    indexed = defaultdict(list)
    for binding in frappe.get_all(
        "DN Policy Binding", filters={"enabled": 1}, fields=[
            "policy", "company", "booking_location", "resource_type", "resource",
        ],
    ):
        key = (binding.company or None, binding.booking_location or None,
               binding.resource_type or None, binding.resource or None)
        indexed[key].append(binding.policy)
    return indexed


def _effective(resource, scope, bindings, site_policy, *, include_sources=False):
    values = defaults().copy()
    sources = {key: "default" for key in values}
    values.update(hours=[], groups=[], holiday_list=None)
    if not scope:
        frappe.throw(_("The resource has no booking location."))
    local = scope[-1]

    def apply(policy_id):
        if not policy_id:
            return
        doc = frappe.get_cached_doc("DN Booking Policy", policy_id)
        if not doc.enabled:
            return
        for rule in doc.rules:
            values[rule.setting] = rule_value(rule.setting, rule.mode, rule.value)
            sources[rule.setting] = doc.name
        if doc.opening_mode != "Inherit":
            values["hours"] = [
                [r.weekday, str(r.opens_at), str(r.closes_at)]
                for r in doc.hours
            ] if doc.opening_mode == "Set" else []
            sources["hours"] = doc.name
        if doc.approval_groups_mode != "Inherit":
            values["groups"] = (
                list(dict.fromkeys(r.user_group for r in doc.approval_groups))
                if doc.approval_groups_mode == "Set" else []
            )
            sources["groups"] = doc.name

    def apply_scope(company=None, location=None, category=None, item=None):
        for policy in bindings.get((company, location, category, item), ()):
            apply(policy)

    apply(site_policy)
    apply_scope()
    if local.company:
        apply_scope(company=local.company)
    for profile in scope:
        if profile.holiday_list:
            values["holiday_list"] = profile.holiday_list
            sources["holiday_list"] = profile.name
        apply(profile.default_policy)
        apply_scope(location=profile.name)
        if local.company:
            apply_scope(company=local.company, location=profile.name)
    apply_scope(category=resource.resource_type)
    if local.company:
        apply_scope(company=local.company, category=resource.resource_type)
    for profile in scope:
        apply_scope(location=profile.name, category=resource.resource_type)
        if local.company:
            apply_scope(company=local.company, location=profile.name, category=resource.resource_type)
    apply_scope(item=resource.name)
    apply(resource.policy)
    values["timezone"] = location_timezone(resource.booking_location, ancestors=scope)
    if include_sources:
        return {"values": values, "sources": sources}
    return values


def duration_in_minutes(start, end):
    return (end - start).total_seconds() / 60


def seconds_in_day(value):
    if hasattr(value, "total_seconds"):
        return value.total_seconds()
    h, m, s = (str(value) + ":0:0").split(":")[:3]
    return int(h) * 3600 + int(m) * 60 + float(s)


def check_window(start, end, policy, *, clock=None, purpose=None, project=None, validate_metadata=True, continuing=False,
                 holiday_cache=None):
    clock = clock or now()
    if start >= end:
        fail("INVALID_INTERVAL", _("The end must be after the start."))
    if start < clock and not continuing:
        fail("PAST", _("Choose a start time in the future."))
    if policy["advance_days"] and start > clock + timedelta(days=policy["advance_days"]):
        fail("HORIZON", _("The start is beyond the booking horizon."))
    minutes = duration_in_minutes(start, end)
    if (policy["min_minutes"] and minutes < policy["min_minutes"]) or (
        policy["max_minutes"] and minutes > policy["max_minutes"]
    ):
        fail("DURATION", _("The duration is outside the allowed range."))
    if validate_metadata and policy["purpose_required"] and not purpose:
        fail("PURPOSE_REQUIRED", _("Enter the purpose of the booking."))
    if validate_metadata and policy["project_required"] and not project:
        fail("PROJECT_REQUIRED", _("Select a project for this booking."))
    local_start, local_end = as_local(start, policy["timezone"]), as_local(end, policy["timezone"])
    if any((t.hour * 60 + t.minute) % policy["step_minutes"] or t.second or t.microsecond for t in (local_start, local_end)):
        fail("TIME_STEP", _("Choose times on the booking interval."))
    last = as_local(end - timedelta(microseconds=1), policy["timezone"])
    if not policy["allow_cross_day"] and local_start.date() != last.date():
        fail("CROSS_DAY", _("This resource cannot be reserved across different days."))
    calendar = policy["holiday_list"]
    holidays = set()
    if calendar and not policy["allow_holidays"]:
        date_range = (local_start.date(), last.date())
        key = (calendar, *date_range)
        holidays = holiday_cache.get(key) if holiday_cache is not None else None
        if holidays is None:
            holidays = set(frappe.get_all("Holiday", filters={
                "parent": calendar, "holiday_date": ("between", list(date_range)),
            }, pluck="holiday_date"))
            if holiday_cache is not None:
                holiday_cache[key] = holidays
    day = local_start.date()
    while day <= last.date():
        if day in holidays:
            fail("HOLIDAY", _("The resource is closed on a holiday."))
        if policy["hours"]:
            opens = local_start.hour * 3600 + local_start.minute * 60 if day == local_start.date() else 0
            closes = local_end.hour * 3600 + local_end.minute * 60 if day == local_end.date() else 86400
            weekday = WEEKDAYS[day.weekday()]
            if not any(d == weekday and seconds_in_day(a) <= opens < closes <= seconds_in_day(b)
                       for d, a, b in policy["hours"]):
                fail("OPENING_HOURS", _("The selected period is outside opening hours."))
        day += timedelta(days=1)
