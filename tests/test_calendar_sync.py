"""Integration tests for the planned_workouts trigger, the agent's column
grants and garmin_sync/calendar_sync.py, against a real Postgres with a fake
Garmin.

Needs a throwaway cluster set up like the mini's (postgres/roles.sql,
garmin_sync/schema.sql as db_owner, postgres/agent_role.sql) that lets
garmin_sync and dozo_agent log in from loopback without a password, and
TEST_DATABASE_URL set to a superuser URL for its `garmin` database, e.g.
postgresql://postgres@127.0.0.1:55432/garmin. Skipped otherwise. Never
point it at the real database: it truncates planned_workouts.
"""

from __future__ import annotations

import datetime as dt
import os
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from garminconnect import GarminConnectAuthenticationError, GarminConnectNotFoundError
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from garmin_sync import calendar_sync

ADMIN_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not ADMIN_URL, reason="TEST_DATABASE_URL not set")

TODAY = dt.date(2026, 12, 4)
SPEC = {"sport": "running", "name": "Easy 40'", "steps": [{"type": "interval", "time_s": 2400, "hr": [120, 140]}]}
BIKE = {"sport": "cycling", "name": "Bike 60'", "steps": [{"type": "interval", "time_s": 3600, "power_w": [130, 160]}]}


def url_as(user: str) -> str:
    parts = urlsplit(ADMIN_URL)
    host = parts.netloc.split("@")[-1]
    return urlunsplit(parts._replace(netloc=f"{user}@{host}"))


@pytest.fixture
def admin():
    with psycopg.connect(ADMIN_URL, row_factory=dict_row, autocommit=True) as conn:
        conn.execute("TRUNCATE planned_workouts RESTART IDENTITY")
        yield conn


@pytest.fixture
def agent(admin):
    with psycopg.connect(url_as("dozo_agent"), row_factory=dict_row, autocommit=True) as conn:
        yield conn


@pytest.fixture
def service(admin):
    with psycopg.connect(url_as("garmin_sync"), row_factory=dict_row) as conn:
        yield conn


class FakeGarmin:
    def __init__(self):
        self.workouts: dict[int, dict] = {}
        self.schedules: dict[int, tuple[int, str]] = {}
        self.calls: list[str] = []
        self.fail_upload = False
        self.next_id = 1000

    def get_workout_by_id(self, workout_id):
        self.calls.append(f"get {workout_id}")
        if workout_id not in self.workouts:
            raise GarminConnectNotFoundError("404")
        return self.workouts[workout_id]

    def upload_workout(self, workout):
        self.calls.append("upload")
        if self.fail_upload:
            raise ConnectionError("Garmin is down")
        self.next_id += 1
        self.workouts[self.next_id] = workout
        return {"workoutId": self.next_id}

    def schedule_workout(self, workout_id, day):
        self.calls.append(f"schedule {workout_id} {day}")
        self.next_id += 1
        self.schedules[self.next_id] = (workout_id, day)
        return {"workoutScheduleId": self.next_id}

    def update_workout(self, workout_id, workout):
        self.calls.append(f"update {workout_id}")
        self.workouts[workout_id] = workout

    def delete_workout(self, workout_id):
        self.calls.append(f"delete {workout_id}")
        del self.workouts[workout_id]
        self.schedules = {k: v for k, v in self.schedules.items() if v[0] != workout_id}


def add(agent, day=TODAY, spec=SPEC) -> int:
    return agent.execute(
        "INSERT INTO planned_workouts (day, workout_type, description, spec) VALUES (%s, %s, %s, %s) RETURNING id",
        (day, spec["sport"], spec["name"], Jsonb(spec)),
    ).fetchone()["id"]


def row(admin, row_id) -> dict:
    return admin.execute("SELECT * FROM planned_workouts WHERE id = %s", (row_id,)).fetchone()


def sync(service, garmin) -> list[calendar_sync.Outcome]:
    return calendar_sync.run(service, lambda: garmin, TODAY)


# --- trigger and grants -------------------------------------------------------

def test_agent_insert_is_pending(admin, agent):
    r = row(admin, add(agent))
    assert (r["status"], r["revision"], r["attempts"]) == ("pending", 1, 0)


def test_note_without_spec_is_not_pending(admin, agent):
    row_id = agent.execute(
        "INSERT INTO planned_workouts (day, workout_type, description) VALUES (%s, 'rest', 'Rest') RETURNING id",
        (TODAY,),
    ).fetchone()["id"]
    assert row(admin, row_id)["status"] is None


