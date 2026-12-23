from datetime import datetime, timedelta
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_booking.access import Access
from dinext_booking.api.v1.resources import search
from dinext_booking.availability import covered
from dinext_booking.catalog import type_features, visible_resources
from dinext_booking.core import Conflict, actor, insert, iso
from dinext_booking.i18n import _
from dinext_booking.policies import check_window, defaults, effective, effective_many, rule_value
from dinext_booking.reporting import merge_seconds
from dinext_booking.tests.factories import grant, make_location, make_resource, make_user, make_policy


class TestRules(FrappeTestCase):
    def test_TIME_02_TIME_03_overlapping_hold_windows(self):
        from dinext_booking.core import intersects

        ten = datetime(2027,1,4,10)
        eleven = ten+timedelta(hours=1)
        intervals = [
            (ten-timedelta(minutes=1),ten+timedelta(microseconds=1),True),
            (ten+timedelta(minutes=15),ten+timedelta(minutes=30),True),
            (ten-timedelta(hours=1),eleven+timedelta(hours=1),True),
            (eleven,eleven+timedelta(minutes=1),False),
            (ten-timedelta(hours=1),ten,False),
        ]
        for start,end,expected in intervals:
            with self.subTest(start=start,end=end):
                self.assertEqual(intersects(ten,eleven,start,end),expected)

    def test_TIME_05_TIME_06_duration_and_horizon(self):
        policy={**defaults(),"timezone":"UTC","hours":[],"holiday_list":None,"min_minutes":30,"max_minutes":60,
                "advance_days":1}
        t=datetime(2027,1,4,10)
        today=t-timedelta(days=1)
        for minutes,expected in ((15,"DURATION"),(30,None),(60,None),(75,"DURATION")):
            with self.subTest(minutes=minutes):
                if expected:
                    with self.assertRaises(Conflict) as error:
                        check_window(t,t+timedelta(minutes=minutes),policy,clock=today)
                    self.assertEqual(error.exception.code,expected)
                else:
                    check_window(t,t+timedelta(minutes=minutes),policy,clock=today)
        with self.assertRaises(Conflict) as error:
            check_window(t+timedelta(minutes=15),t+timedelta(hours=1),policy,clock=today)
        self.assertEqual(error.exception.code,"HORIZON")

    def test_TIME_07_TIME_08_midnight_leap_day_and_closing(self):
        clock=datetime(2028,2,28,10)
        policy={**defaults(),"timezone":"UTC","hours":[],"holiday_list":None,"allow_cross_day":True}
        t=datetime(2028,2,29,23,30)
        until=datetime(2028,3,1,1)
        check_window(t,until,policy,clock=clock)
        with self.assertRaises(Conflict) as exc:
            check_window(t,until,{**policy,"allow_cross_day":False},clock=clock)
        self.assertEqual(exc.exception.code,"CROSS_DAY")
        policy["hours"]=[["Tuesday","09:00:00","12:00:00"],["Tuesday","13:00:00","17:30:00"]]
        with self.assertRaises(Conflict) as exc:
            check_window(datetime(2028,2,29,11,45),datetime(2028,2,29,13,15),policy,clock=clock)
        self.assertEqual(exc.exception.code,"OPENING_HOURS")

    def test_SERIES_09_SERIES_10_partial_assignment_release(self):
        first=datetime(2027,1,4,10)
        second=first+timedelta(hours=1)
        third=second+timedelta(hours=1)
        releases=[frappe._dict(starts_at=first,ends_at=second),frappe._dict(starts_at=second,ends_at=third)]
        self.assertTrue(covered(first,third,releases))
        self.assertFalse(covered(first,third,releases[:1]))
        self.assertFalse(covered(first-timedelta(minutes=1),third,releases))

    def test_CFG_08_CFG_09_policy_override_and_explicit_disable(self):
        frappe.set_user("Administrator")
        site=make_location()
        floor=make_policy(buffer_before=30,requires_check_in=True)
        site.default_policy=floor.name
        site.save(ignore_permissions=True)
        shared=make_resource(site.name)
        own=make_resource(site.name,policy=make_policy(buffer_before=0,requires_check_in=False).name)
        self.assertEqual(effective(shared)["buffer_before"],30)
        configured=effective(own,include_sources=True)
        self.assertEqual(configured["values"]["buffer_before"],0)
        self.assertFalse(configured["values"]["requires_check_in"])
        self.assertEqual(configured["sources"]["buffer_before"],own.policy)
        self.assertEqual(rule_value("buffer_after","Disable",""),0)
        self.assertFalse(rule_value("requires_check_in","Disable",""))
        binding = make_policy(buffer_before=15)
        insert("DN Policy Binding", company=site.company, booking_location=site.name,
               resource_type=shared.resource_type, policy=binding.name, enabled=1)
        scopes = {site.name: Access("Administrator").ancestors(site.name)}
        batch = effective_many([shared, own], scopes)
        self.assertEqual(batch, {shared.name: effective(shared), own.name: effective(own)})
        self.assertEqual(batch[shared.name]["buffer_before"], 15)
        self.assertEqual(batch[own.name]["buffer_before"], 0)

    def test_ACL_03_ACL_04_parent_map_filters_restricted_child(self):
        frappe.set_user("Administrator")
        first=make_location(group=True)
        child=make_location(parent=first.location)
        thing=make_resource(child.name)
        person=make_user("Booking User")
        with patch("dinext_booking.jobs.frappe.enqueue"):
            grant(person.name,first.name,"View","Book")
            self.assertIn(thing.name,[r.name for r in visible_resources(Access(person.name),first.name)])
            grant(person.name,child.name,"View",deny=True)
        self.assertNotIn(thing.name,[r.name for r in visible_resources(Access(person.name),first.name)])

    def test_CFG_06_custom_resource_features(self):
        frappe.set_user("Administrator")
        place=make_location()
        equipment=make_resource(place.name,capabilities=("Map","Handover","Features"))
        restricted = make_resource(place.name, category=equipment.resource_type)
        feature=insert("DN Resource Feature",display_name=frappe.generate_hash(length=12),
                       value_type="Integer",enabled=1)
        insert("DN Resource Type Feature",resource_type=equipment.resource_type,
               feature=feature.name,required=1,filterable=1)
        equipment.append("features",{"feature":feature.name,"value":"3"})
        equipment.description = "Adjustable height"
        equipment.save(ignore_permissions=True)
        restricted.append("features", {"feature": feature.name, "value": "5"})
        restricted.save(ignore_permissions=True)
        self.assertTrue(type_features(equipment.resource_type)[feature.name].filterable)

        person = make_user("Booking User")
        with patch("dinext_booking.jobs.frappe.enqueue"):
            grant(person.name, place.name, "View", "Book")
            insert("DN Booking Grant", subject_type="User", subject=person.name, booking_location=place.name,
                   resource=restricted.name, operation="View", effect="Deny", enabled=1)
        frappe.set_user(person.name)
        try:
            projected = search(place.name)
            [visible] = projected["resources"]
            self.assertEqual(visible["id"], equipment.name)
            self.assertEqual(visible["description"], "Adjustable height")
            self.assertEqual(visible["features"][0]["value"], 3)
            self.assertEqual([definition["id"] for definition in projected["filters"]], [feature.name])
            self.assertEqual(search(place.name, features={feature.name: 3})["resources"], [visible])
            self.assertEqual(search(place.name, features={feature.name: 5})["resources"], [])
        finally:
            frappe.set_user("Administrator")

    def test_I18N_05_resolves_the_same_key_in_two_contexts(self):
        frappe.set_user("Administrator")
        key = frappe.generate_hash(length=12)
        examples = {"Dinext Booking": "Мои ресурсы", "Synthetic workplace": "Кабинеты"}
        translations = []
        try:
            for context, label in examples.items():
                doc = frappe.get_doc({"doctype": "Translation", "language": "ru", "source_text": key,
                                      "translated_text": label, "context": context}).insert(ignore_permissions=True)
                translations.append(doc.name)
            self.assertEqual(_(key, lang="ru"), examples["Dinext Booking"])
            self.assertEqual(_(key, lang="ru", context="Synthetic workplace"), examples["Synthetic workplace"])
            self.assertEqual(_(key, lang="en"), key)
        finally:
            for name in translations:
                frappe.delete_doc("Translation", name, ignore_permissions=True)

    def test_VIEW_08_VIEW_09_merge_intervals(self):
        start=datetime(2027,1,4,10)
        mins=lambda value:start+timedelta(minutes=value)
        self.assertEqual(merge_seconds([]),0)
        self.assertEqual(merge_seconds([(mins(0),mins(30)),(mins(15),mins(45)),(mins(60),mins(75))]),3600)
