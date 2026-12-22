"""Exercise simultaneous writes with independent committed MariaDB transactions."""

from multiprocessing import get_context
from queue import Empty

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_booking.core import Conflict
from dinext_booking.tests.ui_test_helpers import seed, cleanup


def _attempt(site, sites_path, user, payload, start, results):
    frappe.init(site=site, sites_path=sites_path, force=True)
    frappe.connect()
    frappe.flags.in_test = True
    frappe.set_user(user)
    try:
        from dinext_booking.reservations import create
        start.wait(timeout=30)
        result = create(payload, frappe.generate_hash(length=22))
        frappe.db.commit()
        results.put(("ok", result["bookings"][0]))
    except Conflict as exc:
        frappe.db.rollback()
        results.put(("conflict", exc.code))
    except Exception as exc:
        frappe.db.rollback()
        results.put(("error", f"{type(exc).__name__}: {exc}"))
    finally:
        frappe.destroy()


class TestConcurrentBooking(FrappeTestCase):
    def test_RACE_01_independent_site_connections(self):
        frappe.set_user("Administrator")
        fixture = seed()
        from dinext_booking.tests.factories import grant
        grant(fixture["restricted"], fixture["location"], "View", "Book")
        frappe.db.commit()
        ctx = get_context("spawn")
        barrier = ctx.Barrier(2)
        out = ctx.Queue()
        payload={"timezone":"UTC","starts_at":fixture["starts_at"],"ends_at":fixture["ends_at"],
                 "items":[{"resource":fixture["resource"]}]}
        processes = [ctx.Process(target=_attempt, args=(
            frappe.local.site, frappe.local.sites_path, fixture[key], payload, barrier, out
        )) for key in ("portal","restricted")]
        try:
            for worker in processes:
                worker.start()
            results = [out.get(timeout=45) for _ in processes]
            for worker in processes:
                worker.join(timeout=10)
                self.assertEqual(worker.exitcode,0)
            frappe.db.rollback()
            self.assertCountEqual([state for state,_ in results], ["ok","conflict"], results)
            self.assertEqual(frappe.db.count("DN Booking Item", {"resource":fixture["resource"],"status":"Confirmed"}),1)
        finally:
            for worker in processes:
                if worker.is_alive():
                    worker.terminate()
                if worker.pid:
                    worker.join(timeout=10)
            frappe.db.rollback()
            cleanup(fixture)
            frappe.db.commit()
