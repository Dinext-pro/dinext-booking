import frappe
from frappe.utils import cint

from dinext_booking.access import Access
from dinext_booking.core import actor
from dinext_booking.maps import service


@frappe.whitelist(methods=["GET"])
def get_published(location: str):
    return service.published(Access(actor()), location)


@frappe.whitelist(methods=["GET"])
def get_background(plan: str, editor: int = 0):
    service.get_background(Access(actor()), plan, bool(cint(editor)))


@frappe.whitelist(methods=["GET"])
def list_drafts(location: str):
    return service.drafts(Access(actor()), location)


@frappe.whitelist(methods=["GET"])
def get_editor(plan: str):
    return service.plan_projection(frappe.get_doc("DN Floor Plan", plan), Access(actor()), editor=True)


@frappe.whitelist(methods=["POST"])
def create_draft(location: str, label: str | None = None):
    return service.start_draft(Access(actor()), location, label)


@frappe.whitelist(methods=["POST"])
def save_draft(plan: str, revision: int, objects, layers=None):
    return service.save_draft(Access(actor()), plan, revision, objects, layers)


@frappe.whitelist(methods=["POST"])
def upload(plan: str, revision: int, page: int = 1):
    return service.upload(Access(actor()), plan, revision, frappe.request.files.get("file"), page)


@frappe.whitelist(methods=["POST"])
def publish(plan: str, revision: int, restore: int = 0):
    return service.publish(Access(actor()), plan, revision, restore=bool(cint(restore)))
