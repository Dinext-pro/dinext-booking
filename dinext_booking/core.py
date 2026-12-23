"""Shared transaction, time and response contracts."""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from time import sleep
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import frappe
from dinext_booking.i18n import _

UTC = timezone.utc
WRITE_FLAG = "dinext_booking_command"


class Conflict(frappe.ValidationError):
    http_status_code = 409


def fail(code, message, *args):
    error = Conflict(message.format(*args) if args else message)
    error.code = code
    frappe.local.response["booking_error"] = {"code": code, "message": str(error)}
    raise error


def json_value(value, *, expected=None):
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except (ValueError, TypeError):
        frappe.throw(_("Invalid JSON value."))
    if expected is not None and not isinstance(parsed, expected):
        frappe.throw(_("Invalid data format."))
    return parsed


def stable_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def digest(value):
    return hashlib.sha256(stable_json(value).encode()).hexdigest()


def settings():
    return frappe.get_cached_doc("DN Booking Settings")


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def tz(name):
    try:
        return ZoneInfo(name)
    except (TypeError, ZoneInfoNotFoundError, ValueError):
        frappe.throw(_("Select a valid IANA time zone."))


def from_input(value, timezone_name=None):
    """Return naive UTC. Offset-bearing inputs disambiguate repeated wall time."""
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        frappe.throw(_("Enter a valid date and time."))
    if result.tzinfo is None:
        if not timezone_name:
            frappe.throw(_("Include a time zone or UTC offset."))
        zone = tz(timezone_name)
        first = result.replace(tzinfo=zone, fold=0)
        second = result.replace(tzinfo=zone, fold=1)
        if first.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != result:
            frappe.throw(_("This local time does not exist."))
        if first.utcoffset() != second.utcoffset():
            frappe.throw(_("This local time is ambiguous. Include its UTC offset."))
        result = first
    return result.astimezone(UTC).replace(tzinfo=None)


def utc(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo is None else value.astimezone(UTC).replace(tzinfo=None)
    return from_input(value, "UTC")


def iso(value):
    return utc(value).isoformat(timespec="seconds") + "Z" if value else None


def as_local(value, zone):
    return utc(value).replace(tzinfo=UTC).astimezone(tz(zone))


def intersects(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end


def actor():
    user = frappe.session.user
    if user in (None, "Guest") or not frappe.db.get_value("User", user, "enabled"):
        frappe.throw(_("Sign in to use booking."), frappe.PermissionError)
    if not settings().enabled:
        frappe.throw(_("Booking is disabled for this site."), frappe.PermissionError)
    if frappe.db.get_value("User", user, "user_type") == "Website User" and not settings().enable_portal:
        frappe.throw(_("Booking is disabled for portal users."), frappe.PermissionError)
    return user


@contextmanager
def writing():
    before = frappe.flags.get(WRITE_FLAG)
    frappe.flags[WRITE_FLAG] = True
    try:
        yield
    finally:
        frappe.flags[WRITE_FLAG] = before


def row(doctype, name, *, required=True):
    # Lock the existing parent rows even when there are no allocations.
    value = frappe.db.get_value(doctype, name, "*", as_dict=True, for_update=True)
    if required and not value:
        frappe.throw(_("The requested record is unavailable."), frappe.DoesNotExistError)
    return value


def lock_many(doctype, names):
    names = sorted(set(filter(None, names)))
    if not names:
        return {}
    table = frappe.qb.DocType(doctype)
    query = frappe.qb.from_(table).select("*").where(table.name.isin(names)).orderby(table.name).for_update()
    records = query.run(as_dict=True)
    if len(records) != len(names):
        frappe.throw(_("The requested record is unavailable."), frappe.DoesNotExistError)
    return {record.name: record for record in records}


def insert(doctype, **values):
    with writing():
        return frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)


def save(doc):
    with writing():
        return doc.save(ignore_permissions=True)


def change(doctype, name, **values):
    # Only called after taking the locks for the owning booking, map or resource.
    frappe.db.set_value(doctype, name, values)


def command(operation, who, request_id, body, perform, *, users=()):
    """Execute a command as one unit and retry InnoDB-selected deadlock victims."""
    if not isinstance(request_id, str) or not 8 <= len(request_id) <= 128:
        frappe.throw(_("Supply a request identifier between 8 and 128 characters."))
    key = digest([who, request_id])
    payload_digest = digest(body)
    for attempt in range(3):
        try:
            return _command(operation, who, request_id, key, payload_digest, perform, users)
        except (frappe.QueryDeadlockError, frappe.QueryTimeoutError):
            # InnoDB rolls back deadlock victims. Drop any transaction callbacks
            # from that attempt before starting an independent retry.
            frappe.db.rollback()
            if attempt == 2:
                fail("BOOKING_BUSY", _("The resource is being updated. Try again."))
            sleep(0.025 * (attempt + 1))


def _command(operation, who, request_id, key, payload_digest, perform, users):
    lock_many("User", {who, *users})

    def previous_result():
        existing = row("DN Booking Command", key)
        if existing.operation != operation or existing.digest != payload_digest:
            fail("REQUEST_REUSED", _("This request identifier was used with different parameters."))
        return json_value(existing.result)

    if frappe.db.exists("DN Booking Command", key):
        return previous_result()
    try:
        with writing():
            receipt = frappe.get_doc({
                "doctype": "DN Booking Command", "actor": who, "request_id": request_id,
                "operation": operation, "digest": payload_digest,
            })
            receipt.insert(ignore_permissions=True, set_name=key)
    except frappe.DuplicateEntryError:
        # A locking read of a missing key would take a gap lock in InnoDB and
        # would compete with other inserts into the command table.
        return previous_result()
    outcome = perform()
    change("DN Booking Command", receipt.name, result=stable_json(outcome))
    return outcome
