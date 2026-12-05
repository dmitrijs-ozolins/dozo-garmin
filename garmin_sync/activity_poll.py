"""Fetch today's activities every 15 minutes (docs/adr/0014, issue #58).

#53 fetched a same-day workout only on request (`plan_cli.py
request-fetch`), so it reached the database only if the agent knew to
ask. Now the 5-minute calendar job also calls `poll` here when it's due:
one Garmin call lists today's activities, laps are fetched only for
activities the database hasn't seen, and each new one is announced on
Telegram, so you know the agent can see it.

* Due every POLL_INTERVAL between WINDOW_START and WINDOW_END, local
  time. Later activities arrive with the 06:30 daily run.
* A served fetch request counts as a check, so the two don't double up.
* Every check is recorded in sync_log (kind 'poll'), errors included:
  that is the "due" clock, and `plan_cli.py status` reads it as the
  calendar job's heartbeat.
* A Garmin error is recorded, not announced; the next check is 15 minutes
  later. A login or authentication failure stops the run instead, and the
  wrapper alerts once (scripts/sync_service.sh).
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

import psycopg
from garminconnect import Garmin, GarminConnectAuthenticationError

from garmin_sync.activities import fetch_activities, fetch_laps, to_activity_row, to_lap_row
from garmin_sync.db import log_sync_run, upsert_activity, upsert_laps

logger = logging.getLogger(__name__)

POLL_INTERVAL = dt.timedelta(minutes=15)
WINDOW_START = dt.time(6, 0)
WINDOW_END = dt.time(23, 0)


@dataclass
class PollResult:
    day: dt.date
    status: str  # ok | error
    new: list[dict[str, Any]] = field(default_factory=list)
    seen: int = 0
    detail: str = ""

    def lines(self) -> list[str]:
        """One Telegram line per new activity."""
        return [f"🏃 New activity: {describe(a)}" for a in self.new]


def describe(activity: dict[str, Any]) -> str:
    parts = []
    if activity.get("distance"):
        parts.append(f"{activity['distance'] / 1000:.1f} km")
    if activity.get("duration"):
        parts.append(f"{round(activity['duration'] / 60)} min")
    name = activity.get("activityName") or (activity.get("activityType") or {}).get("typeKey") or "activity"
    return f"{name} ({', '.join(parts)})" if parts else name


def in_window(now: dt.datetime) -> bool:
    return WINDOW_START <= now.time() < WINDOW_END


def due(conn: psycopg.Connection, now: dt.datetime | None = None) -> bool:
    """Inside the window, and no check or served fetch request for POLL_INTERVAL."""
    if not in_window(now or dt.datetime.now()):
        return False
    row = conn.execute(
        "SELECT coalesce(now() - max(run_at) >= %s, true) AS due FROM sync_log WHERE kind IN ('poll', 'fetch')",
        (POLL_INTERVAL,),
    ).fetchone()
    return bool(row["due"])


def poll(conn: psycopg.Connection, get_garmin: Callable[[], Garmin], today: dt.date | None = None) -> PollResult:
    """Store today's activities; laps only for ones not stored before.

    `get_garmin` logs in lazily (shared with the rest of the run) and raises
    on login failure, which ends the run.
    """
    today = today or dt.date.today()
    garmin = get_garmin()
    day = today.isoformat()
    try:
        summaries = [a for a in fetch_activities(garmin, day, day) if a.get("activityId") is not None]
        ids = [a["activityId"] for a in summaries]
        known = {r["activity_id"] for r in conn.execute(
            "SELECT activity_id FROM activities WHERE activity_id = ANY(%s)", (ids,)).fetchall()}
        new = []
        for activity in summaries:
            upsert_activity(conn, to_activity_row(activity))
            if activity["activityId"] not in known:
                laps = fetch_laps(garmin, activity["activityId"])
                upsert_laps(conn, activity["activityId"], [to_lap_row(lap, i) for i, lap in enumerate(laps)])
                new.append(activity)
        result = PollResult(today, "ok", new, len(summaries), f"{len(new)} new")
    except GarminConnectAuthenticationError:
        conn.rollback()
        raise
    except Exception as e:  # noqa: BLE001 -- recorded; the next check is 15 minutes away
        logger.exception("Activity check failed")
        conn.rollback()
        result = PollResult(today, "error", detail=f"{type(e).__name__}: {e}"[:300])

    log_sync_run(conn, "poll", day, day, result.seen, result.status, result.detail)
    conn.commit()
    return result


def dry_run(conn: psycopg.Connection, now: dt.datetime | None = None) -> list[str]:
    return ["would check today's activities"] if due(conn, now) else []