@pytest.mark.parametrize("column, value", [
    ("status", "synced"), ("garmin_workout_id", 1), ("synced_revision", 1), ("revision", 5), ("attempts", 0),
])
def test_agent_cannot_write_service_columns(agent, column, value):
    row_id = add(agent)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        agent.execute(f"UPDATE planned_workouts SET {column} = %s WHERE id = %s", (value, row_id))


def test_agent_cannot_insert_service_columns(agent):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        agent.execute(
            "INSERT INTO planned_workouts (day, spec, status) VALUES (%s, %s, 'synced')", (TODAY, Jsonb(SPEC))
        )


def test_agent_cannot_delete(agent):
    row_id = add(agent)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        agent.execute("DELETE FROM planned_workouts WHERE id = %s", (row_id,))


def test_agent_change_bumps_revision_service_write_does_not(admin, agent, service):
    row_id = add(agent)
    service.execute("UPDATE planned_workouts SET status = 'synced', attempts = 2 WHERE id = %s", (row_id,))
    service.commit()
    assert (row(admin, row_id)["status"], row(admin, row_id)["revision"]) == ("synced", 1)
    agent.execute("UPDATE planned_workouts SET spec = %s WHERE id = %s", (Jsonb(BIKE), row_id))
    r = row(admin, row_id)
    assert (r["status"], r["revision"], r["attempts"]) == ("pending", 2, 0)


# --- calendar sync ---------------------------------------------------------------

def test_nothing_pending_means_no_login(service):
    def login():
        raise AssertionError("logged in for nothing")
    assert calendar_sync.run(service, login, TODAY) == []


def test_create_update_move_cancel(admin, agent, service):
    garmin = FakeGarmin()
    row_id = add(agent)

    [o] = sync(service, garmin)
    assert (o.status, o.detail) == ("synced", "created")
    r = row(admin, row_id)
    assert r["status"] == "synced" and r["synced_revision"] == 1
    workout_id = r["garmin_workout_id"]
    assert garmin.schedules[r["garmin_schedule_id"]] == (workout_id, TODAY.isoformat())
    assert "[dozo-garmin #1]" in garmin.workouts[workout_id]["description"]

    assert sync(service, garmin) == []  # idempotent

    agent.execute("UPDATE planned_workouts SET spec = %s WHERE id = %s",
                  (Jsonb({**SPEC, "name": "Easy 30'"}), row_id))
    [o] = sync(service, garmin)
    assert o.detail == "updated"
    assert row(admin, row_id)["garmin_workout_id"] == workout_id
    assert garmin.workouts[workout_id]["workoutName"] == "Easy 30'"

    tomorrow = TODAY + dt.timedelta(days=1)
    agent.execute("UPDATE planned_workouts SET day = %s WHERE id = %s", (tomorrow, row_id))
    [o] = sync(service, garmin)
    assert o.detail == "created"
    r = row(admin, row_id)
    assert workout_id not in garmin.workouts
    assert r["garmin_day"] == tomorrow and r["garmin_workout_id"] != workout_id

    agent.execute("UPDATE planned_workouts SET cancelled = true WHERE id = %s", (row_id,))
    [o] = sync(service, garmin)
    assert o.status == "cancelled"
    r = row(admin, row_id)
    assert r["status"] == "cancelled" and r["garmin_workout_id"] is None
    assert garmin.workouts == {} and garmin.schedules == {}


def test_sport_change_replaces(admin, agent, service):
    garmin = FakeGarmin()
    row_id = add(agent)
    sync(service, garmin)
    agent.execute("UPDATE planned_workouts SET spec = %s WHERE id = %s", (Jsonb(BIKE), row_id))
    [o] = sync(service, garmin)
    assert o.detail == "created"
    assert len(garmin.workouts) == 1
    assert row(admin, row_id)["garmin_sport"] == "cycling"


def test_rejected_outside_window_keeps_previous(admin, agent, service):
    garmin = FakeGarmin()
    row_id = add(agent)
    sync(service, garmin)
    agent.execute("UPDATE planned_workouts SET day = %s WHERE id = %s", (TODAY + dt.timedelta(days=8), row_id))
    [o] = sync(service, garmin)
    assert o.status == "rejected" and "outside" in o.detail and "previous version stays" in o.detail
    r = row(admin, row_id)
    assert r["status"] == "rejected" and r["garmin_workout_id"] in garmin.workouts


