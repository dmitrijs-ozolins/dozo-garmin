"""Integration tests for the history backfill (garmin_sync/history.py, issue
#53): the calendar import, the read-only rule for imported rows, and the
plan_vs_actual view. Needs TEST_DATABASE_URL: see conftest.py.
"""

from __future__ import annotations

import datetime as dt
import json

import psycopg
import pytest
from garminconnect import GarminConnectNotFoundError
from psycopg.types.json import Jsonb

from garmin_sync import calendar_sync, history, workout_spec

pytestmark = pytest.mark.db

START, END = dt.date(2026, 10, 30), dt.date(2026, 11, 2)
EASY = {"sport": "running", "name": "Easy 40'", "steps": [{"type": "interval", "time_s": 2400, "hr": [120, 140]}]}
BIKE = {"sport": "cycling", "name": "Bike 60'", "steps": [{"type": "interval", "time_s": 3600, "power_w": [130, 160]}]}


def garmin_json(spec, row_id=None):
    workout = workout_spec.build(spec, row_id or 0).to_dict()
    if row_id is None:  # not made by the calendar sync: no marker
        workout["description"] = spec.get("description", "")
    return json.loads(json.dumps(workout, default=str))


class FakeGarmin:
    def __init__(self):
        zoned = garmin_json(EASY)
        zoned["workoutSegments"][0]["workoutSteps"][0]["targetValueOne"] = None  # zone number: no spec
        self.workouts = {1: garmin_json(EASY), 2: garmin_json(BIKE), 3: zoned, 4: garmin_json(EASY, row_id=99)}
        self.items = {
            (2026, 10): [
                {"itemType": "workout", "id": 501, "workoutId": 1, "date": "2026-10-30", "title": "Easy 40'"},
                {"itemType": "activity", "id": 9, "date": "2026-10-30"},
                {"itemType": "workout", "id": 502, "workoutId": 1, "date": "2026-10-31", "title": "Easy 40'"},
                {"itemType": "workout", "id": 500, "workoutId": 2, "date": "2026-10-29", "title": "outside range"},
            ],
            (2026, 11): [
                {"itemType": "workout", "id": 503, "workoutId": 2, "date": "2026-11-01", "title": "Bike 60'"},
                {"itemType": "workout", "id": 504, "workoutId": 3, "date": "2026-11-02", "title": "Zoned"},
                {"itemType": "workout", "id": 505, "workoutId": 4, "date": "2026-11-02", "title": "Ours"},
                {"itemType": "workout", "id": 506, "workoutId": 7, "date": "2026-11-02", "title": "Deleted"},
            ],
        }
        self.workout_calls = []

    def get_scheduled_workouts(self, year, month):
        return {"calendarItems": self.items.get((year, month), [])}

    def get_workout_by_id(self, workout_id):
        self.workout_calls.append(workout_id)
        if workout_id not in self.workouts:
            raise GarminConnectNotFoundError("404")
        return self.workouts[workout_id]


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(history, "PAUSE_S", 0)


def imported(admin):
    return admin.execute(
        "SELECT * FROM planned_workouts WHERE status = 'imported' ORDER BY day, garmin_import_key"
    ).fetchall()


def test_import(admin, service):
    garmin = FakeGarmin()
    result = history.import_plan(service, garmin, START, END, pause=0)
    rows = imported(admin)
    assert [(str(r["day"]), r["description"]) for r in rows] == [
        ("2026-10-30", "Easy 40'"), ("2026-10-31", "Easy 40'"), ("2026-11-01", "Bike 60'"),
        ("2026-11-02", "Easy 40'"), ("2026-11-02", "Deleted"),
    ]
    assert rows[0]["spec"]["steps"] == EASY["steps"]
    assert rows[2]["workout_type"] == "cycling"
    zoned, deleted = rows[3], rows[4]
    assert zoned["spec"] is None and zoned["imported_raw"]["workout"] is not None
    assert deleted["spec"] is None and deleted["imported_raw"]["calendar_item"]["id"] == 506
    assert result.imported == 5 and result.skipped_own == 1 and len(result.unconverted) == 2
    assert garmin.workout_calls.count(1) == 1  # fetched once, scheduled twice
    assert all(r["garmin_workout_id"] is None for r in rows)  # never the service's own


