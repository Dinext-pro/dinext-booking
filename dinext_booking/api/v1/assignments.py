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
