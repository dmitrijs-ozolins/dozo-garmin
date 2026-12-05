#!/usr/bin/env python3
"""Manage planned workouts and injury flags (docs/PLAN.md Phase 2).

docs/PLAN.md originally sketched these as YAML files committed to the repo, but
this repo is public — personal training-plan and injury details stay out
of git entirely and live in the same Postgres DB as everything else.

Day-by-day workouts for Garmin (docs/adr/0011): `set-workout` stores a
JSON spec (schemas/workout.schema.json) for a day; the sync service
validates it and puts it on the Garmin calendar within ~5 minutes, then
`list-workouts` shows the outcome. `add-workout` stays for plain notes
that never go to Garmin.

`status` says whether the data is current and the sync service is
working (garmin_sync/status.py): run it before analysing anything.

Usage:
    python scripts/plan_cli.py status                        # is everything current?
    python scripts/plan_cli.py validate-workout spec.json [--date 2026-12-05]
    python scripts/plan_cli.py set-workout 2026-12-05 spec.json      # new
    python scripts/plan_cli.py set-workout 2026-12-05 - --id 12 < spec.json  # change #12
    python scripts/plan_cli.py cancel-workout 12
    python scripts/plan_cli.py request-fetch [NOTE]          # today's activities now, not in ~15 min
    python scripts/plan_cli.py add-workout 2026-09-01 running "Easy 8km"
    python scripts/plan_cli.py add-injury 2026-08-20 "Left knee soreness" --severity warning
    python scripts/plan_cli.py resolve-injury 3
    python scripts/plan_cli.py list-workouts [--from-date DATE] [--to-date DATE]
    python scripts/plan_cli.py list-injuries [--active-only]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
from psycopg.types.json import Jsonb

from garmin_sync import status, workout_spec
from garmin_sync.db import connect


def _read_spec(path: str) -> dict:
    text = sys.stdin.read() if path == "-" else Path(path).read_text()
    return json.loads(text)


def _checked_spec(args: argparse.Namespace) -> dict:
    """Validate here for quick feedback; the service validates again."""
    spec = _read_spec(args.spec)
    day = dt.date.fromisoformat(args.date) if args.date else None
    try:
        workout_spec.validate(spec, day)
    except workout_spec.SpecError as e:
        sys.exit(f"Invalid workout: {e}")
    return spec


def validate_workout(args: argparse.Namespace) -> None:
    spec = _checked_spec(args)
    print(f"OK: {spec['name']}, ~{workout_spec.estimated_seconds(spec) // 60} min")


def set_workout(args: argparse.Namespace) -> None:
    spec = _checked_spec(args)
    with connect() as conn:
        if args.id is None:
            row = conn.execute(
                """
                INSERT INTO planned_workouts (day, workout_type, description, spec)
                VALUES (%s, %s, %s, %s) RETURNING id
                """,
                (args.date, spec["sport"], spec["name"], Jsonb(spec)),
            ).fetchone()
        else:
            row = conn.execute(
                """
                UPDATE planned_workouts
                SET day = %s, workout_type = %s, description = %s, spec = %s, cancelled = false
                WHERE id = %s RETURNING id
                """,
                (args.date, spec["sport"], spec["name"], Jsonb(spec), args.id),
            ).fetchone()
            if row is None:
                sys.exit(f"No planned_workouts entry with id {args.id}")
        conn.commit()
    print(f"#{row['id']} {args.date} {spec['name']}: pending; the sync service picks it up within ~5 minutes")


def cancel_workout(args: argparse.Namespace) -> None:
    with connect() as conn:
        result = conn.execute("UPDATE planned_workouts SET cancelled = true WHERE id = %s", (args.id,))
        conn.commit()
    if result.rowcount == 0:
        sys.exit(f"No planned_workouts entry with id {args.id}")
    print(f"#{args.id}: cancellation pending; the sync service removes it from Garmin within ~5 minutes")


def add_workout(args: argparse.Namespace) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO planned_workouts (day, workout_type, description) VALUES (%s, %s, %s)",
            (args.date, args.type, args.description),
        )
        conn.commit()
    print(f"Added planned {args.type} on {args.date}")


def add_injury(args: argparse.Namespace) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO injury_log (day, severity, note) VALUES (%s, %s, %s)",
            (args.date, args.severity, args.note),
        )
        conn.commit()
    print(f"Logged injury flag on {args.date}")


def resolve_injury(args: argparse.Namespace) -> None:
    with connect() as conn:
        result = conn.execute(
            "UPDATE injury_log SET status = 'resolved', resolved_at = now() WHERE id = %s",
            (args.id,),
        )
        conn.commit()
        if result.rowcount == 0:
            print(f"No injury_log entry with id {args.id}")
            return
    print(f"Marked injury #{args.id} resolved")


def request_fetch(args: argparse.Namespace) -> None:
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO sync_requests (note) VALUES (%s) RETURNING id", (args.note,)
        ).fetchone()
        conn.commit()
    print(f"Fetch request #{row['id']}: yesterday's and today's activities arrive within ~5 minutes "
          "(at most one fetch per 10 minutes); see sync_requests.status")


def show_status(args: argparse.Namespace) -> None:
    with connect() as conn:
        checks = status.report(conn)
    for check in checks:
        print(check.line())


def list_workouts(args: argparse.Namespace) -> None:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, day, workout_type, description, status, status_detail, cancelled
            FROM planned_workouts
            WHERE (%(from_date)s::date IS NULL OR day >= %(from_date)s)
              AND (%(to_date)s::date IS NULL OR day <= %(to_date)s)
            ORDER BY day
            """,
            {"from_date": args.from_date, "to_date": args.to_date},
        ).fetchall()
    for r in rows:
        status = "cancelling" if r["cancelled"] and r["status"] == "pending" else r["status"] or "note"
        line = f"#{r['id']:<4} {r['day']}  {r['workout_type'] or '-':12} {status:10} {r['description'] or ''}"
        print(f"{line}  ({r['status_detail']})" if r["status_detail"] else line)


