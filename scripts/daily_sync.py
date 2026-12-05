#!/usr/bin/env python3
"""Phase 2 — daily automated sync (docs/PLAN.md).

Runs on the Mac mini from launchd as the sync service user (MAC_MINI_SETUP
§13; ADR 0013), or locally for testing. Each run: resumes the Garmin
session from GARMIN_TOKENS, fetches one day's activities + wellness data
(sleep, HRV, resting HR, Body Battery, training readiness/status), stores
it in Postgres, and runs the anomaly checks in garmin_sync/signals.py.

Usage:
    python scripts/daily_sync.py                        # yesterday (UTC)
    python scripts/daily_sync.py --date 2026-08-20
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from garmin_sync.activities import sync_activities
from garmin_sync.auth import login_from_env
from garmin_sync.db import check_schema, connect, log_sync_run, upsert_wellness_day
from garmin_sync.notify import format_signals_message, send_telegram_message
from garmin_sync.signals import run_all_checks
from garmin_sync.wellness import fetch_wellness_day

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("daily_sync")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--date", default=None, help="YYYY-MM-DD; defaults to yesterday (UTC)")
    args = parser.parse_args()

    load_dotenv()
    day = args.date or (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)).isoformat()

    with connect() as conn:
        check_schema(conn)  # before logging in: nothing to do against an old schema

    garmin = login_from_env()
    logger.info("Logged in as %s. Syncing %s", garmin.full_name or garmin.display_name, day)

    wellness = fetch_wellness_day(garmin, day)

    with connect() as conn:
        activities = sync_activities(conn, garmin, day, day)
        upsert_wellness_day(conn, wellness)
        signals = run_all_checks(conn, day)
        log_sync_run(conn, "daily", day, day, len(activities), "ok")
        conn.commit()

    logger.info("Synced %d activities + wellness for %s", len(activities), day)

    if signals:
        try:
            send_telegram_message(format_signals_message(day, signals))
        except Exception:
            # Notification is best-effort -- a bad/missing Telegram config
            # shouldn't turn an otherwise-successful sync into a failed run.
            logger.exception("Failed to send Telegram notification for %d signal(s)", len(signals))



if __name__ == "__main__":
    main()
