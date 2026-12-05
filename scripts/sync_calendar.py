#!/usr/bin/env python3
"""Push pending planned workouts to the Garmin calendar (docs/adr/0011),
serve activity fetch requests (issue #53), and check for today's new
activities every 15 minutes (docs/adr/0014).

Run every 5 minutes by the sync service (scripts/sync_service.sh
--calendar, as _garminsync). The logic is in garmin_sync/calendar_sync.py,
garmin_sync/sync_requests.py and garmin_sync/activity_poll.py. Logs into
Garmin only when something needs it, at most once per run, and announces
every outcome on Telegram. Stops first if the database schema is older
than the code (garmin_sync/db.py check_schema).

Usage:
    python scripts/sync_calendar.py            # process pending rows
    python scripts/sync_calendar.py --dry-run  # show what it would do: no Garmin calls, no writes

Exit codes: 0 done (row failures are recorded and announced, not raised),
1 the run itself failed (database, Garmin login), 3 another run holds the
lock.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from garmin_sync import activity_poll, calendar_sync, sync_requests
from garmin_sync.auth import lazy_login, login_from_env
from garmin_sync.db import check_schema, connect, log_sync_run
from garmin_sync.notify import send_telegram_message

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("sync_calendar")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="no Garmin calls, no database writes")
    args = parser.parse_args()
    load_dotenv()

    with connect() as conn:
        check_schema(conn)
        if args.dry_run:
            fetch_lines = sync_requests.dry_run(conn)  # a fetch replaces the check
            lines = calendar_sync.dry_run(conn) + (fetch_lines or activity_poll.dry_run(conn))
            print("\n".join(lines) if lines else "Nothing pending.")
            return 0

        if not calendar_sync.try_lock(conn):
            logger.info("Another calendar sync is running; skipping")
            return 3

        garmin = lazy_login(login_from_env)
        outcomes = calendar_sync.run(conn, garmin)
        fetch = sync_requests.handle(conn, garmin)
        poll = activity_poll.poll(conn, garmin) if fetch is None and activity_poll.due(conn) else None

        if outcomes:
            summary = ", ".join(f"#{o.row_id} {o.status}" for o in outcomes)
            log_sync_run(conn, "calendar", None, None, 0, "ok", summary)
        if fetch:
            log_sync_run(conn, "fetch", fetch.start.isoformat(), fetch.end.isoformat(),
                         len(fetch.activities), fetch.status, fetch.detail)
        conn.commit()

    messages = []
    announce = [o for o in outcomes if o.status != "retry"]
    if announce:
        messages.append(calendar_sync.format_message(announce))
    if fetch:
        messages.append(fetch.line())
    if poll and poll.new:
        messages.append("\n".join(poll.lines()))
    if messages:
        try:
            send_telegram_message("\n\n".join(messages))
        except Exception:
            # Best effort, as in daily_sync.py: the outcome is in the database.
            logger.exception("Failed to send the Telegram announcement")
    return 0


if __name__ == "__main__":
    sys.exit(main())
