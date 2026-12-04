"""Backfill history so plan and execution can be compared (issue #53).

The sync service started on 2026-12-03 and syncs one day at a time, so
the database had no earlier activities, and the planned workouts pushed
before ADR 0011 existed only on the Garmin calendar. scripts/backfill.py
runs the functions here once, as _garminsync. On Garmin they only read.

* `backfill_activities` / `backfill_wellness`: the daily sync's fetches
  over a date range, paced to stay clear of Garmin's rate limits. No
  anomaly checks or alerts for old days.
* `import_plan`: every workout on the Garmin calendar in the range,
  converted back into a spec (garmin_sync/workout_spec.py `from_garmin`)
  and stored as planned_workouts rows with status 'imported'. The
  calendar, not scripts/push_week_runs.py, is the source: it includes
  the swaps made in place and edits made in the app. Imported rows are
  history: the trigger in schema.sql keeps them out of the calendar sync
  and read-only for the agent. A workout that doesn't convert is kept
  with spec NULL and Garmin's raw JSON. Workouts the calendar sync
  created itself are skipped: they already have their rows. Reruns
  update rows in place (keyed on the calendar item).

The `plan_vs_actual` view in schema.sql then joins the two.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Iterator

import psycopg
from garminconnect import Garmin, GarminConnectNotFoundError
from psycopg.types.json import Jsonb

from garmin_sync import workout_spec
from garmin_sync.activities import fetch_activities, sync_activities
from garmin_sync.db import upsert_wellness_day
from garmin_sync.wellness import fetch_wellness_day

logger = logging.getLogger(__name__)

PAUSE_S = 1.0
ACTIVITY_CHUNK_DAYS = 7
MARKER_PREFIX = workout_spec.MARKER_FORMAT.split("{")[0]  # "[dozo-garmin #"


def _days(start: dt.date, end: dt.date) -> Iterator[dt.date]:
    day = start
    while day <= end:
        yield day
        day += dt.timedelta(days=1)


def _months(start: dt.date, end: dt.date) -> Iterator[tuple[int, int]]:
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield year, month
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def backfill_activities(conn: psycopg.Connection | None, garmin: Garmin, start: dt.date, end: dt.date,
                        pause: float = PAUSE_S) -> int:
    """Store [start, end]'s activities and laps, a week at a time.

    With conn None (dry run) it only lists them. Commits per chunk, so an
    interrupted run keeps what it got; rerunning is safe (upserts).
    """
    total = 0
    chunk_start = start
    while chunk_start <= end:
        chunk_end = min(chunk_start + dt.timedelta(days=ACTIVITY_CHUNK_DAYS - 1), end)
        a, b = chunk_start.isoformat(), chunk_end.isoformat()
        if conn is None:
            count = len(fetch_activities(garmin, a, b))
        else:
            count = len(sync_activities(conn, garmin, a, b))
            conn.commit()
        logger.info("Activities %s..%s: %d", a, b, count)
        total += count
        chunk_start = chunk_end + dt.timedelta(days=1)
        time.sleep(pause)
    return total


def backfill_wellness(conn: psycopg.Connection | None, garmin: Garmin, start: dt.date, end: dt.date,
                      pause: float = PAUSE_S) -> int:
    """Store wellness for each day in [start, end]. Dry run (conn None): count only."""
    days = list(_days(start, end))
    if conn is None:
        return len(days)
    for day in days:
        upsert_wellness_day(conn, fetch_wellness_day(garmin, day.isoformat()))
        conn.commit()
        logger.info("Wellness %s", day)
        time.sleep(pause)
    return len(days)


@dataclass
class PlanImport:
    imported: int = 0
    unconverted: list[str] = field(default_factory=list)
    skipped_own: int = 0
    lines: list[str] = field(default_factory=list)


def calendar_workouts(garmin: Garmin, start: dt.date, end: dt.date) -> list[dict[str, Any]]:
    """Workout items on the Garmin calendar in [start, end], oldest first."""
    items = []
    for year, month in _months(start, end):
        payload = garmin.get_scheduled_workouts(year, month) or {}
        for item in payload.get("calendarItems") or []:
            if item.get("itemType") != "workout":
                continue
            try:
                day = dt.date.fromisoformat(str(item.get("date"))[:10])
            except ValueError:
                logger.warning("Calendar item without a usable date: %r", {k: item.get(k) for k in ("id", "date")})
                continue
            if start <= day <= end:
                items.append({**item, "_day": day})
        time.sleep(PAUSE_S)
    return sorted(items, key=lambda i: (i["_day"], str(i.get("id"))))


def import_plan(conn: psycopg.Connection | None, garmin: Garmin, start: dt.date, end: dt.date,
                pause: float = PAUSE_S) -> PlanImport:
    """Import the calendar's workouts in [start, end] as 'imported' rows.

    With conn None (dry run) it reports what it would store.
    """
    result = PlanImport()
    workouts: dict[Any, dict[str, Any] | None] = {}

    for item in calendar_workouts(garmin, start, end):
        day = item.pop("_day")
        workout_id = item.get("workoutId")
        if workout_id not in workouts:
            try:
                workouts[workout_id] = garmin.get_workout_by_id(workout_id) if workout_id else None
            except GarminConnectNotFoundError:
                workouts[workout_id] = None  # deleted since; keep the calendar item
            time.sleep(pause)
        workout = workouts[workout_id]

        if MARKER_PREFIX in ((workout or {}).get("description") or ""):
            result.skipped_own += 1
            continue

        name = str((workout or {}).get("workoutName") or item.get("title") or "Workout")[:80]
        try:
            if workout is None:
                raise workout_spec.SpecError("workout no longer in the Garmin library")
            spec = workout_spec.from_garmin(workout)
            note = ""
        except workout_spec.SpecError as e:
            spec, note = None, f" (kept raw: {e})"
            result.unconverted.append(f"{day} {name}: {e}")

        sport = (spec or {}).get("sport") or item.get("sportTypeKey") or \
            ((workout or {}).get("sportType") or {}).get("sportTypeKey")
        key = f"calendar:{item.get('id') or f'{workout_id}@{day}'}"
        result.lines.append(f"{day} {name}{note}")
        result.imported += 1
        if conn is None:
            continue
        conn.execute(
            """
            INSERT INTO planned_workouts
                (day, workout_type, description, spec, status, garmin_import_key, imported_raw)
            VALUES (%s, %s, %s, %s, 'imported', %s, %s)
            ON CONFLICT (garmin_import_key) WHERE garmin_import_key IS NOT NULL DO UPDATE SET
                day = EXCLUDED.day, workout_type = EXCLUDED.workout_type,
                description = EXCLUDED.description, spec = EXCLUDED.spec,
                imported_raw = EXCLUDED.imported_raw
            """,
            (day, sport, name, Jsonb(spec) if spec else None, key,
             Jsonb({"calendar_item": item, "workout": workout})),
        )
    if conn is not None:
        conn.commit()
    return result
