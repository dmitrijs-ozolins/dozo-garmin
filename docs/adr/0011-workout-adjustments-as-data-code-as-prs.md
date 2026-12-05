# ADR 0011: Workout adjustments are data, applied directly; code changes go through PRs

- **Status:** Accepted (2026-12-04)
- **Date:** 2026-12-04
- **Deciders:** Dmitrijs Ozolins
- **Amends:** [ADR 0010](0010-sync-service-user-holds-garmin-credentials.md),
  "How workouts reach Garmin" (calendar changes only via a merged PR).
  Everything else in 0010 stands.

## Context

Since ADR 0010 the agent (`dozo.agent01`) holds no Garmin token. Its only
way to change the Garmin calendar is a PR to `push_week_runs.py`, which
the admin merges and then pushes by hand as `_garminsync`.

That is right for code, and wrong for day-to-day coaching. "Today's
intervals → 40 min easy" is agreed in a remote session from the phone and
should be on the watch minutes later, without a PR review and without an
admin shell on the mini.

[AUTOMATION_PLAN](../AUTOMATION_PLAN.md) step 1 planned the weekly
workouts as YAML in the repo. That makes every adjustment a PR, and puts
day-by-day workouts (personal data) into the public repo.

## Options considered

1. **Everything through PRs** (ADR 0010 as written). Safe, but every small
   correction needs a review and an admin step.
2. **Give the agent the Garmin token back.** Fast, but undoes ADR 0010:
   anything the agent runs could reach the whole Garmin account.
3. **Split code from data.** The agent changes *data* (which workout, which
   day) directly. Only reviewed code, run by the sync service, turns that
   data into Garmin calls, and it validates every item first.

## Decision

**Option 3.**

- **Code — PR, human review.** The workout builder, the calendar sync,
  their validation rules, dependencies, and the phase plan and
  [COACHING_RULES](../../training_plan/COACHING_RULES.md) in
  `training_plan/` (summary level, as now).
- **Data — direct, no PR.** Planned workouts for specific days: create,
  change, cancel. They live in Postgres (`planned_workouts`), not in git,
  in line with [ADR 0003](0003-health-data-in-external-postgres.md).
- **The flow:**
  1. In a session, the agent submits a workout for a day. It is stored
     with status `pending`. How the agent submits it is
     [ADR 0012](0012-dotnet-api-for-agent-data-access.md).
  2. The sync service (`_garminsync`, code from `master`) checks for
     changes every 5 minutes and calls Garmin only when something changed.
  3. It validates each pending item (below), then creates or updates the
     Garmin workout and its schedule, and records `synced` with the Garmin
     IDs, or `rejected`/`error` with a reason.
  4. Each change is announced on Telegram, so nothing reaches the watch
     unseen.
  5. The agent reads the status back and reports it in the session.
- **Later: check now.** An API method (ADR 0012) to ask for an
  immediate check instead of waiting up to 5 minutes. It only *requests*
  a run (rate-limited); the service still decides and validates. How the
  service hears it — a long-running service with Postgres
  `LISTEN/NOTIFY`, or a cheap one-minute poll of a request flag — is
  decided when it's built.
  *Implemented for activity fetches (issue #53):* the agent inserts a
  row into `sync_requests`; the 5-minute job serves it, at most once per
  10 minutes. A check-now for the calendar itself is still open.
  Today's activities are also checked every 15 minutes, without a
  request: [ADR 0014](0014-check-for-todays-activities-every-15-minutes.md).
- **Validation, in the service's reviewed code:**
  - date between yesterday and 7 days ahead: adjustments are short-term;
    anything further out belongs to the phase plan (PR);
  - workout steps match a schema, with limits per sport (total
    duration, step count, HR and speed ranges, incline);
  - the service changes and deletes only workouts it created itself
    (marked, and recorded with their Garmin IDs). It never touches
    activities, health data, or workouts made elsewhere.
- **Who may write what:** the agent may set a day's workout content and
  cancel it. Only the service writes `synced`, `error` and Garmin IDs, so
  the agent can't fake a sync.
- **AUTOMATION_PLAN step 1 changes:** day-by-day workouts go to the
  database, not to YAML in the repo.

## Consequences

- Adjustments reach the watch within ~5 minutes of the session (sooner
  once "check now" exists), with no
  PR and no admin step. Plan and code changes stay reviewed.
- **What a confused or compromised agent can do:** put wrong workouts on
  the calendar for the coming week, within the validation limits; every
  change is announced on Telegram. It still can't reach the Garmin
  account, health data or activities.
- The validation rules become security-relevant code: PRs touching them
  need care, as 0010 already says for the sync.
- Polling every 5 minutes costs one cheap database query per run; Garmin
  is called only when something changed.
- The `planned_workouts` table gets new columns (steps as JSON, status,
  Garmin IDs, timestamps); `push_week_runs.py`'s builder is rewritten to
  build from that JSON.
