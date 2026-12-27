import frappe
from frappe.utils import cint
from dinext_booking.core import actor, command

from dinext_booking import assignments

@frappe.whitelist(methods=["POST"])
def create(resource: str, starts_at: str, request_id: str, ends_at=None, beneficiary=None, user_group=None):
    who = actor()
    return command("assign", who, request_id, [resource, starts_at, ends_at, beneficiary, user_group],
                   lambda: assignments.assign(who, resource, starts_at, ends_at, beneficiary, user_group))

@frappe.whitelist(methods=["POST"])
def release(assignment: str, starts_at: str, ends_at: str, request_id: str):
    who = actor()
    return command("release_assignment", who, request_id, [assignment, starts_at, ends_at],
                   lambda: assignments.release(who, assignment, starts_at, ends_at))

@frappe.whitelist(methods=["POST"])
def revoke(release: str, request_id: str):
    who = actor()
    return command("revoke_assignment_release", who, request_id, release,
                   lambda: assignments.revoke_release(who, release))


@frappe.whitelist(methods=["GET"])
def list_my():
    from dinext_booking.access import Access
    from dinext_booking.core import iso, now
    from dinext_booking.catalog import resource_label
    from dinext_booking.policies import location_timezone

    who = actor()
    scope = Access(who)
    individual = frappe.get_all("DN Assignment", filters={"beneficiary": who, "enabled": 1},
                                fields=["name", "resource", "valid_from", "valid_until"])
    groups = scope.subjects["User Group"]
    teams = frappe.get_all("DN Assignment", filters={"user_group": ("in", groups), "enabled": 1},
                           fields=["name", "resource", "valid_from", "valid_until"]) if groups else []
    result = []
    for item in [*individual, *teams]:
        if item.valid_until and item.valid_until < now():
            continue
        r = frappe.get_cached_doc("DN Resource", item.resource)
        if scope.can("View", r.booking_location, r):
            result.append({"id": item.name, "resource": r.name, "group": item in teams,
                           "label": resource_label(r.name, r.display_name), "location": r.booking_location,
                           "timezone": location_timezone(r.booking_location, ancestors=scope.ancestors(r.booking_location)),
                           "starts_at": iso(item.valid_from), "ends_at": iso(item.valid_until),
                           "releases": [{"id": release.name,"starts_at": iso(release.starts_at), "ends_at": iso(release.ends_at)}
                                        for release in frappe.get_all("DN Assignment Release", filters={
                                            "assignment": item.name, "ends_at": (">", now()), "enabled": 1,
                                        }, fields=["name","starts_at","ends_at"])]})
    return result
