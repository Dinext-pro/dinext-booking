import re

import frappe
from dinext_booking.i18n import _
from frappe.model.document import Document

from .core import WRITE_FLAG, digest, tz
from .policies import rule_value, seconds_in_day

CODE = re.compile(r"^[\w][\w. -]{0,99}$")


def unique_rows(rows, key):
    names = [row.get(key) for row in rows]
    if len(set(names)) != len(names):
        frappe.throw(_("Remove duplicate entries."))


class BookingDocument(Document):
    def validate(self):
        self._require_command()

    def on_trash(self):
        self._require_command()

    @staticmethod
    def _require_command():
        if not frappe.flags.get(WRITE_FLAG):
            frappe.throw(_("Use a booking operation to change this record."), frappe.PermissionError)


class ReviewDocument(BookingDocument):
    def validate(self):
        if not frappe.flags.get(WRITE_FLAG):
            from .approvals import validate_review
            validate_review(self)

    def on_update(self):
        from .approvals import review_updated
        review_updated(self)


class ConfigurationDocument(Document):
    def validate(self):
        validators = {
            "DN Booking Settings": self._settings,
            "DN Booking Location": self._location,
            "DN Resource Type": self._type,
            "DN Resource": self._resource,
            "DN Booking Policy": self._policy,
            "DN Policy Binding": self._binding,
            "DN Booking Grant": self._grant,
            "DN Resource Feature": self._feature,
            "DN Resource Type Feature": self._feature_mapping,
            "DN Resource Compatibility": self._compatibility,
        }
        validate = validators.get(self.doctype)
        if validate:
            validate()

    def _settings(self):
        pairs = [(item.role, item.operation) for item in self.role_actions]
        if len(pairs) != len(set(pairs)):
            frappe.throw(_("A role operation is listed more than once."))
        if not all(getattr(self, name) > 0 for name in (
            "upload_limit_mb", "pdf_page_limit", "raster_max_side",
            "max_draft_objects", "scheduler_batch", "command_retention_days", "outbox_retention_days",
        )):
            frappe.throw(_("Limits must be greater than zero."))

    def _location(self):
        if self.timezone:
            tz(self.timezone)
        old = self.get_doc_before_save()
        if old and old.active_floor_plan != self.active_floor_plan and not frappe.flags.get(WRITE_FLAG):
            frappe.throw(_("Publish plans through the plan editor."), frappe.PermissionError)
        if self.privacy_mode == "Allowed Groups" and not self.occupant_group:
            frappe.throw(_("Select a group that can see occupants."))

    def _type(self):
        unique_rows(self.capabilities, "capability")
        present = {row.capability for row in self.capabilities}
        if {"Transfer", "Relocation"} & present and "Handover" not in present:
            frappe.throw(_("Transfer and relocation require equipment handover."))
        if "QR" in present and not {"Check In", "Handover"} & present:
            frappe.throw(_("QR requires check-in or equipment handover."))

    def _feature(self):
        unique_rows(self.values, "value")
        if self.value_type in {"Choice", "Multiple Choice"} and not self.values:
            frappe.throw(_("Add options for the selected characteristic type."))

    def _feature_mapping(self):
        if frappe.db.exists(self.doctype, {
            "resource_type": self.resource_type, "feature": self.feature, "name": ("!=", self.name or ""),
        }):
            frappe.throw(_("This characteristic is already assigned to the resource type."))

    def _resource(self):
        from .catalog import capabilities, coerce_feature, type_features
        if not CODE.fullmatch(self.resource_code or ""):
            frappe.throw(_("Enter a resource code with letters, numbers, spaces, dots, hyphens or underscores."))
        flags = capabilities(self.resource_type)
        if self.capacity is not None and self.capacity < 0:
            frappe.throw(_("Capacity cannot be negative."))
        if self.asset and "Asset" not in flags:
            frappe.throw(_("Enable asset links for this resource type."))
        allowed = type_features(self.resource_type)
        unique_rows(self.features, "feature")
        seen = {f.feature for f in self.features}
        if any(info.required and f not in seen for f, info in allowed.items()):
            frappe.throw(_("Enter all required resource characteristics."))
        for field in self.features:
            if field.feature not in allowed:
                frappe.throw(_("This characteristic is not available for the resource type."))
            coerce_feature(allowed[field.feature], field.value)
        old = self.get_doc_before_save()
        if old and any(old.get(key) != self.get(key) for key in ("qr_token", "current_location", "current_holder")):
            if not frappe.flags.get(WRITE_FLAG):
                frappe.throw(_("Use a booking operation to change custody or QR details."), frappe.PermissionError)
        if not self.qr_token:
            self.qr_token = frappe.generate_hash(length=32)

    def _policy(self):
        unique_rows(self.rules, "setting")
        unique_rows(self.approval_groups, "user_group")
        for rule in self.rules:
            rule_value(rule.setting, rule.mode, rule.value)
        for window in self.hours:
            if not 0 <= seconds_in_day(window.opens_at) < seconds_in_day(window.closes_at) <= 86400:
                frappe.throw(_("Opening time must precede closing time."))

    def _binding(self):
        if self.resource and (self.company or self.booking_location or self.resource_type):
            frappe.throw(_("Select either a resource or a wider policy scope."))
        self.scope_key = digest([self.company or "", self.booking_location or "",
                                 self.resource_type or "", self.resource or ""])

    def _grant(self):
        if self.valid_from and self.valid_until and self.valid_from >= self.valid_until:
            frappe.throw(_("Permission expiration must be after its start."))
        if self.resource and self.resource_type:
            frappe.throw(_("Select either a specific resource or a resource type."))

    def _compatibility(self):
        if self.min_items < 0 or self.max_items < 0 or (self.max_items and self.min_items > self.max_items):
            frappe.throw(_("Choose a valid quantity range for the add-on resource."))
        if self.preparation_minutes < 0 or self.return_minutes < 0:
            frappe.throw(_("Preparation and return times cannot be negative."))
