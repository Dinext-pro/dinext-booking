"""Run acceptance load checks against an explicitly seeded synthetic site."""

from datetime import datetime, timedelta, timezone
import json
import os
from uuid import uuid4

from locust import HttpUser, between, events, task

API = "/api/method/dinext_booking.api.v1."
fixture = json.loads(os.environ["DINEXT_BOOKING_LOAD_FIXTURE"])
if not fixture["location"].startswith("_Test Booking Location "):
    raise RuntimeError("Use a synthetic Booking location.")


class BookingUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        self.token = fixture["token"]
        self.headers = {"Authorization": f"token {self.token}"}
        day = (datetime.now(timezone.utc) + timedelta(days=2)).replace(hour=10,minute=0,second=0,microsecond=0)
        self.start = day.isoformat()
        self.end = (day+timedelta(hours=1)).isoformat()

    @task(12)
    def availability(self):
        self.client.get(API + "availability.get", params={"location":fixture["location"],"starts_at":self.start,
                          "ends_at":self.end}, headers=self.headers, name="Availability")

    @task(3)
    def published_plan(self):
        self.client.get(API + "maps.get_published", params={"location":fixture["location"]},
                        headers=self.headers, name="Published Plan")

    @task(1)
    def reserve(self):
        items = [{"resource":r} for r in fixture.get("resources",())[:10]]
        if not items:
            return
        plan = {"starts_at":self.start,"ends_at":self.end,"timezone":"UTC","items":items}
        with self.client.post(API+"bookings.create", headers=self.headers, catch_response=True,
                              json={"data":plan,"request_id":str(uuid4())}, name="Reserve") as response:
            if response.status_code == 409 and response.json().get("booking_error",{}).get("code") in {"BUSY","HELD"}:
                response.success()
                return
            if response.ok:
                booking = response.json()["message"]["bookings"][0]
                self.client.post(API+"bookings.cancel",headers=self.headers,name="Release",
                                 json={"booking":booking,"request_id":str(uuid4())})


@events.quitting.add_listener
def _slo(environment, **kwargs):
    targets={"Availability":500,"Reserve":2000}
    for entry in environment.stats.entries.values():
        if entry.name in targets and entry.get_response_time_percentile(0.95) > targets[entry.name]:
            environment.process_exit_code = 1
