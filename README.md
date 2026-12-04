# dozo-garmin

Garmin Connect daily automated sync, for workout analysis and
training-plan adjustment. Design rationale lives in [docs/PLAN.md](docs/PLAN.md);
this file is the "how to actually run it" doc. The in-progress plan for
scheduled Garmin calendar updates from a Mac mini is in
[docs/AUTOMATION_PLAN.md](docs/AUTOMATION_PLAN.md). Architecture decisions
are recorded in [docs/adr/](docs/adr/).

**This repo is public.** No raw health data, session tokens, or injury
details are ever committed to it — they live in a Postgres database on
the Mac mini and in local or secret files. The exception is the training plan:
`training_plan/` (the plan itself, its analysis, and the progress log with
pace/heart-rate/VO2max checkpoints) is deliberately committed and fine to
be public. See "Where data lives" below before you add anything else to
this repo.

## Where data lives

| What | Where | Why |
|---|---|---|
| Activities, laps, wellness, signals, planned workouts, injury log | Postgres on the Mac mini, under its own service user ([ADR 0009](docs/adr/0009-local-postgres-on-mac-mini.md)), via `DATABASE_URL` | Health/personal data — never in git, since the repo is public |
| Garmin session token | `GARMIN_TOKENS` GitHub Actions secret, auto-rotated by the workflow via a PAT | Grants account access — never in git either |
| Telegram bot token / chat id | `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` GitHub Actions secrets | Grants bot messaging access — never in git |
| Training plan, plan analysis, progress log (`training_plan/`) | This repo | Deliberately public — summary-level numbers only (paces, HR bands, VO2max checkpoints) |
| Raw activity exports (`past_workouts/*.tcx`) | Local disk only, git-ignored | Contain GPS tracks (home/route locations) and per-second HR — never in git |
| Code, schema, workflow | This repo | Nothing sensitive |

## One-time setup

The database lives on the Mac mini, which GitHub-hosted runners can't
reach, so the daily sync is manual-only for now (see Phase 1 below).

