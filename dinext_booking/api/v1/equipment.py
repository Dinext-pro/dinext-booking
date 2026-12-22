import frappe
from frappe.utils import cint
from dinext_booking.core import actor, command

from dinext_booking.equipment import handover
from dinext_booking.core import iso, json_value

def _process(item, request_id, action, **kwargs):
    who = actor()
    return command(action, who, request_id, [item, kwargs], lambda: handover(item, who, action, **kwargs))

@frappe.whitelist(methods=["POST"])
def issue(item: str, request_id: str, beneficiary=None, location=None, place=None, note=None):
    return _process(item, request_id, "Issue", beneficiary=beneficiary, location=location, place=place, note=note)

@frappe.whitelist(methods=["POST"])
def transfer(item: str, request_id: str, beneficiary=None, location=None, place=None, note=None):
    return _process(item, request_id, "Transfer" if beneficiary else "Move", beneficiary=beneficiary,
                    location=location, place=place, note=note)

@frappe.whitelist(methods=["POST"])
def return_items(items, request_id: str, location=None, note=None, condition: str = "Return"):
    who = actor()
    targets = json_value(items, expected=list)
    if condition not in ("Return", "Damage", "Lost"):
        frappe.throw(frappe._("Choose a valid equipment operation."))
    if not targets or len(targets) > 100 or len(targets) != len(set(targets)):
        frappe.throw(frappe._("Select distinct equipment positions."))
    return command("return_items", who, request_id, [targets, location, note, condition],
                   lambda: [handover(item, who, condition, location=location, note=note) for item in sorted(targets)])

@frappe.whitelist(methods=["GET"])
def list_my():
    who = actor()
    resources = frappe.get_all("DN Resource", filters={"current_holder": who}, pluck="name")
    if not resources:
        return []
    rows = frappe.get_all("DN Booking Item", filters={"resource": ("in", resources),
                               "status": ("in", ["Issued", "Overdue"])},
                          fields=["name", "resource", "booking", "ends_at", "status"], limit=100)
    return [{"item": r.name, "resource": r.resource, "booking": r.booking,
             "return_by": iso(r.ends_at), "status": r.status} for r in rows]
