# Project instructions

Shared instructions for AI assistants working on this repo (GitHub
Copilot reads this file; Claude Code imports it from `.claude/CLAUDE.md`).

## What this is

Personal Garmin Connect automation: a daily sync of activities and
wellness data into Postgres, anomaly signals with Telegram alerts, and
pushing structured workouts from a half-marathon training plan to the
Garmin calendar. Python, `python-garminconnect`, Postgres and launchd on a
dedicated Mac mini; GitHub Actions only for the agent runner and PR checks.

- [README.md](../README.md) — setup and how to run.
- [docs/PLAN.md](../docs/PLAN.md) — original design rationale.
- [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) — components and data flow (UML).
- [docs/AUTOMATION_PLAN.md](../docs/AUTOMATION_PLAN.md) — current work:
  scheduled calendar updates from the Mac mini.
- [docs/adr/](../docs/adr/) — architecture decision records.
- [training_plan/](../training_plan/) — the plan, progress log, and
  [COACHING_RULES.md](../training_plan/COACHING_RULES.md).

## Starting a conversation

The agent's clone only changes when someone pulls it, and merged PRs
change these instructions and the scripts. So, first thing:

1. If the clone is on `master` with no local changes, run
   `git pull --ff-only`; if `requirements.txt` changed, also
   `uv pip install --python .venv -r requirements.txt`. On another
   branch or with local changes, say how far behind `origin/master` it is
   instead of pulling.
2. Before analysing workouts or changing the plan, run
   `scripts/plan_cli.py status` and mention any WARN line: it says whether
   the data is current and the sync service is working.

## Public repo — data rules

This repo is public on purpose. Never commit (and flag in review):

- Health/personal data: activities, laps, wellness, injury details,
  planned-workout rows — these live in Postgres (`DATABASE_URL`).
- Credentials: Garmin session tokens (`*garmin_tokens*.json`), `.env`,
  Telegram tokens, PATs.
- Raw exports (`past_workouts/`, `data/`) — GPS tracks and per-second HR.

`training_plan/` is the deliberate exception: summary-level numbers only
(paces, HR bands, VO2max checkpoints). See
[ADR 0003](../docs/adr/0003-health-data-in-external-postgres.md).

## Conventions

- Repo root holds only `README.md` among documents; all other docs go in
  `docs/`.
- Every new architectural decision (new dependency, storage, runtime,
  auth, integration, workflow shape) gets a new ADR in `docs/adr/`
  (next number, never renumber) and a row in `docs/adr/README.md`. A
  replaced decision is marked `Superseded by ADR NNNN`, not deleted.
- Match the surrounding code: module docstrings explain *why* and link to
  PLAN.md / ADRs; type hints; `from __future__ import annotations`.
- Keep "detect" (`garmin_sync/signals.py`) separate from "decide" (plan
  adjustment) — [ADR 0005](../docs/adr/0005-separate-detection-from-plan-adjustment.md).
- Garmin login in automation resumes from a stored token, never a
  password login — [ADR 0004](../docs/adr/0004-token-only-garmin-session-in-automation.md).
- When code starts relying on a change to `garmin_sync/schema.sql`, bump
  the `schema_version` value there and `SCHEMA_VERSION` in
  `garmin_sync/db.py` together: the service then waits, with one alert,
  until the admin applies the schema.

## Issues, branches, commits, PRs

Every change traces to a GitHub issue
([ADR 0007](../docs/adr/0007-github-issues-as-task-tracker.md)):

- Branch `<issue>-<short-slug>`, e.g. `42-sync-calendar`.
- Commit subject ends with `(#N)` — `.githooks/commit-msg` adds it from
  the branch name.
- PR title without `(#N)`: squash merges use the PR title and GitHub
  appends the PR number, so `(#N)` would show up twice on `master`.
- PR description contains `Closes #N` (or `Fixes` / `Refs`); flag PRs in
  review that don't.

## Workouts and training analysis

Anything that builds Garmin workouts, edits the training plan, or
analyses runs must follow
[training_plan/COACHING_RULES.md](../training_plan/COACHING_RULES.md)
(treadmill formats in km/h and time steps, no treadmill pace comparison,
bike watts by feel, progress-log procedure).

To change a day's workout on the Garmin calendar (yesterday to 7 days
ahead), write a spec matching
[schemas/workout.schema.json](../schemas/workout.schema.json), check it
with `scripts/plan_cli.py validate-workout`, store it with `set-workout`
(or `cancel-workout`), and report the status from `list-workouts` a few
minutes later — the sync service pushes it, not you
([ADR 0011](../docs/adr/0011-workout-adjustments-as-data-code-as-prs.md)).
Changes further out belong to the phase plan, via a PR.

Today's activities reach the database within ~15 minutes between 06:00
and 23:00 (a Telegram message announces each one); later ones, and
wellness, arrive with the 06:30 run for the day before
([ADR 0014](../docs/adr/0014-check-for-todays-activities-every-15-minutes.md)).
To have a workout that just finished sooner, run
`scripts/plan_cli.py request-fetch` and check `activities` a few minutes
later. For plan versus
execution, query the `plan_vs_actual` view (`outcome`: done, missed,
upcoming, unplanned); rows with status `imported` are past calendar
workouts, read-only history.

## Verifying changes

- Python 3.12 in `.venv`; `pip install -r requirements.txt`.
- Scripts that write to Garmin must support `--dry-run`; use it before
  any real run.
- Calls needing the Garmin token or the database only work on the
  machine that holds them (the Mac mini); say so rather than faking a
  verification.
