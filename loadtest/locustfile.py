"""Locust load test for MediLink: 500 hospitals, 50 concurrent requests, latency tracking.

Run headless:
    locust -f loadtest/locustfile.py --host http://localhost:8000 \
        --users 50 --spawn-rate 10 --run-time 2m --headless
"""

from __future__ import annotations

import os
import random
import time
from uuid import uuid4

from locust import HttpUser, between, events, task

DEFAULT_BEARER_TOKEN = os.getenv("MEDILINK_LOADTEST_JWT", "")
HOSPITAL_POOL_SIZE = int(os.getenv("MEDILINK_LOADTEST_HOSPITALS", "500"))

# Deterministic pool of 500 hospital IDs (overridable via MEDILINK_HOSPITAL_IDS_CSV)
_csv_ids = os.getenv("MEDILINK_HOSPITAL_IDS_CSV", "")
if _csv_ids.strip():
    HOSPITAL_IDS = [h.strip() for h in _csv_ids.split(",") if h.strip()]
else:
    HOSPITAL_IDS = [str(uuid4()) for _ in range(HOSPITAL_POOL_SIZE)]

RESOURCES = [
    ("medicine", "Cisplatin 50mg"),
    ("medicine", "Paclitaxel 100mg"),
    ("blood", "O-Negative Packed RBC"),
    ("bed", "Oncology ICU Ventilator Bed"),
    ("equipment", "Portable Infusion Pump"),
]


class HospitalNodeUser(HttpUser):
    """Simulates verified hospital nodes raising and answering urgent resource requests."""

    wait_time = between(0.2, 1.0)

    def on_start(self) -> None:
        self.hospital_id = random.choice(HOSPITAL_IDS)
        self.headers = {}
        if DEFAULT_BEARER_TOKEN:
            self.headers["Authorization"] = f"Bearer {DEFAULT_BEARER_TOKEN}"

    @task(3)
    def raise_and_measure_broadcast_latency(self) -> None:
        """Raise an emergency request and track PostGIS + broadcast end-to-end latency."""
        resource_type, resource_name = random.choice(RESOURCES)
        urgency = random.choice(["critical", "medium", "low"])
        started = time.perf_counter()

        with self.client.post(
            "/api/v1/requests",
            name="POST /api/v1/requests [broadcast]",
            headers=self.headers,
            json={
                "hospital_id": self.hospital_id,
                "resource_type": resource_type,
                "resource_name": resource_name,
                "quantity": random.randint(1, 5),
                "urgency": urgency,
            },
            catch_response=True,
        ) as resp:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            if resp.status_code == 201:
                resp.success()
                request_id = resp.json().get("id")
                events.request.fire(
                    request_type="BROADCAST",
                    name=f"broadcast.{urgency}.latency",
                    response_time=elapsed_ms,
                    response_length=len(resp.content),
                    exception=None,
                )
                if request_id:
                    self.client.get(
                        f"/api/v1/requests/{request_id}",
                        name="GET /api/v1/requests/{id}",
                        headers=self.headers,
                    )
            else:
                resp.failure(f"Unexpected status {resp.status_code}: {resp.text[:120]}")

    @task(2)
    def poll_nearby_open_requests(self) -> None:
        """Poll incoming requests feed sorted by PostGIS ST_Distance."""
        self.client.get(
            "/api/v1/requests",
            name="GET /api/v1/requests [feed]",
            headers=self.headers,
            params={
                "status": "open",
                "for_hospital_id": self.hospital_id,
                "exclude_hospital_id": self.hospital_id,
                "limit": 50,
            },
        )
