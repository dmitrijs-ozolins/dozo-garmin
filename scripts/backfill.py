#!/usr/bin/env python3
"""One-off history backfill for plan-versus-execution analysis (issue #53).

Run once, by the admin, as the sync service (it needs the Garmin token;
MAC_MINI_SETUP §13.10). Reads from Garmin only. Three parts, in order:

  1. the planned workouts on the Garmin calendar → planned_workouts,
     status 'imported';
  2. activities and laps;
  3. daily wellness (skip with --no-wellness).

No anomaly checks or alerts for old days. Safe to rerun: everything is
upserted. The logic is in garmin_sync/history.py.

Usage:
    python scripts/backfill.py --from 2026-09-01 --dry-run   # read Garmin, write nothing
    python scripts/backfill.py --from 2026-09-01             # up to yesterday
    python scripts/backfill.py --from 2026-09-01 --to 2026-10-31 --no-wellness
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from garmin_sync import history
from garmin_sync.auth import login_from_env
from garmin_sync.db import check_schema, connect, log_sync_run

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("backfill")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="start", required=True, type=dt.date.fromisoformat, help="YYYY-MM-DD")
    parser.add_argument("--to", dest="end", type=dt.date.fromisoformat, default=None,
                        help="YYYY-MM-DD, at most yesterday (the default)")
    parser.add_argument("--no-wellness", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="read Garmin, write nothing")
    args = parser.parse_args()

    yesterday = dt.date.today() - dt.timedelta(days=1)
    end = args.end or yesterday
    if end > yesterday:
        parser.error(f"--to must be at most {yesterday}: today and later belong to the calendar sync")
    if args.start > end:
        parser.error("--from is after --to")

    load_dotenv()
    with connect() as conn:
        check_schema(conn)
    garmin = login_from_env()
    logger.info("Backfilling %s..%s%s", args.start, end, " (dry run)" if args.dry_run else "")

    with connect() as conn:
        target = None if args.dry_run else conn

        plan = history.import_plan(target, garmin, args.start, end)
        for line in plan.lines:
            print(f"  plan {line}")
        logger.info("Plan: %d calendar workouts%s, %d unconverted (raw kept), %d created by the calendar sync (skipped)",
                    plan.imported, "" if args.dry_run else " imported", len(plan.unconverted), plan.skipped_own)

        activities = history.backfill_activities(target, garmin, args.start, end)
        logger.info("Activities: %d", activities)

        days = 0
        if not args.no_wellness:
            days = history.backfill_wellness(target, garmin, args.start, end)
            logger.info("Wellness: %d days", days)

        if not args.dry_run:
            log_sync_run(conn, "backfill", args.start.isoformat(), end.isoformat(), activities, "ok",
                         f"{plan.imported} planned workouts, {days} wellness days")
            conn.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
