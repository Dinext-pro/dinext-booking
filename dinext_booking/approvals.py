"""Use Dinext Common approval sources and its workflow transaction."""

from uuid import uuid4

import frappe
from dinext_booking.i18n import _
from frappe.model.workflow import get_workflow_name

from .access import Access
from .availability import query
from .core import WRITE_FLAG, fail, insert, now, row
from .reservations import finish_request, request_versions, version_items

DOCTYPE = "DN Booking Review"
WORKFLOW = "Dinext Booking Approval"
PROVIDER = "Booking Request Approver Group"
WAITING = "Booking Awaiting Approval"
APPROVED = "Booking Approved"
REJECTED = "Booking Rejected"
CLOSED = "Booking Approval Closed"


def install_workflow():
    required = ("custom_approver_source", "custom_approver_provider", "custom_parallel_approval_policy",
                "custom_transition_uuid")
    meta = frappe.get_meta("Workflow Transition")
    if not all(meta.has_field(field) for field in required):
        return
    if frappe.db.exists("Workflow", {"document_type": DOCTYPE}):
        if frappe.db.exists("Workflow", {"name": WORKFLOW, "document_type": DOCTYPE}):
            workflow = frappe.get_doc("Workflow", WORKFLOW)
            missing = [row for row in workflow.transitions if row.custom_approver_provider == PROVIDER
                       and not row.custom_transition_uuid]
            for transition in missing:
                transition.custom_transition_uuid = str(uuid4())
            if missing:
                workflow.save(ignore_permissions=True)
                frappe.clear_cache(doctype=DOCTYPE)
        return
    for name, style in ((WAITING, "Warning"), (APPROVED, "Success"), (REJECTED, "Danger"), (CLOSED, "Inverse")):
        if not frappe.db.exists("Workflow State", name):
            frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": name, "style": style}).insert(
                ignore_permissions=True
            )
    transitions = []
    for action, end_state in (("Approve", APPROVED), ("Reject", REJECTED)):
        if not frappe.db.exists("Workflow Action Master", action):
            frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": action}).insert(
                ignore_permissions=True
            )
        transitions.append({"state": WAITING, "action": action, "next_state": end_state,
                            "allowed": "Booking Approver", "allow_self_approval": 0,
                            "custom_transition_uuid": str(uuid4()),
                            "custom_parallel_approval_policy": "Any", "custom_approver_source": "Registered Source",
                            "custom_approver_provider": PROVIDER, "custom_comment_is_required": int(end_state == REJECTED)})
    workflow = frappe.get_doc({
        "doctype": "Workflow", "workflow_name": WORKFLOW, "document_type": DOCTYPE, "is_active": 1,
        "workflow_state_field": "workflow_state", "send_email_alert": 0,
        "states": [{"state": s, "doc_status": "0", "allow_edit": "Booking Approver"}
                   for s in (WAITING, APPROVED, REJECTED, CLOSED)],
        "transitions": transitions,
    })
    workflow.insert(ignore_permissions=True)
    frappe.clear_cache(doctype=DOCTYPE)


def request_items(request):
    return [item for v in request_versions(request) for item in version_items(v.name)]


def members(group, *, for_update=False):
    rows = query("User Group Member", "parent", [group], ["user"], lock=for_update, where=lambda t: (
        (t.parenttype == "User Group") & (t.parentfield == "user_group_members")
    ))
    return {r.user for r in rows}


def candidates(group, organizer, items, *, for_update=False):
    if not items:
        return []
    users = members(group, for_update=for_update) - {organizer}
    resources = {name: frappe.get_cached_doc("DN Resource", name)
                 for name in {item["resource"] for item in items}}
    return [
        user for user in sorted(users)
        if frappe.get_cached_value("User", user, "enabled")
        and any(Access(user).can("Approve", resource.booking_location, resource) for resource in resources.values())
    ]