1. **Postgres.** On the Mac mini, follow
   [docs/MAC_MINI_SETUP.md §12](docs/MAC_MINI_SETUP.md#12-postgres-admin):
   a local server under a dedicated service user, no network access, and a
   sync role that can only SELECT, INSERT and UPDATE. For a throwaway dev
   database anywhere else, any Postgres works. The sync doesn't create
   tables itself, so apply the schema once:
   `psql "$DATABASE_URL" -f garmin_sync/schema.sql`.

2. **Install dependencies:**

   ```bash
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env   # fill in DATABASE_URL
   git config core.hooksPath .githooks   # every commit needs an issue ref (docs/adr/0007)
   ```

3. **Phase 0 — bootstrap Garmin auth (local, interactive, one-time):**

   ```bash
   python scripts/bootstrap_auth.py
   ```

   Prompts for your Garmin email/password (or reads `GARMIN_EMAIL` /
   `GARMIN_PASSWORD` from the environment) and an MFA code if you have MFA
   enabled, then writes a small session-token file to
   `~/.dozo-garmin/garmin_tokens.json` — deliberately outside the repo.
   The script prints the exact next steps; the short version:

   > On the Mac mini the daily sync runs as the `_garminsync` service user
   > instead, with its own token and `.env`
   > ([MAC_MINI_SETUP §13](docs/MAC_MINI_SETUP.md), ADR 0010). The GitHub
   > Actions secrets below stay until that cut-over is verified and the
   > workflow is retired.

4. **Set GitHub Actions secrets** (repo Settings → Secrets and variables →
   Actions):

   - `DATABASE_URL` — not needed for now: the Mac mini database isn't
     reachable from GitHub-hosted runners.
   - `GARMIN_TOKENS` — contents of `~/.dozo-garmin/garmin_tokens.json` from
     step 3 (`gh secret set GARMIN_TOKENS < ~/.dozo-garmin/garmin_tokens.json`,
     or paste it into the UI).
   - `GH_SECRETS_PAT` — a fine-grained [Personal Access Token](https://github.com/settings/tokens?type=beta)
     scoped to *only this repo*, with **Secrets: write** permission (repo
     secrets, not Actions itself). The daily workflow uses it to rewrite
     `GARMIN_TOKENS` whenever Garmin rotates the refresh token — without
     this, the cached session eventually goes stale and the workflow starts
     failing (see `garmin_sync/auth.py`).
   - `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` — optional, for a Telegram
     ping whenever a sync finds a new signal (missed workout, low sleep,
     RHR spike, injury flag). Create a bot via [@BotFather](https://t.me/BotFather)
     for the token; DM the bot once, then `GET
     api.telegram.org/bot<token>/getUpdates` to read back your chat id. If
     unset, the sync just skips notifying (see `garmin_sync/notify.py`).

   Expect to redo step 3 roughly once a year, or whenever Garmin revokes
   the token — treat it as scheduled manual maintenance, not something CI
   auto-recovers from (see [docs/PLAN.md](docs/PLAN.md)).

## Phase 1 — daily sync (manual for now)

`.github/workflows/daily-sync.yml` runs `scripts/daily_sync.py` on manual
`workflow_dispatch` only — there is no scheduled run. The database lives
on the Mac mini ([ADR 0009](docs/adr/0009-local-postgres-on-mac-mini.md)),
which GitHub-hosted runners can't reach, so the schedule stays off until
the sync moves to the mini
([docs/AUTOMATION_PLAN.md](docs/AUTOMATION_PLAN.md), step 4). Each run fetches the
previous day's activities and wellness (sleep, HRV, resting HR, Body
Battery, training readiness/status), stores it, and runs the anomaly
checks in `garmin_sync/signals.py` (missed workout, low sleep, resting-HR
spike, active injury flag) into the `signals` table.

Run it locally the same way:

```bash
python scripts/daily_sync.py --date 2026-08-20
```

(needs `GARMIN_TOKENS` and `DATABASE_URL` in your `.env`.)

### Planned workouts & injury log

Managed via `scripts/plan_cli.py` (writes to Postgres, not files). A
workout with a JSON spec ([schemas/workout.schema.json](schemas/workout.schema.json))
goes to the Garmin calendar within ~5 minutes via the sync service
([ADR 0011](docs/adr/0011-workout-adjustments-as-data-code-as-prs.md),
[MAC_MINI_SETUP §13.9](docs/MAC_MINI_SETUP.md)); `add-workout` is a plain
note:

```bash
python scripts/plan_cli.py set-workout 2026-12-05 easy.json   # → Garmin calendar
python scripts/plan_cli.py cancel-workout 12
python scripts/plan_cli.py request-fetch                       # today's activities within ~5 min
python scripts/plan_cli.py add-workout 2026-09-01 running "Easy 8km"
python scripts/plan_cli.py add-injury 2026-08-20 "Left knee soreness" --severity warning
python scripts/plan_cli.py resolve-injury 3
python scripts/plan_cli.py list-workouts
python scripts/plan_cli.py list-injuries --active-only
```

Plan versus execution: the `plan_vs_actual` view, after the one-off
history import (`scripts/backfill.py`, [MAC_MINI_SETUP §13.10](docs/MAC_MINI_SETUP.md)).

## What's not built yet

- **Plan-adjuster**: `signals` rows are structured anomaly *detections*
  only (docs/PLAN.md deliberately keeps "detect" separate from "decide"). Acting
  on them — actually adjusting the training plan — is a separate module.
- **Field-mapping verification**: `garmin_sync/wellness.py`'s typed columns
  (sleep score, HRV, training status, Body Battery high/low, ...) are
  best-effort against Garmin's undocumented API, not verified against a
  real account in this environment. Every row also keeps the untouched API
  response in a `raw` JSONB column — check a real day's `raw` against the
  typed columns after your first sync and adjust `wellness.py` if anything
  looks off.
- **Workout-structure analysis itself** — out of scope here per docs/PLAN.md;
  this repo only gets the data into Postgres.
