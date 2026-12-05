"""Fetch activities on request (issue #53; the "check now" of docs/adr/0011).

Since docs/adr/0014 the calendar job also checks today's activities every
15 minutes on its own (garmin_sync/activity_poll.py); a request is for a
workout that just finished.

The daily run fetches yesterday at 06:30, so a workout done today would
reach the database only the next morning. Instead the agent inserts a
row into sync_requests (`plan_cli.py request-fetch`). The calendar job,
every 5 minutes, calls `handle` here: one fetch of yesterday's and
today's activities and laps covers every pending request.

Limits, because the agent decides when to ask:
* at most one fetch per MIN_INTERVAL; requests that arrive sooner wait
  for the next run, so flooding the table costs nothing;
* activities and laps only: wellness for today isn't final, and the
  daily run handles it and the anomaly checks.

A failed fetch marks the requests 'error' (no retry: the agent can ask
again). A login or auth failure stops the run instead, leaving them
pending for the next one.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from typing import Callable

import psycopg
from garminconnect import Garmin, GarminConnectAuthenticationError

from garmin_sync.activities import sync_activities

logger = logging.getLogger(__name__)

MIN_INTERVAL = dt.timedelta(minutes=10)


@dataclass
class FetchResult:
    start: dt.date
    end: dt.date
    status: str  # done | error
    activities: list[str]
    detail: str = ""

    def line(self) -> str:
        span = f"{self.start:%d.%m}–{self.end:%d.%m}"
        if self.status == "error":
            return f"❌ Activity fetch {span} failed: {self.detail}"
        names = ", ".join(self.activities) if self.activities else "none"
        return f"🔄 Activities {span}: {len(self.activities)} ({names})"


def pending_ids(conn: psycopg.Connection) -> list[int]:
    rows = conn.execute("SELECT id FROM sync_requests WHERE handled_at IS NULL ORDER BY id").fetchall()
    return [r["id"] for r in rows]


def too_soon(conn: psycopg.Connection) -> bool:
    row = conn.execute(
        "SELECT now() - max(handled_at) < %s AS soon FROM sync_requests WHERE status = 'done'",
        (MIN_INTERVAL,),
    ).fetchone()
    return bool(row["soon"])


def _finish(conn: psycopg.Connection, ids: list[int], status: str, detail: str) -> None:
    conn.execute(
        "UPDATE sync_requests SET handled_at = now(), status = %s, detail = %s WHERE id = ANY(%s)",
        (status, detail[:300], ids),
    )
    conn.commit()


def handle(conn: psycopg.Connection, get_garmin: Callable[[], Garmin],
           today: dt.date | None = None) -> FetchResult | None:
    """Serve pending requests with one fetch; None if there was nothing to do.

    `get_garmin` logs in lazily (shared with the calendar sync) and raises
    on login failure, which ends the run.
    """
    ids = pending_ids(conn)
    if not ids:
        return None
    if too_soon(conn):
        logger.info("Fetch requested, but the last one was under %s ago; waiting", MIN_INTERVAL)
        return None

    today = today or dt.date.today()
    start = today - dt.timedelta(days=1)
    garmin = get_garmin()
    try:
        stored = sync_activities(conn, garmin, start.isoformat(), today.isoformat())
        conn.commit()
    except GarminConnectAuthenticationError:
        conn.rollback()
        raise
    except Exception as e:  # noqa: BLE001 -- recorded and announced
        logger.exception("Activity fetch failed")
        conn.rollback()
        detail = f"{type(e).__name__}: {e}"
        _finish(conn, ids, "error", detail)
        return FetchResult(start, today, "error", [], detail[:300])

    names = [a.get("activityName") or "?" for a in stored]
    _finish(conn, ids, "done", f"{len(stored)} activities")
    return FetchResult(start, today, "done", names)


def dry_run(conn: psycopg.Connection) -> list[str]:
    ids = pending_ids(conn)
    if not ids:
        return []
    when = "waits: last fetch under 10 minutes ago" if too_soon(conn) else "would fetch yesterday and today"
    return [f"{len(ids)} fetch request(s): {when}"]
