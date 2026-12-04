"""Push pending planned workouts to the Garmin calendar (docs/adr/0011).

The agent writes a day's workout to planned_workouts; the trigger in
schema.sql marks the row 'pending'. Every few minutes the sync service
runs scripts/sync_calendar.py, which calls `run` here:

1. Read pending rows. Nothing pending → no Garmin login at all.
2. Validate each one (garmin_sync/workout_spec.py). A bad spec or a date
   outside the window → 'rejected' with the reason. A version already on
   Garmin stays there.
3. Push it:
   * nothing on Garmin yet → upload and schedule;
   * same day and sport → `update_workout` in place;
   * day or sport changed → delete ours, upload and schedule anew;
   * cancelled, or the spec removed → delete ours.
   The service changes or deletes only workouts whose ID it recorded
   itself and whose description still carries the row's marker.
4. Record 'synced' / 'cancelled' with the Garmin IDs. A failure is retried
   on the next runs, up to MAX_ATTEMPTS, then becomes 'error'.

Status writes are guarded by `revision`: if the agent changed the row
while it was being pushed, it stays 'pending' and the next run pushes the
newer version. Garmin IDs are recorded regardless, so nothing on Garmin is
ever orphaned.

Each final outcome is returned for the Telegram announcement, so nothing
reaches the watch unseen (ADR 0011).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass
from typing import Any, Callable

import psycopg
from garminconnect import Garmin, GarminConnectAuthenticationError, GarminConnectNotFoundError

from garmin_sync import workout_spec

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
# Any constant works; it only has to differ from other advisory locks.
ADVISORY_LOCK_KEY = 110011


class LoginFailed(RuntimeError):
    """Garmin login failed: the run stops, no row is charged an attempt."""


@dataclass
class Outcome:
    row_id: int
    day: dt.date
    name: str
    status: str  # synced | cancelled | rejected | error | retry
    detail: str = ""

    def line(self) -> str:
        icon = {"synced": "✅", "cancelled": "🗑", "rejected": "⛔", "error": "❌", "retry": "⏳"}[self.status]
        text = f"{icon} {self.day:%a %d.%m} {self.name}"
        return f"{text}: {self.detail}" if self.detail else text


def pending_rows(conn: psycopg.Connection) -> list[dict[str, Any]]:
    return conn.execute(
        "SELECT * FROM planned_workouts WHERE status = 'pending' ORDER BY day, id"
    ).fetchall()


def try_lock(conn: psycopg.Connection) -> bool:
    """One run at a time, even if launchd and an admin run overlap."""
    return conn.execute("SELECT pg_try_advisory_lock(%s) AS ok", (ADVISORY_LOCK_KEY,)).fetchone()["ok"]


def _record_garmin(conn: psycopg.Connection, row_id: int, workout_id: int | None,
                   schedule_id: int | None, day: dt.date | None, sport: str | None) -> None:
    conn.execute(
        """
        UPDATE planned_workouts
        SET garmin_workout_id = %s, garmin_schedule_id = %s, garmin_day = %s, garmin_sport = %s
        WHERE id = %s
        """,
        (workout_id, schedule_id, day, sport, row_id),
    )
    conn.commit()


def _record_status(conn: psycopg.Connection, row: dict[str, Any], status: str, detail: str = "") -> bool:
    """Set the outcome unless the agent changed the row meanwhile."""
    done = status in ("synced", "cancelled")
    cur = conn.execute(
        """
        UPDATE planned_workouts
        SET status = %(status)s,
            status_detail = %(detail)s,
            attempts = CASE WHEN %(retry)s THEN attempts + 1 ELSE attempts END,
            synced_revision = CASE WHEN %(done)s THEN revision ELSE synced_revision END,
            synced_at = CASE WHEN %(done)s THEN now() ELSE synced_at END
        WHERE id = %(id)s AND revision = %(revision)s
        """,
        {
            "status": "pending" if status == "retry" else status,
            "detail": detail or None,
            "retry": status in ("retry", "error"),
            "done": done,
            "id": row["id"],
            "revision": row["revision"],
        },
    )
    conn.commit()
    return cur.rowcount == 1


def _schedule_id(response: Any) -> int | None:
    if isinstance(response, dict):
        for key in ("workoutScheduleId", "scheduleId", "id"):
            if isinstance(response.get(key), int):
                return response[key]
    return None


def _owned(garmin: Garmin, row: dict[str, Any]) -> bool:
    """Our recorded workout still exists and still carries our marker.

    False if it's gone (deleted in the app); raises if it exists but isn't
    ours, so the service never touches someone else's workout.
    """
    try:
        current = garmin.get_workout_by_id(row["garmin_workout_id"])
    except GarminConnectNotFoundError:
        return False
    if workout_spec.marker(row["id"]) not in (current.get("description") or ""):
        raise RuntimeError(
            f"Garmin workout {row['garmin_workout_id']} lacks the marker "
            f"{workout_spec.marker(row['id'])}; leaving it alone"
        )
    return True


def _delete_ours(conn: psycopg.Connection, garmin: Garmin, row: dict[str, Any]) -> None:
    if row["garmin_workout_id"] and _owned(garmin, row):
        garmin.delete_workout(row["garmin_workout_id"])
    _record_garmin(conn, row["id"], None, None, None, None)
    row.update(garmin_workout_id=None, garmin_schedule_id=None, garmin_day=None, garmin_sport=None)


def _push(conn: psycopg.Connection, garmin: Garmin, row: dict[str, Any], spec: dict[str, Any]) -> str:
    workout = workout_spec.build(spec, row["id"])
    if row["garmin_workout_id"]:
        same_slot = row["garmin_day"] == row["day"] and row["garmin_sport"] == spec["sport"]
        if same_slot and _owned(garmin, row):
            garmin.update_workout(row["garmin_workout_id"], workout.to_dict())
            return "updated"
        _delete_ours(conn, garmin, row)

    uploaded = garmin.upload_workout(workout.to_dict())
    workout_id = uploaded.get("workoutId") if isinstance(uploaded, dict) else None
    if not workout_id:
        raise RuntimeError(f"upload returned no workoutId: {str(uploaded)[:200]}")
    # Recorded before scheduling, so a failure below can't orphan it.
    _record_garmin(conn, row["id"], workout_id, None, None, spec["sport"])
    scheduled = garmin.schedule_workout(workout_id, row["day"].isoformat())
    _record_garmin(conn, row["id"], workout_id, _schedule_id(scheduled), row["day"], spec["sport"])
    return "created"


def _name(row: dict[str, Any]) -> str:
    spec = row["spec"] if isinstance(row["spec"], dict) else {}
    return str(spec.get("name") or row["description"] or f"workout #{row['id']}")[:80]


def _process(conn: psycopg.Connection, get_garmin: Callable[[], Garmin], row: dict[str, Any],
             today: dt.date) -> Outcome:
    spec = row["spec"]
    name = _name(row)

    if row["cancelled"] or spec is None:
        had_garmin = bool(row["garmin_workout_id"])
        if had_garmin:
            _delete_ours(conn, get_garmin(), row)
        return Outcome(row["id"], row["day"], name, "cancelled",
                       "removed from Garmin" if had_garmin else "")

    try:
        workout_spec.validate(spec, row["day"], today)
    except workout_spec.SpecError as e:
        kept = " (the previous version stays on Garmin)" if row["garmin_workout_id"] else ""
        return Outcome(row["id"], row["day"], name, "rejected", f"{e}{kept}")

    action = _push(conn, get_garmin(), row, spec)
    return Outcome(row["id"], row["day"], name, "synced", action)


def run(conn: psycopg.Connection, login: Callable[[], Garmin], today: dt.date | None = None) -> list[Outcome]:
    """Process every pending row; return what happened to each.

    `login` is called at most once, and only when a row needs Garmin.
    A failed login or an authentication error stops the run: every further
    call would fail the same way, and it isn't the row's fault.
    """
    today = today or dt.date.today()
    garmin: Garmin | None = None

    def get_garmin() -> Garmin:
        nonlocal garmin
        if garmin is None:
            try:
                garmin = login()
            except Exception as e:
                raise LoginFailed(f"Garmin login failed: {e}") from e
        return garmin

    outcomes = []
    for row in pending_rows(conn):
        try:
            outcome = _process(conn, get_garmin, row, today)
        except (LoginFailed, GarminConnectAuthenticationError):
            raise
        except Exception as e:  # noqa: BLE001 -- recorded on the row and announced
            logger.exception("Workout #%s failed", row["id"])
            conn.rollback()
            final = row["attempts"] + 1 >= MAX_ATTEMPTS
            outcome = Outcome(row["id"], row["day"], _name(row), "error" if final else "retry",
                              f"{type(e).__name__}: {e}"[:300])
        if not _record_status(conn, row, outcome.status, outcome.detail):
            logger.info("Workout #%s changed during the push; the next run picks it up", row["id"])
            continue
        logger.info("%s", outcome.line())
        outcomes.append(outcome)
    return outcomes


def dry_run(conn: psycopg.Connection, today: dt.date | None = None) -> list[str]:
    """What `run` would do, without Garmin calls or database writes."""
    today = today or dt.date.today()
    lines = []
    for row in pending_rows(conn):
        spec = row["spec"]
        head = f"#{row['id']} {row['day']} rev {row['revision']}"
        if row["cancelled"] or spec is None:
            target = f"delete Garmin workout {row['garmin_workout_id']}" if row["garmin_workout_id"] else "nothing on Garmin"
            lines.append(f"{head}: cancel ({target})")
            continue
        try:
            workout_spec.validate(spec, row["day"], today)
        except workout_spec.SpecError as e:
            lines.append(f"{head}: REJECT {e}")
            continue
        if not row["garmin_workout_id"]:
            action = "upload and schedule"
        elif row["garmin_day"] == row["day"] and row["garmin_sport"] == spec["sport"]:
            action = f"update Garmin workout {row['garmin_workout_id']} in place"
        else:
            action = f"replace Garmin workout {row['garmin_workout_id']} (day or sport changed)"
        workout = workout_spec.build(spec, row["id"])
        lines.append(f"{head}: {action}: {spec['name']}, ~{workout.estimatedDurationInSecs // 60} min")
        lines.append(json.dumps(workout.to_dict(), indent=2, default=str))
    return lines


def format_message(outcomes: list[Outcome]) -> str:
    return "\n".join(["📅 Garmin calendar:"] + [o.line() for o in outcomes])