def list_injuries(args: argparse.Namespace) -> None:
    with connect() as conn:
        query = "SELECT id, day, status, severity, note FROM injury_log"
        if args.active_only:
            query += " WHERE status = 'active'"
        query += " ORDER BY day"
        rows = conn.execute(query).fetchall()
    for r in rows:
        print(f"#{r['id']:<4} {r['day']}  {r['status']:8} {r['severity'] or '-':8} {r['note'] or ''}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("status", help="Is the data current and the sync service working?")
    p.set_defaults(func=show_status)

    p = sub.add_parser("validate-workout", help="Check a workout spec without saving it")
    p.add_argument("spec", help="JSON file, or - for stdin")
    p.add_argument("--date", default=None, help="YYYY-MM-DD; also check the date window")
    p.set_defaults(func=validate_workout)

    p = sub.add_parser("set-workout", help="Put a workout on a day's Garmin calendar (or change one)")
    p.add_argument("date", help="YYYY-MM-DD, yesterday to 7 days ahead")
    p.add_argument("spec", help="JSON file, or - for stdin")
    p.add_argument("--id", type=int, default=None, help="change this existing entry instead of adding one")
    p.set_defaults(func=set_workout)

    p = sub.add_parser("cancel-workout", help="Remove a workout from the Garmin calendar")
    p.add_argument("id", type=int)
    p.set_defaults(func=cancel_workout)

    p = sub.add_parser("request-fetch", help="Ask the sync service to fetch today's activities now "
                       "(it also checks every 15 minutes, 06:00-23:00)")
    p.add_argument("note", nargs="?", default=None)
    p.set_defaults(func=request_fetch)

    p = sub.add_parser("add-workout", help="Add a plain note (never sent to Garmin)")
    p.add_argument("date", help="YYYY-MM-DD")
    p.add_argument("type", help="Free-form label, e.g. running, cycling, rest")
    p.add_argument("description")
    p.set_defaults(func=add_workout)

    p = sub.add_parser("add-injury", help="Flag an active injury")
    p.add_argument("date", help="YYYY-MM-DD")
    p.add_argument("note")
    p.add_argument("--severity", default="warning")
    p.set_defaults(func=add_injury)

    p = sub.add_parser("resolve-injury", help="Mark an injury_log entry resolved")
    p.add_argument("id", type=int)
    p.set_defaults(func=resolve_injury)

    p = sub.add_parser("list-workouts")
    p.add_argument("--from-date", dest="from_date", default=None)
    p.add_argument("--to-date", dest="to_date", default=None)
    p.set_defaults(func=list_workouts)

    p = sub.add_parser("list-injuries")
    p.add_argument("--active-only", action="store_true")
    p.set_defaults(func=list_injuries)

    args = parser.parse_args()
    load_dotenv()
    args.func(args)


if __name__ == "__main__":
    main()