def ensure_candidates(groups, items, organizer):
    from dinext_common.workflow_approval.lifecycle import is_engine_enabled
    workflow = get_workflow_name(DOCTYPE)
    if not is_engine_enabled() or not workflow:
        fail("APPROVAL_UNAVAILABLE", _("Booking approvals are not configured on this site."))
    for group in groups:
        if not candidates(group, organizer, items):
            fail("APPROVAL_UNAVAILABLE", _("No eligible approver is available for the booking."))


def resolve_approvers(doc, transition, provider, *, for_update=False):
    if provider != PROVIDER:
        return []
    organizer = frappe.db.get_value("DN Booking Request", doc.request, "organizer")
    return candidates(doc.approver_group, organizer, request_items(doc.request), for_update=for_update)


def recheck_candidates(transition):
    return transition.get("custom_approver_provider") == PROVIDER


def has_review_permission(doc, user=None, ptype="read", **kwargs):
    user = user or frappe.session.user
    if user == "Administrator":
        return True
    if ptype not in ("read", "select", "write") or not doc or not doc.request:
        return False
    organizer = frappe.db.get_value("DN Booking Request", doc.request, "organizer")
    return user in candidates(doc.approver_group, organizer, request_items(doc.request))


def review_query(user=None):
    # Keep review rows out of global lists. Assigned approvers use the Workflow Task projection.
    return "1=0" if (user or frappe.session.user) != "Administrator" else None


def start_reviews(request, groups, expiry):
    from dinext_common.workflow_approval.engine import reconcile_source
    for group in groups:
        review = insert(DOCTYPE, request=request, approver_group=group, workflow_state=WAITING, hold_until=expiry)
        if not reconcile_source(review, apply_automatic=False):
            fail("APPROVAL_UNAVAILABLE", _("Could not create a workflow task for the booking."))


def dependencies(doctype, name):
    if doctype != DOCTYPE:
        return []
    request = frappe.db.get_value(DOCTYPE, name, "request")
    if not request:
        return []
    versions = request_versions(request)
    source = [("DN Booking Request", request)]
    for version in versions:
        source.append(("DN Booking", version.booking))
        booking = frappe.get_doc("DN Booking", version.booking)
        source.extend(("DN Resource", i.resource) for i in version_items(version.name))
        source.extend(("DN Resource", i.resource) for i in version_items(booking.active_version))
    return source


def validate_vote(source, next_state):
    request = row("DN Booking Request", source.request)
    if request.status != "Pending Approval" or (request.hold_until and request.hold_until <= now()):
        fail("HOLD_EXPIRED", _("The booking hold has expired."))
    if frappe.session.user == request.organizer:
        frappe.throw(_("You cannot approve your own request."), frappe.PermissionError)


def validate_review(doc):
    if not frappe.flags.get("in_dinext_workflow_finalization"):
        frappe.throw(_("Use the Dinext approval task to decide this request."), frappe.PermissionError)
    before = doc.get_doc_before_save()
    if not before or any(doc.get(k) != before.get(k) for k in ("request", "approver_group", "hold_until")):
        frappe.throw(_("The approval source cannot be changed."), frappe.PermissionError)
    validate_vote(doc, doc.workflow_state)


def review_updated(doc):
    if frappe.flags.get(WRITE_FLAG) or doc.workflow_state not in (APPROVED, REJECTED):
        return
    if doc.workflow_state == REJECTED:
        finish_request(doc.request, "Rejected", user=frappe.session.user)
    else:
        reviews = query(DOCTYPE, "request", [doc.request], ["workflow_state"], lock=True)
        if reviews and all(r.workflow_state == APPROVED for r in reviews):
            finish_request(doc.request, "Approved", user=frappe.session.user)


def close_reviews(request):
    from dinext_common.workflow_approval.engine import reconcile_source
    for review in frappe.get_all(DOCTYPE, filters={"request": request, "workflow_state": WAITING}, pluck="name"):
        frappe.db.set_value(DOCTYPE, review, "workflow_state", CLOSED)
        reconcile_source(frappe.get_doc(DOCTYPE, review), apply_automatic=False)
