"""Integration tests for the 15-minute activity check (garmin_sync/activity_poll.py,
docs/adr/0014, issue #58). Needs TEST_DATABASE_URL: see conftest.py.
"""

from __future__ import annotations

import datetime as dt

import pytest
from garminconnect import GarminConnectAuthenticationError

from garmin_sync import activity_poll, sync_requests

pytestmark = pytest.mark.db

TODAY = dt.date(2026, 12, 5)
NOON = dt.datetime(2026, 12, 5, 12, 0)


class FakeGarmin:
    def __init__(self, activities=None):
        self.activities = activities if activities is not None else [
            {"activityId": 21, "activityName": "Easy run", "startTimeLocal": "2026-12-05 12:30:00",
             "activityType": {"typeKey": "treadmill_running"}, "distance": 8000.0, "duration": 2712.0},
        ]
        self.calls = []

    def get_activities_by_date(self, start, end, sortorder=None):
        self.calls.append(("activities", start, end))
        return self.activities

    def get_activity_splits(self, activity_id):
        self.calls.append(("splits", activity_id))
        return {"lapDTOs": [{"lapIndex": 0, "distance": 1000.0}]}


def log_rows(admin, kind="poll"):
    return admin.execute("SELECT * FROM sync_log WHERE kind = %s ORDER BY id", (kind,)).fetchall()


def test_new_activity_is_stored_and_announced(admin, service):
    garmin = FakeGarmin()
    result = activity_poll.poll(service, lambda: garmin, TODAY)
    assert result.status == "ok" and [a["activityId"] for a in result.new] == [21]
    assert result.lines() == ["🏃 New activity: Easy run (8.0 km, 45 min)"]
    assert garmin.calls == [("activities", "2026-12-05", "2026-12-05"), ("splits", "21")]
    assert admin.execute("SELECT count(*) AS n FROM laps WHERE activity_id = 21").fetchone()["n"] == 1
    assert [(r["status"], r["detail"]) for r in log_rows(admin)] == [("ok", "1 new")]


def test_known_activity_not_announced_again_and_no_lap_call(admin, service):
    activity_poll.poll(service, lambda: FakeGarmin(), TODAY)
    garmin = FakeGarmin()
    garmin.activities[0]["activityName"] = "Renamed in the app"
    result = activity_poll.poll(service, lambda: garmin, TODAY)
    assert result.new == [] and result.lines() == [] and result.seen == 1
    assert ("splits", "21") not in garmin.calls
    assert admin.execute("SELECT name FROM activities").fetchone()["name"] == "Renamed in the app"


def test_due_every_15_minutes_inside_the_window(admin, service):
    assert activity_poll.due(service, NOON)                                  # never checked
    assert not activity_poll.due(service, dt.datetime(2026, 12, 5, 5, 59))  # before 06:00
    assert not activity_poll.due(service, dt.datetime(2026, 12, 5, 23, 0))   # from 23:00
    activity_poll.poll(service, lambda: FakeGarmin([]), TODAY)
    assert not activity_poll.due(service, NOON)
    admin.execute("UPDATE sync_log SET run_at = now() - interval '16 minutes'")
    assert activity_poll.due(service, NOON)


def test_served_fetch_request_counts_as_a_check(admin, agent, service):
    agent.execute("INSERT INTO sync_requests (note) VALUES ('now')")
    fetch = sync_requests.handle(service, lambda: FakeGarmin(), TODAY)
    admin.execute("INSERT INTO sync_log (kind, status) VALUES ('fetch', %s)", (fetch.status,))
    assert not activity_poll.due(service, NOON)


def test_garmin_error_recorded_not_raised(admin, service):
    class Broken(FakeGarmin):
        def get_activities_by_date(self, *a, **k):
            raise ConnectionError("Garmin is down")
    result = activity_poll.poll(service, lambda: Broken(), TODAY)
    assert result.status == "error" and "Garmin is down" in result.detail and result.lines() == []
    assert [r["status"] for r in log_rows(admin)] == ["error"]
    assert not activity_poll.due(service, NOON)  # errors wait 15 minutes too


def test_auth_error_stops_the_run(admin, service):
    class Expired(FakeGarmin):
        def get_activities_by_date(self, *a, **k):
            raise GarminConnectAuthenticationError("expired")
    with pytest.raises(GarminConnectAuthenticationError):
        activity_poll.poll(service, lambda: Expired(), TODAY)
    assert log_rows(admin) == []


def test_dry_run(service):
    assert activity_poll.dry_run(service, NOON) == ["would check today's activities"]
    assert activity_poll.dry_run(service, dt.datetime(2026, 12, 5, 23, 30)) == []
