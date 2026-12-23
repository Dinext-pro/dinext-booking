"""Run SYS-07 and SYS-08 against the disposable, authenticated booking site."""

import json
import os
import re
from collections import defaultdict
from itertools import cycle
from math import ceil
from pathlib import Path
from uuid import uuid4

from locust import HttpUser, between, events, task
from locust.exception import StopUser

API = "/api/method/dinext_booking.api.v1."
HOST = "http://localhost:8000"
TIMEOUT = (3, 15)
TARGETS = {"Availability": 500, "Confirm one resource": 1000, "Confirm ten resources": 2000}
MINIMUM_SAMPLES = {"Availability": 50, "Confirm one resource": 30, "Confirm ten resources": 30, "Published plan": 20}

if os.environ.get("GITHUB_ACTIONS") != "true":
    raise RuntimeError("Use the disposable GitHub Actions booking bench.")

fixture = json.loads(Path(os.environ["DINEXT_BOOKING_LOAD_FIXTURE"]).read_text(encoding="utf-8"))
if fixture["dimensions"] != {"locations": 10, "resources": 5000, "users": 2000, "historical_items": 100000,
                             "map_objects": 500, "active_actors": 20}:
    raise RuntimeError("The load fixture does not match the accepted size profile.")
actors = iter(fixture["actors"])
latencies = defaultdict(list)
authenticated = set()


def interval():
    return {key: fixture[key] for key in ("starts_at", "ends_at")}


class BookingUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        if self.host != HOST:
            raise RuntimeError("The load run must target the disposable local CI site.")
        self.actor = next(actors)
        self.headers = {"Authorization": f"token {self.actor['token']}"}
        self.resource_groups = cycle(self.actor["resource_groups"])
        user = self._call("GET", "/api/method/frappe.auth.get_logged_user", "Authenticate",
                          lambda value: value == self.actor["user"])
        if user is None:
            raise StopUser()
        authenticated.add(user)

    def _call(self, method, path, name, accepts, **kwargs):
        with self.client.request(method, path, headers=self.headers, timeout=TIMEOUT, allow_redirects=False,
                                 catch_response=True, name=name, **kwargs) as response:
            try:
                body = response.json()
            except ValueError:
                body = {}
            if not isinstance(body, dict):
                body = {}
            if response.status_code != 200:
                error = body.get("booking_error") or {}
                code = error.get("code", "") if isinstance(error, dict) else ""
                safe_code = f" {code}" if isinstance(code, str) and re.fullmatch(r"[A-Z_]{1,40}", code) else ""
                response.failure(f"HTTP {response.status_code}{safe_code}")
                return None
            message = body.get("message")
            try:
                valid = accepts(message)
            except (AttributeError, KeyError, TypeError, ValueError):
                valid = False
            if not valid:
                response.failure("Response did not satisfy the booking scenario")
                return None
            return message

    @task(6)
    def availability(self):
        def valid(response):
            rows = response["resources"]
            return (
                len(rows) == len({row["id"] for row in rows}) == 500
                and all(row["location"] == self.actor["location"] and row["can_book"] for row in rows)
                and any(row["state"] == "free" for row in rows)
            )

        self._call("GET", API + "availability.get", "Availability", valid,
                   params={"location": self.actor["location"], **interval()})

    @task(2)
    def published_plan(self):
        self._call("GET", API + "maps.get_published", "Published plan", lambda result: (
            result["id"] == fixture["map_plan"] and result["status"] == "Published"
            and len(result["objects"]) == len({shape["resource"] for shape in result["objects"]}) == 500
        ), params={"location": fixture["map_location"]})

    @task(2)
    def reserve_single(self):
        self._reserve("Confirm one resource", next(self.resource_groups)[:1])

    @task(2)
    def reserve_bundle(self):
        self._reserve("Confirm ten resources", next(self.resource_groups))

    def _reserve(self, name, resources):
        data = {**interval(), "timezone": "UTC", "items": [{"resource": code} for code in resources]}
        result = self._call("POST", API + "bookings.create", name, lambda value: (
            value["status"] == "Confirmed" and len(value["bookings"]) == 1 and bool(value["request"])
        ), json={"data": data, "request_id": uuid4().hex})
        if result is None:
            return

        booking = result["bookings"][0]
        self._call("GET", API + "bookings.get", "Verify confirmed positions", lambda value: (
            value["status"] == "Confirmed" and value["own"]
            and len(value["items"]) == len(resources)
            and {item["resource"] for item in value["items"]} == set(resources)
            and all(item["status"] == "Confirmed" and item["mine"] for item in value["items"])
        ), params={"booking": booking})
        self._call("POST", API + "bookings.cancel", "Release booking", lambda value: (
            value["booking"] == booking and value["status"] == "Cancelled"
        ), json={"booking": booking, "request_id": uuid4().hex})


@events.request.add_listener
def _measure(name, response_time, exception, **kwargs):
    if name in MINIMUM_SAMPLES and exception is None:
        latencies[name].append(response_time)


@events.quitting.add_listener
def _gate(environment, **kwargs):
    observations = {}
    passed = len(authenticated) == fixture["dimensions"]["active_actors"] and not environment.stats.total.num_failures
    for name, minimum in MINIMUM_SAMPLES.items():
        values = sorted(latencies[name])
        p95 = values[ceil(0.95 * len(values)) - 1] if values else None
        target = TARGETS.get(name)
        accepted = len(values) >= minimum and (target is None or p95 <= target)
        passed = passed and accepted
        observations[name] = {"samples": len(values), "p95_ms": p95, "limit_ms": target, "passed": accepted}
    report = {"dataset": fixture["dimensions"], "authenticated_actors": len(authenticated),
              "failed_requests": environment.stats.total.num_failures, "observations": observations, "passed": passed}
    Path(os.environ["DINEXT_BOOKING_LOAD_REPORT"]).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if not passed:
        environment.process_exit_code = 1