def test_rerun_updates_in_place(admin, service):
    history.import_plan(service, FakeGarmin(), START, END, pause=0)
    garmin = FakeGarmin()
    garmin.workouts[1]["workoutName"] = "Renamed in the app"
    history.import_plan(service, garmin, START, END, pause=0)
    rows = imported(admin)
    assert len(rows) == 5
    assert rows[0]["description"] == "Renamed in the app" and rows[0]["status"] == "imported"


def test_dry_run_writes_nothing(admin):
    result = history.import_plan(None, FakeGarmin(), START, END, pause=0)
    assert result.imported == 5 and imported(admin) == []


def test_imported_rows_are_read_only_for_the_agent(admin, agent, service):
    history.import_plan(service, FakeGarmin(), START, END, pause=0)
    row_id = imported(admin)[0]["id"]
    for sql in ("UPDATE planned_workouts SET spec = %s WHERE id = %s",
                "UPDATE planned_workouts SET cancelled = true WHERE id = %s"):
        params = (Jsonb(BIKE), row_id) if "spec" in sql else (row_id,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="imported history"):
            agent.execute(sql, params)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        agent.execute("INSERT INTO planned_workouts (day, spec, status) VALUES (%s, %s, 'imported')",
                      (START, Jsonb(EASY)))


def test_calendar_sync_ignores_imported_rows(admin, service):
    history.import_plan(service, FakeGarmin(), START, END, pause=0)

    def login():
        raise AssertionError("imported rows must not reach Garmin")
    assert calendar_sync.run(service, login, END) == []


def test_activity_backfill_in_chunks(admin, service):
    class Activities:
        def __init__(self):
            self.ranges = []

        def get_activities_by_date(self, start, end, sortorder=None):
            self.ranges.append((start, end))
            return [{"activityId": len(self.ranges), "activityName": "Run", "startTimeLocal": f"{start} 08:00:00",
                     "activityType": {"typeKey": "running"}}]

        def get_activity_splits(self, activity_id):
            return {"lapDTOs": []}

    garmin = Activities()
    assert history.backfill_activities(service, garmin, dt.date(2026, 9, 1), dt.date(2026, 9, 15), pause=0) == 3
    assert garmin.ranges == [("2026-09-01", "2026-09-07"), ("2026-09-08", "2026-09-14"), ("2026-09-15", "2026-09-15")]
    assert admin.execute("SELECT count(*) AS n FROM activities").fetchone()["n"] == 3


def test_plan_vs_actual(admin, agent, service):
    history.import_plan(service, FakeGarmin(), START, END, pause=0)
    for activity_id, day, kind in ((1, "2026-10-30", "treadmill_running"), (2, "2026-11-01", "running")):
        admin.execute(
            "INSERT INTO activities (activity_id, start_time_local, activity_type, name) VALUES (%s, %s, %s, 'x')",
            (activity_id, f"{day} 12:00:00", kind),
        )
    future = dt.date.today() + dt.timedelta(days=2)
    agent.execute("INSERT INTO planned_workouts (day, workout_type, description, spec) VALUES (%s, 'running', 'Next', %s)",
                  (future, Jsonb(EASY)))
    agent.execute("INSERT INTO planned_workouts (day, workout_type, description) VALUES (%s, 'rest', 'note')", (START,))

    rows = agent.execute("SELECT day, sport, planned_name, outcome FROM plan_vs_actual ORDER BY day, sport, outcome").fetchall()
    got = [(str(r["day"]), r["sport"], r["planned_name"], r["outcome"]) for r in rows]
    assert ("2026-10-30", "running", "Easy 40'", "done") in got       # treadmill run matches a running plan
    assert ("2026-10-31", "running", "Easy 40'", "missed") in got
    assert ("2026-11-01", "cycling", "Bike 60'", "missed") in got     # a run instead of the bike
    assert ("2026-11-01", "running", None, "unplanned") in got
    assert (str(future), "running", "Next", "upcoming") in got
    assert not any(r[2] == "note" for r in got)                       # plain notes left out
