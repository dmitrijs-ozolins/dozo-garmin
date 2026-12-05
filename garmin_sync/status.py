"""Is the system up to date and working? (`plan_cli.py status`, issue #58)

A workout once went unseen because parts of the system were silently
behind: no fetch, an unapplied schema, a stale login. This answers, from
the database alone and with read access only, the questions the agent
should ask before analysing anything:

* can it log in, and is the schema as new as the code (garmin_sync/db.py
  SCHEMA_VERSION)? Is postgres/agent_role.sql applied?
* when did the daily sync last run, and did it work?
* is the calendar job alive? Its activity checks (sync_log kind 'poll',
  docs/adr/0014) are the heartbeat: every 15 minutes, 06:00–23:00;
* what is the latest stored activity;
* are fetch requests or calendar pushes stuck?

Read-only, so the agent's role (dozo_agent) can run it. The service's own
checks and alerts live in scripts/sync_service.sh.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import psycopg

from garmin_sync import activity_poll
from garmin_sync.db import SCHEMA_VERSION, schema_version

DAILY_MAX_AGE = dt.timedelta(hours=26)
HEARTBEAT_MAX_AGE = dt.timedelta(minutes=30)
STUCK_AFTER = dt.timedelta(minutes=15)


@dataclass
class Check:
    ok: bool
    text: str

    def line(self) -> str:
        return f"{'OK  ' if self.ok else 'WARN'} {self.text}"


def _when(ts: dt.datetime) -> str:
    return ts.astimezone().strftime("%Y-%m-%d %H:%M")


def _table(conn: psycopg.Connection, name: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL AS present", (name,)).fetchone()["present"]


def _database(conn: psycopg.Connection) -> list[Check]:
    user = conn.execute("SELECT current_user AS u").fetchone()["u"]
    version = schema_version(conn)
    text = f"Database: connected as {user}, schema version {version}, code needs {SCHEMA_VERSION}"
    if version < SCHEMA_VERSION:
        text += ". The admin applies schema.sql, then agent_role.sql (MAC_MINI_SETUP §13.9 step 1)"
    checks = [Check(version >= SCHEMA_VERSION, text)]

    granted = _table(conn, "sync_requests") and conn.execute(
        "SELECT to_regrole('dozo_agent') IS NOT NULL"
        " AND has_column_privilege('dozo_agent', 'sync_requests', 'note', 'INSERT') AS ok"
    ).fetchone()["ok"]
    checks.append(Check(bool(granted), "Agent grants: " + (
        "can request fetches" if granted else
        "dozo_agent can't insert fetch requests. The admin applies postgres/agent_role.sql (§13.9 step 1)")))
    return checks


def _daily(conn: psycopg.Connection) -> Check:
    row = conn.execute(
        "SELECT run_at, status, detail, now() - run_at AS age FROM sync_log"
        " WHERE kind = 'daily' ORDER BY run_at DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return Check(False, "Daily sync: never ran")
    ok = row["status"] == "ok" and row["age"] <= DAILY_MAX_AGE
    text = f"Daily sync: last run {_when(row['run_at'])} ({row['status']})"
    if row["age"] > DAILY_MAX_AGE:
        text += ", more than a day ago: is the 06:30 job loaded?"
    return Check(ok, text)


def _heartbeat(conn: psycopg.Connection, now: dt.datetime) -> Check:
    row = conn.execute(
        "SELECT run_at, kind, status, detail, now() - run_at AS age FROM sync_log"
        " WHERE kind IN ('poll', 'fetch') ORDER BY run_at DESC LIMIT 1"
    ).fetchone()
    window = f"{activity_poll.WINDOW_START:%H:%M}–{activity_poll.WINDOW_END:%H:%M}"
    if row is None:
        return Check(False, f"Activity checks: none recorded yet (every 15 min, {window}): is the calendar job running?")
    text = f"Activity checks: last {_when(row['run_at'])} ({row['status']}"
    text += f": {row['detail']})" if row["status"] not in ("ok", "done") and row["detail"] else ")"
    if not activity_poll.in_window(now):
        return Check(row["status"] in ("ok", "done"), f"{text}; none outside {window}, the 06:30 sync covers the rest")
    if row["age"] > HEARTBEAT_MAX_AGE:
        return Check(False, f"{text}, over 30 minutes ago: the calendar job may be stopped")
    return Check(row["status"] in ("ok", "done"), f"{text}; new activities arrive within ~15 minutes")


def _latest_activity(conn: psycopg.Connection) -> Check:
    row = conn.execute(
        "SELECT start_time_local, name, activity_type, fetched_at FROM activities"
        " ORDER BY start_time_local DESC NULLS LAST LIMIT 1"
    ).fetchone()
    if row is None:
        return Check(False, "Latest activity: none stored")
    return Check(True, f"Latest activity: {row['start_time_local']:%Y-%m-%d %H:%M} {row['name'] or ''}"
                       f" ({row['activity_type']}), stored {_when(row['fetched_at'])}")


def _requests(conn: psycopg.Connection) -> Check:
    if not _table(conn, "sync_requests"):
        return Check(False, "Fetch requests: no sync_requests table (schema not applied)")
    row = conn.execute(
        "SELECT count(*) AS n, now() - min(requested_at) AS age FROM sync_requests WHERE handled_at IS NULL"
    ).fetchone()
    if row["n"] == 0:
        return Check(True, "Fetch requests: none waiting")
    stuck = row["age"] > STUCK_AFTER
    return Check(not stuck, f"Fetch requests: {row['n']} waiting" + (
        ", the oldest over 15 minutes: is the calendar job running?" if stuck else ""))


def _calendar(conn: psycopg.Connection) -> Check:
    rows = conn.execute(
        """
        SELECT id, day, status, status_detail, now() - updated_at AS age
        FROM planned_workouts
        WHERE (status = 'pending' AND now() - updated_at > %s)
           OR (status IN ('error', 'rejected') AND day >= current_date - 1)
        ORDER BY day, id
        """,
        (STUCK_AFTER,),
    ).fetchall()
    if not rows:
        return Check(True, "Calendar pushes: nothing stuck or failed")
    items = "; ".join(
        f"#{r['id']} {r['day']} {'pending over 15 min' if r['status'] == 'pending' else r['status']}"
        + (f" ({r['status_detail']})" if r["status_detail"] else "")
        for r in rows
    )
    return Check(False, f"Calendar pushes: {items}")


def report(conn: psycopg.Connection, now: dt.datetime | None = None) -> list[Check]:
    now = now or dt.datetime.now()
    checks = _database(conn)
    checks += [_daily(conn), _heartbeat(conn, now), _latest_activity(conn), _requests(conn), _calendar(conn)]
    conn.rollback()  # read-only: end the transaction
    return checks
