"""Integration tests for fetch requests (garmin_sync/sync_requests.py,
issue #53): the agent's insert-only grant, the 10-minute limit, and the
fetch itself with a fake Garmin. Needs TEST_DATABASE_URL: see conftest.py.
"""

from __future__ import annotations

import datetime as dt

import psycopg
import pytest
from garminconnect import GarminConnectAuthenticationError

from garmin_sync import sync_requests
from garmin_sync.auth import LoginFailed, lazy_login

pytestmark = pytest.mark.db

TODAY = dt.date(2026, 12, 4)


class FakeGarmin:
    def __init__(self, activities=None):
        self.activities = activities if activities is not None else [
            {"activityId": 11, "activityName": "Lunch run", "startTimeLocal": "2026-12-04 12:30:00",
             "activityType": {"typeKey": "running"}, "distance": 8000.0},
        ]
        self.calls = []

    def get_activities_by_date(self, start, end, sortorder=None):
        self.calls.append(("activities", start, end))
        return self.activities

    def get_activity_splits(self, activity_id):
        self.calls.append(("splits", activity_id))
        return {"lapDTOs": [{"lapIndex": 0, "distance": 1000.0}, {"lapIndex": 1, "distance": 1000.0}]}


def request(agent, note=None) -> int:
    return agent.execute("INSERT INTO sync_requests (note) VALUES (%s) RETURNING id", (note,)).fetchone()["id"]


def test_agent_can_only_insert_a_note(agent):
    request(agent, "lunch run")
    for sql in ("UPDATE sync_requests SET status = 'done'",
                "INSERT INTO sync_requests (note, status) VALUES ('x', 'done')",
                "INSERT INTO sync_requests (note, handled_at) VALUES ('x', now())",
                "DELETE FROM sync_requests"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            agent.execute(sql)


def test_nothing_pending_no_login(service):
    def login():
        raise AssertionError("logged in for nothing")
    assert sync_requests.handle(service, login, TODAY) is None


def test_one_fetch_serves_all_requests(admin, agent, service):
    ids = [request(agent), request(agent, "again")]
    garmin = FakeGarmin()
    result = sync_requests.handle(service, lambda: garmin, TODAY)
    assert result.status == "done" and result.activities == ["Lunch run"]
    assert "Lunch run" in result.line()
    assert garmin.calls[0] == ("activities", "2026-12-03", "2026-12-04")
    rows = admin.execute("SELECT status, handled_at FROM sync_requests WHERE id = ANY(%s)", (ids,)).fetchall()
    assert all(r["status"] == "done" and r["handled_at"] for r in rows)
    assert admin.execute("SELECT count(*) AS n FROM laps WHERE activity_id = 11").fetchone()["n"] == 2
    assert admin.execute("SELECT name FROM activities").fetchone()["name"] == "Lunch run"


def test_at_most_every_ten_minutes(admin, agent, service):
    request(agent)
    sync_requests.handle(service, lambda: FakeGarmin(), TODAY)
    second = request(agent)

    def login():
        raise AssertionError("fetched again too soon")
    assert sync_requests.handle(service, login, TODAY) is None
    assert admin.execute("SELECT handled_at FROM sync_requests WHERE id = %s", (second,)).fetchone()["handled_at"] is None

    admin.execute("UPDATE sync_requests SET handled_at = now() - interval '11 minutes' WHERE status = 'done'")
    assert sync_requests.handle(service, lambda: FakeGarmin(), TODAY).status == "done"


def test_failed_fetch_is_recorded_not_retried(admin, agent, service):
    request(agent)

    class Broken(FakeGarmin):
        def get_activities_by_date(self, *a, **k):
            raise ConnectionError("Garmin is down")
    result = sync_requests.handle(service, lambda: Broken(), TODAY)
    assert result.status == "error" and "Garmin is down" in result.line()
    assert admin.execute("SELECT status FROM sync_requests").fetchone()["status"] == "error"
    assert sync_requests.handle(service, lambda: FakeGarmin(), TODAY) is None
    # an error doesn't count towards the 10-minute limit
    request(agent)
    assert sync_requests.handle(service, lambda: FakeGarmin(), TODAY).status == "done"


@pytest.mark.parametrize("error", [GarminConnectAuthenticationError("expired"), RuntimeError("no token")])
def test_login_failure_leaves_requests_pending(admin, agent, service, error):
    request(agent)

    def login():
        raise error
    with pytest.raises((LoginFailed, GarminConnectAuthenticationError)):
        sync_requests.handle(service, lazy_login(login), TODAY)
    assert admin.execute("SELECT handled_at FROM sync_requests").fetchone()["handled_at"] is None


def test_auth_error_during_fetch_leaves_requests_pending(admin, agent, service):
    request(agent)

    class Expired(FakeGarmin):
        def get_activities_by_date(self, *a, **k):
            raise GarminConnectAuthenticationError("expired")
    with pytest.raises(GarminConnectAuthenticationError):
        sync_requests.handle(service, lambda: Expired(), TODAY)
    assert admin.execute("SELECT handled_at FROM sync_requests").fetchone()["handled_at"] is None


def test_lazy_login_logs_in_once():
    calls = []

    def login():
        calls.append(1)
        return object()
    get = lazy_login(login)
    assert get() is get()
    assert lazy_login(get)() is get()
    assert len(calls) == 1


def test_dry_run(agent, service):
    assert sync_requests.dry_run(service) == []
    request(agent)
    assert "would fetch" in sync_requests.dry_run(service)[0]