def test_rejected_bad_spec_without_login(admin, agent, service):
    row_id = add(agent, spec={**SPEC, "steps": []})

    def login():
        raise AssertionError("no Garmin needed to reject")
    [o] = calendar_sync.run(service, login, TODAY)
    assert o.status == "rejected"
    assert row(admin, row_id)["status"] == "rejected"


def test_failures_retry_then_error(admin, agent, service):
    garmin = FakeGarmin()
    garmin.fail_upload = True
    row_id = add(agent)
    for attempt in (1, 2):
        [o] = sync(service, garmin)
        assert o.status == "retry"
        r = row(admin, row_id)
        assert (r["status"], r["attempts"]) == ("pending", attempt)
        assert "Garmin is down" in r["status_detail"]
    [o] = sync(service, garmin)
    assert o.status == "error"
    assert row(admin, row_id)["status"] == "error"
    assert sync(service, garmin) == []  # not retried forever

    garmin.fail_upload = False  # the agent resubmitting retries it
    agent.execute("UPDATE planned_workouts SET spec = %s WHERE id = %s", (Jsonb({**SPEC, "name": "Again"}), row_id))
    [o] = sync(service, garmin)
    assert o.status == "synced"


def test_never_touches_a_workout_without_our_marker(admin, agent, service):
    garmin = FakeGarmin()
    row_id = add(agent)
    sync(service, garmin)
    workout_id = row(admin, row_id)["garmin_workout_id"]
    garmin.workouts[workout_id] = {"description": "someone else's"}
    agent.execute("UPDATE planned_workouts SET cancelled = true WHERE id = %s", (row_id,))
    [o] = sync(service, garmin)
    assert o.status == "retry" and "lacks the marker" in o.detail
    assert workout_id in garmin.workouts
    assert not any(c.startswith(("delete", "update")) for c in garmin.calls)


def test_deleted_in_app_is_recreated(admin, agent, service):
    garmin = FakeGarmin()
    row_id = add(agent)
    sync(service, garmin)
    garmin.workouts.clear()
    agent.execute("UPDATE planned_workouts SET spec = %s WHERE id = %s", (Jsonb({**SPEC, "name": "x"}), row_id))
    [o] = sync(service, garmin)
    assert o.detail == "created"
    assert row(admin, row_id)["garmin_workout_id"] in garmin.workouts


def test_agent_change_during_push_stays_pending(admin, agent, service):
    garmin = FakeGarmin()
    row_id = add(agent)
    original = garmin.schedule_workout

    def schedule_and_change(workout_id, day):
        agent.execute("UPDATE planned_workouts SET spec = %s WHERE id = %s",
                      (Jsonb({**SPEC, "name": "Changed"}), row_id))
        return original(workout_id, day)

    garmin.schedule_workout = schedule_and_change
    assert sync(service, garmin) == []
    r = row(admin, row_id)
    assert r["status"] == "pending" and r["revision"] == 2
    assert r["garmin_workout_id"] in garmin.workouts  # recorded, not orphaned

    garmin.schedule_workout = original
    [o] = sync(service, garmin)
    assert o.detail == "updated"
    assert row(admin, row_id)["synced_revision"] == 2


@pytest.mark.parametrize("error", [GarminConnectAuthenticationError("token expired"), RuntimeError("no token")])
def test_login_failure_stops_the_run_without_charging_rows(admin, agent, service, error):
    row_id = add(agent)

    def login():
        raise error
    with pytest.raises(calendar_sync.LoginFailed) as info:
        calendar_sync.run(service, login, TODAY)
    assert info.value.__cause__ is error
    r = row(admin, row_id)
    assert (r["status"], r["attempts"]) == ("pending", 0)


def test_auth_error_mid_run_stops_the_run(admin, agent, service):
    garmin = FakeGarmin()

    def expired(workout):
        raise GarminConnectAuthenticationError("token expired")
    garmin.upload_workout = expired
    row_id = add(agent)
    with pytest.raises(GarminConnectAuthenticationError):
        sync(service, garmin)
    assert row(admin, row_id)["attempts"] == 0


def test_dry_run_writes_nothing(admin, agent, service):
    row_id = add(agent)
    add(agent, day=TODAY + dt.timedelta(days=9))
    lines = calendar_sync.dry_run(service, TODAY)
    assert any("upload and schedule" in line for line in lines)
    assert any("REJECT" in line for line in lines)
    assert row(admin, row_id)["status"] == "pending"


def test_lock_is_exclusive(service):
    assert calendar_sync.try_lock(service)
    with psycopg.connect(url_as("garmin_sync"), row_factory=dict_row) as other:
        assert not calendar_sync.try_lock(other)
