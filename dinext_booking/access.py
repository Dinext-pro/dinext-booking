"""Scoped functional grants independent of resource labels and Employee."""

from functools import cached_property

import frappe
from dinext_booking.i18n import _
from frappe.utils import getdate

from .core import now
from .policies import locations

CONFIG_ROLE = "Booking Administrator"


class Access:
    def __init__(self, user):
        self.user = user
        self._ancestors = {}

    def ancestors(self, location):
        if location not in self._ancestors:
            self._ancestors[location] = locations(location)
        return self._ancestors[location]

    @cached_property
    def subjects(self):
        roles = frappe.get_roles(self.user)
        groups = frappe.get_all("User Group Member", filters={"user": self.user}, pluck="parent")
        membership = {"User": {self.user}, "Role": set(roles), "User Group": set(groups)}
        if "hrms" in frappe.get_installed_apps() or frappe.db.exists("DocType", "Employee"):
            records = frappe.get_all("Employee", filters={"user_id": self.user, "status": "Active"},
                                     fields=["name", "company", "department", "branch"])
            for kind, key in (("Employee", "name"), ("Company", "company"),
                              ("Department", "department"), ("Branch", "branch")):
                membership[kind] = {row[key] for row in records if row[key]}
        if "dinext_projects" in frappe.get_installed_apps():
            from .integrations.projects import my_projects
            membership["Project"] = my_projects(self.user)
        return membership

    @cached_property
    def is_config_admin(self):
        return self.user == "Administrator" or CONFIG_ROLE in self.subjects["Role"]

    @cached_property
    def operations(self):
        if self.user == "Administrator":
            return None
        configuration = frappe.get_cached_doc("DN Booking Settings")
        return {item.operation for item in configuration.role_actions if item.role in self.subjects["Role"]}

    @cached_property
    def grants(self):
        subjects = {kind: members for kind, members in self.subjects.items() if members}
        active = []
        for rule in frappe.get_all("DN Booking Grant", filters={
            "enabled": 1, "subject_type": ("in", list(subjects)),
            "subject": ("in", set().union(*subjects.values())),
        }, fields=[
            "subject_type", "subject", "operation", "booking_location", "resource_type", "resource",
            "effect", "include_children", "valid_from", "valid_until",
        ]):
            if rule.subject in self.subjects.get(rule.subject_type, ()):
                active.append(rule)
        return active

    @cached_property
    def site_constraints(self):
        from frappe.core.doctype.user_permission.user_permission import get_user_permissions
        records = get_user_permissions(self.user)
        return [r for r in records.get("Location", ()) if (
            not r.get("applicable_for") or r.get("applicable_for") in (
                "DN Booking Location", "DN Resource", "DN Booking Item",
            )
        )]

    def can(self, operation, location=None, resource=None, *, ancestors=None):
        if not self.user or self.user == "Guest":
            return False
        if self.operations is not None and operation not in self.operations:
            return False
        profile = ancestors if ancestors is not None else self.ancestors(location)
        hierarchy = [item.name for item in profile]
        if any(not item.enabled for item in profile) and operation not in {"Manage Resources", "Edit Map", "Publish Map"}:
            return False
        if location and self.site_constraints:
            physical = frappe.get_cached_value("DN Booking Location", location, "location")
            if not any(rule.get("doc") == physical for rule in self.site_constraints):
                return False
        granted = self.user == "Administrator" or self.is_config_admin
        clock = now()
        for rule in self.grants:
            if rule.operation != operation:
                continue
            if rule.valid_from and rule.valid_from > clock or rule.valid_until and rule.valid_until <= clock:
                continue
            if rule.booking_location and not (rule.booking_location == location or
                                              rule.include_children and rule.booking_location in hierarchy):
                continue
            if rule.resource_type and (not resource or rule.resource_type != resource.resource_type):
                continue
            if rule.resource and (not resource or rule.resource != resource.name):
                continue
            if rule.effect == "Deny":
                return False
            granted = True
        return granted

    def require(self, operation, location=None, resource=None, *, ancestors=None):
        if not self.can(operation, location, resource, ancestors=ancestors):
            frappe.throw(_("You do not have access to this operation or location."), frappe.PermissionError)

    def permitted_resources(self, operation, resources):
        if not resources or not self.user or self.user == "Guest":
            return set()
        if self.operations is not None and operation not in self.operations:
            return set()
        rules = [rule for rule in self.grants if rule.operation == operation]
        if any(rule.valid_from or rule.valid_until for rule in rules):
            return {resource.name for resource in resources if self.can(operation, resource.booking_location, resource)}

        explicit = {rule.resource for rule in rules if rule.resource}
        decisions, permitted = {}, set()
        for resource in resources:
            key = (resource.booking_location, resource.resource_type, resource.name if resource.name in explicit else None)
            if key not in decisions:
                decisions[key] = self.can(operation, resource.booking_location, resource)
            if decisions[key]:
                permitted.add(resource.name)
        return permitted

    def names_visible(self, resource):
        return (self.can("View Occupants", resource.booking_location, resource)
                and self.in_occupant_scope(resource.booking_location))

    def in_occupant_scope(self, location):
        profile = frappe.get_cached_doc("DN Booking Location", location)
        if profile.privacy_mode == "Allowed Groups":
            return profile.occupant_group in self.subjects["User Group"]
        return profile.privacy_mode == "Internal Team" and profile.company in self.subjects.get("Company", ())

    def same_occupant_scope(self, resource, other_user):
        return Access(other_user).in_occupant_scope(resource.booking_location)
