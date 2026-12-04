# Automated Garmin calendar updates (Mac mini)

Goal: the workout schedule lands on the Garmin Connect calendar
automatically, on a schedule, from a dedicated Mac mini — no manual
`push_week_runs.py --week N` runs.

## Where things stand (2026-11-03)

- **Calendar push is manual.** `scripts/push_week_runs.py` holds a
  hand-written builder function per workout (`build_p2w1_tuesday`, ...)
  and a `WEEKS` dict; it's run by hand with `--week N`. Every reschedule
  ("Tue missed → moved to Wed") means editing Python, and in-place fixes
  rely on hardcoded IDs (`ALREADY_PUSHED_IDS`, workout_id comments).
- **Daily data sync lived on GitHub Actions** (`.github/workflows/daily-sync.yml`),
  re-uploading the rotated Garmin token to the `GARMIN_TOKENS` secret via
  `GH_SECRETS_PAT` after each run. It was manual-only (`workflow_dispatch`)
  from #9: no database existed, so the scheduled runs only failed.
  Retired in step 4.
- **Postgres runs on the mini** (#32, [ADR 0009](adr/0009-local-postgres-on-mac-mini.md),
  [MAC_MINI_SETUP §12](MAC_MINI_SETUP.md)). GitHub-hosted runners can't
  reach it, which is one more reason for step 4.
- **The library already supports the missing pieces.** `garminconnect`
  0.3.11 has `get_scheduled_workouts`, `schedule_workout`,
  `unschedule_workout`, `update_workout`, `delete_workout`.

## Steps

### 1. Plan as data, not Python

**Done differently, per [ADR 0011](adr/0011-workout-adjustments-as-data-code-as-prs.md):**
day-by-day workouts are JSON specs in Postgres (`planned_workouts.spec`,
[`schemas/workout.schema.json`](../schemas/workout.schema.json)), not
YAML in this public repo. `garmin_sync/workout_spec.py` validates them and
builds the Garmin workout; `plan_cli.py set-workout` stores one. Converting
the remaining `WEEKS` entries is no longer needed: past weeks are on
Garmin already, and new days go in as specs. The original plan, for
reference:

- One file per week, e.g. `training_plan/weeks/p2w3.yaml`: date →
  workout name, sport, steps (warmup by time, repeats, km/h or pace
  targets, HR caps, incline).
- One generic builder turns a step spec into a `RunningWorkout` /
  `CyclingWorkout`, reusing the existing helpers in `push_week_runs.py`
  (`time_step`, `distance_step`, `hr_target`, `pace_target`,
  `power_target`, `lap_button_step`).
- Rescheduling = editing a date in YAML, no code changes.
- Start by converting the current and next week from `WEEKS` to YAML.
- Respect the existing workout-format conventions (treadmill intervals at
  1% in km/h with time steps, hills at 5% max 16 reps with time-based
  warmup, no treadmill pace comparison).

### 2. Idempotent calendar sync

**Done** as `scripts/sync_calendar.py` (`garmin_sync/calendar_sync.py`),
run every 5 minutes by `launchd/dozo-garmin.calendar.plist`
([MAC_MINI_SETUP §13.9](MAC_MINI_SETUP.md)). It is driven by pending rows
rather than a diff against Garmin: the trigger on `planned_workouts`
marks changed rows, the service records Garmin IDs per row, and touches
only workouts carrying its marker. The original plan:

- New `scripts/sync_calendar.py --horizon 14d`: compare the desired
  workouts (YAML) against what's scheduled on Garmin in that window.
  - missing → upload + schedule
  - content changed → `update_workout` in place
  - removed / moved → unschedule (and delete if it's one we created)
- Only ever touch workouts this tool created: tag them with a marker in
  the description, and keep a mapping table in Postgres
  (date → workout_id, schedule_id, content hash). This replaces
  `ALREADY_PUSHED_IDS`.
- Re-running must be a no-op — that's what makes scheduling it safe.
- Support `--dry-run` that prints the planned diff.

### 3. Mac mini runtime (launchd)

- **Done, as a service user** ([ADR 0010](adr/0010-sync-service-user-holds-garmin-credentials.md),
  [MAC_MINI_SETUP §13](MAC_MINI_SETUP.md)): the hidden `_garminsync` user
  has its own clone (reset to `origin/master` before each run), `.venv`,
  `.env` (`DATABASE_URL` + Telegram vars) and Garmin token. The agent has
  none of these. Residential IP → much less CAPTCHA risk than GitHub's
  datacenter runners.
- System LaunchDaemon `launchd/dozo-garmin.sync.plist`, daily 06:30, runs
  `scripts/sync_service.sh`; the calendar sync runs the same script with
  `--calendar` every 5 minutes. Unlike cron, launchd runs a missed job when the machine
  wakes. Failures → Telegram; logs in `/opt/garmin-sync/log/`.
- Keep the box up: `sudo pmset -a sleep 0 autorestart 1`. LaunchDaemons
  start at boot without anyone logged in, but with FileVault on the Mac
  waits for a password after a reboot — accept that or disable FileVault
  on this machine.

### 4. Move the daily sync off GitHub Actions

**Done** (#56, [ADR 0013](adr/0013-mac-mini-owns-the-garmin-session.md)).

- Garmin rotates the refresh token. If GitHub Actions and the Mac mini
  both use the same Garmin login, whichever refreshes first breaks the
  other. One machine must own the token.
- Run `scripts/daily_sync.py` from launchd on the mini, reading the local
  token file. **Done** (§13): `GARMIN_TOKENS` holds the file's path, and
  garminconnect writes the rotated token back to it.
- Remove the `schedule:` trigger from `daily-sync.yml` (optionally keep
  `workflow_dispatch`), drop the token re-upload step, and retire the
  `GH_SECRETS_PAT` / `GARMIN_TOKENS` secrets. **Done**: the workflow and
  the re-upload code are deleted; the admin deletes the secret
  ([MAC_MINI_SETUP §13.7](MAC_MINI_SETUP.md) step 5).
- Update README.md "One-time setup" / "Phase 1" to describe the Mac mini
  setup instead of GitHub Actions. **Done.**

### 5. (Optional) Auto-adjusting plan via Claude

- Weekly (or on a missed-workout signal), launchd runs `claude -p` on the
  mini: reads the phase plan (`training_plan/phases/`), last week's
  activities + `signals` from Postgres, and the workout-format rules;
  writes next week's YAML.
- Step 2 then pushes it; Telegram sends a summary so changes can be
  vetoed before the week starts.
- This is the "plan-adjuster" from PLAN.md's open follow-ups. Keep it
  separate from detection (signals), as PLAN.md requires.

## Order

1 → 2 → verify manually (`--dry-run`, then a real run) → 3 + 4 →
run stable for a couple of weeks → 5 if wanted.

## Open decision

What "automatic" means:

- **(a)** Weeks are still written by hand (Dima or Claude in a session)
  as YAML; the mini only keeps the Garmin calendar in sync with it.
- **(b)** The mini also generates/adjusts weeks itself via `claude -p`.

Recommendation: start with (a); (b) builds on it.

## Dependency updates

Dependabot (`.github/dependabot.yml`,
[ADR 0008](adr/0008-dependabot-version-updates.md)) opens PRs referencing
standing issue #15. Review checklist:

- `garminconnect` bumps come alone: check the changelog, then
  `push_week_runs.py --dry-run` and a token login on the mini before
  merging.
- GitHub Actions major bumps: read the release notes for breaking changes.
