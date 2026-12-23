"""Retry a committed synthetic delivery in a replacement worker on an isolated queue."""

import json
import os
import subprocess
import sys
from contextlib import nullcontext
from datetime import datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import frappe
from frappe.utils.background_jobs import execute_job, generate_qname, get_redis_conn
from redis.exceptions import ConnectionError as RedisConnectionError
from rq import Queue, Worker

from dinext_booking import notifications, reservations
from dinext_booking.core import change, now
from dinext_booking.i18n import _
from dinext_booking.tests.factories import grant, make_location, make_resource, make_user, request
from dinext_booking.tests.integration_fixtures import token

SITE = os.environ.get("FRAPPE_SITE", "localhost")


def open_site():
    frappe.init(SITE)
    frappe.connect()
    frappe.set_user("Administrator")
    if not frappe.conf.allow_tests:
        raise RuntimeError("This check requires a site with allow_tests enabled")


def worker(queue, delivery, clock, fail_delivery):
    open_site()
    conn = get_redis_conn()
    frappe.destroy()
    get_all = frappe.get_all

    def scoped_outbox(doctype, *args, **kwargs):
        if doctype == "DN Booking Outbox":
            kwargs["filters"] = {**kwargs["filters"], "name": delivery}
        return get_all(doctype, *args, **kwargs)

    transport = (patch.object(notifications, "_send", side_effect=ConnectionError("Synthetic transport outage"))
                 if fail_delivery else nullcontext())
    with (patch("frappe.get_all", side_effect=scoped_outbox), patch("frappe.log_error"), transport,
          patch.object(notifications, "now", return_value=datetime.fromisoformat(clock))):
        Worker([queue], connection=conn).work(burst=True)


def cleanup(records):
    frappe.set_user("Administrator")
    booking = records.get("booking")
    recipient = records.get("recipient")
    if booking:
        for doctype in ("DN Booking Outbox", "DN Booking Log", "DN Booking Item", "DN Booking Version"):
            frappe.db.delete(doctype, {"booking": booking})
        frappe.db.delete("DN Booking", {"name": booking})
    if recipient:
        for doctype in ("DN Booking Request", "DN Booking Command", "Notification Log"):
            key = {"DN Booking Request": "organizer", "DN Booking Command": "actor",
                   "Notification Log": "for_user"}[doctype]
            frappe.db.delete(doctype, {key: recipient})
    if records.get("location"):
        frappe.db.delete("DN Booking Grant", {"booking_location": records["location"]})
    with patch("frappe.enqueue"):
        for doctype, key in (("DN Resource", "resource"), ("DN Resource Type", "category"),
                             ("DN Booking Location", "location"), ("Location", "physical_location"),
                             ("User", "recipient")):
            if key in records and frappe.db.exists(doctype, records[key]):
                frappe.delete_doc(doctype, records[key], ignore_permissions=True, force=True)
    frappe.db.commit()


def main():
    open_site()
    queue = Queue(generate_qname("booking-restart-" + uuid4().hex), connection=get_redis_conn())
    records, jobs = {}, []

    def enqueue():
        job = queue.enqueue_call(execute_job, kwargs={
            "site": SITE, "method": "dinext_booking.notifications.drain", "event": None,
            "job_name": "Booking synthetic recovery", "kwargs": {}, "user": "Administrator",
        }, timeout=30)
        jobs.append(job)
        return job

    def run_worker(delivery, clock, *, fail_delivery=False):
        subprocess.run([sys.executable, "-m", __spec__.name, "worker", queue.name, delivery,
                        clock.isoformat(), str(int(fail_delivery))], check=True, timeout=45)

    broker_attempts = []

    def unavailable_broker(method, **kwargs):
        if method == "dinext_booking.notifications.drain":
            broker_attempts.append(method)
            raise RedisConnectionError("Synthetic queue broker outage")

    try:
        with (patch("frappe.enqueue", side_effect=unavailable_broker),
              patch.object(notifications, "channels", return_value=[("Desk", None)])):
            location = make_location()
            records.update(location=location.name, physical_location=location.location)
            resource = make_resource(location.name)
            records.update(resource=resource.name, category=resource.resource_type)
            user = make_user("Booking Coordinator", lang="ru")
            records["recipient"] = user.name
            grant(user.name, location.name, "View", "Book")
            frappe.set_user(user.name)
            booking = reservations.create(request(resource.name), token())["bookings"][0]
            records["booking"] = booking
            due = (now() + timedelta(hours=2)).replace(microsecond=0)
            delivery = frappe.db.get_value("DN Booking Outbox", {
                "booking": booking, "recipient": user.name, "event": "Confirmed",
            }, "name")
            assert delivery and not broker_attempts
            change("DN Booking Outbox", delivery, next_attempt_at=due)
        frappe.set_user("Administrator")
        frappe.db.commit()
        assert broker_attempts == ["dinext_booking.notifications.drain"]
        assert frappe.db.get_value("DN Booking", booking, "status") == "Confirmed"
        assert frappe.db.get_value("DN Booking Outbox", delivery, "status") == "Pending"
        frappe.db.commit()
        first = enqueue()
        run_worker(delivery, due, fail_delivery=True)
        assert first.get_status(refresh=True) == "finished"
        pending = frappe.get_doc("DN Booking Outbox", delivery)
        assert pending.status == "Pending" and pending.attempts == 1
        assert not frappe.db.exists("Notification Log", {"for_user": user.name})
        frappe.db.commit()
        assert queue.count == 0
        retry = enqueue()
        repeated = enqueue()
        run_worker(delivery, pending.next_attempt_at)
        assert retry.get_status(refresh=True) == repeated.get_status(refresh=True) == "finished"
        final = frappe.get_doc("DN Booking Outbox", delivery)
        messages = frappe.get_all("Notification Log", filters={"for_user": user.name}, pluck="subject")
        assert final.status == "Sent" and final.attempts == 1
        assert messages == [_("Your booking was confirmed.", lang="ru")]
        assert frappe.db.get_value("DN Booking", booking, "status") == "Confirmed"
        print(json.dumps({
            "case": "SYS-09", "site": SITE, "queue": queue.name,
            "broker_failed_after_commit": True,
            "first_worker_exit": str(first.get_status()), "outbox_before_restart": pending.status,
            "attempts_before_restart": pending.attempts, "second_worker_exit": str(retry.get_status()),
            "rerun": str(repeated.get_status()), "outbox_after_restart": final.status,
            "localized_notifications": messages, "booking": "Confirmed",
        }, ensure_ascii=False), flush=True)
    finally:
        frappe.db.rollback()
        try:
            cleanup(records)
        finally:
            for job in jobs:
                job.delete()
            queue.delete(delete_jobs=True)
            frappe.destroy()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        _, mode, queue, delivery, clock, fail = sys.argv
        if mode != "worker":
            raise ValueError("Expected the synthetic worker command")
        worker(queue, delivery, clock, fail == "1")
    else:
        main()
