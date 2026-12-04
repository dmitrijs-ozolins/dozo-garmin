#!/usr/bin/env python3
"""Push pending planned workouts to the Garmin calendar (docs/adr/0011).

Run every 5 minutes by the sync service (scripts/sync_service.sh
--calendar, as _garminsync); the logic is in garmin_sync/calendar_sync.py.
Logs into Garmin only when a row needs it, and announces every outcome on
Telegram.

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

from garmin_sync.auth import login_from_env
from garmin_sync.calendar_sync import dry_run, format_message, run, try_lock
from garmin_sync.db import connect, log_sync_run
from garmin_sync.notify import send_telegram_message

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("sync_calendar")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="no Garmin calls, no database writes")
    args = parser.parse_args()
    load_dotenv()

    with connect() as conn:
        if args.dry_run:
            lines = dry_run(conn)
            print("\n".join(lines) if lines else "Nothing pending.")
            return 0

        if not try_lock(conn):
            logger.info("Another calendar sync is running; skipping")
            return 3

        outcomes = run(conn, login_from_env)
        if not outcomes:
            return 0

        summary = ", ".join(f"#{o.row_id} {o.status}" for o in outcomes)
        log_sync_run(conn, "calendar", None, None, 0, "ok", summary)
        conn.commit()

    announce = [o for o in outcomes if o.status != "retry"]
    if announce:
        try:
            send_telegram_message(format_message(announce))
        except Exception:
            # Best effort, as in daily_sync.py: the outcome is in the database.
            logger.exception("Failed to send the Telegram announcement")
    return 0


if __name__ == "__main__":
    sys.exit(main())
