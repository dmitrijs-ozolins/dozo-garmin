# ADR 0014: Check for today's activities every 15 minutes

- **Status:** Accepted
- **Date:** 2026-12-05
- **Deciders:** Dmitrijs Ozolins
- **Amends:** the on-request-only fetch of issue #53
  ([ADR 0011](0011-workout-adjustments-as-data-code-as-prs.md), "check now")

## Context

The point of the project is a conversation with the agent: adjust the
coming workouts, and analyse a workout once it's done. Since
[ADR 0010](0010-sync-service-user-holds-garmin-credentials.md) the agent
has no Garmin session; only the sync service (`_garminsync`) calls Garmin.

#53 brought a same-day workout into the database only on request
(`plan_cli.py request-fetch`); otherwise it arrived with the 06:30 run
the next morning. On 2026-12-04 a workout went unseen: the agent didn't
know to ask, its clone was behind, and nothing showed that. A fetch that
depends on the agent remembering to ask is not reliable enough.

## Options considered

1. **On request only** (#53). The fewest Garmin calls, but the data is
   only fresh when the agent asks.
2. **Check on a schedule in the existing 5-minute job.** One Garmin call
   lists today's activities; laps only for new ones. No new process and
   no new credentials.
3. **Garmin push notifications / webhooks.** Garmin's push API is for
   approved business developers, not a personal account through
   `python-garminconnect` ([ADR 0002](0002-python-garminconnect-as-single-data-source.md)).

## Decision

**Option 2**, with the request kept for "right now".

- Every 15 minutes, 06:00–23:00 local time, the calendar job lists
  today's activities and stores them; laps are fetched only for
  activities the database hasn't seen. Later activities arrive with the
  06:30 run.
- Each new activity is announced on Telegram ("🏃 New activity: …"), so
  you know the agent can see it.
- Every check is recorded in `sync_log` (kind `poll`), errors included.
  That is the schedule's clock, and `plan_cli.py status` reads it as the
  job's heartbeat. A served fetch request counts as a check.
- A Garmin error is recorded, not announced, and retried at the next
  check. A login or authentication failure stops the run, and the wrapper
  alerts once, as for the calendar push.
- Split of duties unchanged: only the service calls Garmin; the agent
  reads the database and may request a fetch.

## Consequences

- A workout is in the database within ~15 minutes of reaching Garmin
  Connect, without anyone asking.
- About 70 extra Garmin list calls a day, plus one laps call per new
  activity, and a login (token resume) per check instead of only when
  there was work. Well under what the daily sync and backfill do; if
  Garmin starts rate-limiting, lengthen `POLL_INTERVAL`
  (`garmin_sync/activity_poll.py`).
- `sync_log` gets ~70 rows a day.
- Wellness for today and the anomaly checks still come from the 06:30
  run: today's wellness isn't final until the day ends.
