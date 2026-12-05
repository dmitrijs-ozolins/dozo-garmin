# Architecture overview

High-level components and data flow. The diagrams show the layout from
[ADR 0010](adr/0010-sync-service-user-holds-garmin-credentials.md),
[ADR 0011](adr/0011-workout-adjustments-as-data-code-as-prs.md) and
[ADR 0014](adr/0014-check-for-todays-activities-every-15-minutes.md).
See [What exists today](#what-exists-today) for the current state.

The diagrams are Mermaid, which GitHub renders inline.

## Components

```mermaid
flowchart LR
  admin(["Admin (dozo)"])
  phone(["Phone"])
  garmin[("Garmin Connect")]
  tg[("Telegram")]
  gh[("GitHub<br/>public repo, protected master")]

  subgraph mini["Mac mini"]
    subgraph agent["dozo.agent01 (untrusted)"]
      claude["Claude Code<br/>Remote Control, claude -p"]
      runner["Actions runner<br/>agent.yml, pr-issue-link.yml"]
      plancli["plan_cli.py<br/>set-workout, request-fetch, status"]
    end
    subgraph sync["_garminsync"]
      syncd["LaunchDaemons<br/>dozo-garmin.sync (daily),<br/>dozo-garmin.calendar (5 min)"]
      daily["daily_sync.py<br/>activities, wellness, signals"]
      cal["sync_calendar.py<br/>pending planned_workouts → calendar,<br/>today's activities every 15 min,<br/>fetch requests → activities"]
      backfill["backfill.py<br/>once, by the admin:<br/>history since 2026-09-01"]
      notify["notify.py"]
      secrets[/"garmin_tokens.json<br/>.env: garmin_sync, TELEGRAM_*"/]
    end
    subgraph pgu["_garminpg"]
      pg[("Postgres 19<br/>db_owner, garmin_sync,<br/>dozo_agent")]
    end
    share[/"/opt/dozo-agent-share<br/>read-only for agent"/]
  end

  phone -->|prompts| claude
  gh -->|labelled issues| runner
  claude -->|branch + PR| gh
  admin -->|review + merge| gh
  gh -->|"reset to origin/master<br/>(code only via merged PR)"| syncd

  syncd --> daily
  syncd --> cal
  daily -->|"token resume (ADR 0004)"| garmin
  cal -->|"validated workouts only<br/>(its own, marked),<br/>reads today's activities"| garmin
  backfill -->|read only| garmin
  daily -->|write as garmin_sync| pg
  cal -->|"status, Garmin IDs,<br/>activities + laps"| pg
  backfill -->|"activities, wellness,<br/>imported plan"| pg
  daily --> notify
  cal --> notify
  notify -->|alerts, failures, calendar changes| tg

  claude -->|"dozo_agent: SELECT all (plan_vs_actual),<br/>day's workout spec, injury_log,<br/>fetch requests"| pg
  plancli --> pg
  claude -.->|read| share
  admin -->|"sudo -u _garminsync<br/>bootstrap_auth.py"| secrets
  admin -->|"applies schema.sql,<br/>agent_role.sql"| pg
```

- **Trust boundary.** `dozo.agent01` runs Claude and the Actions runner
  and is treated as untrusted ([MAC_MINI_SETUP §11](MAC_MINI_SETUP.md)).
  It holds no Garmin or Telegram credentials; its code reaches the sync
  service only through a PR that a human merges.
- **Service users.** `_garminpg` runs Postgres
  ([ADR 0009](adr/0009-local-postgres-on-mac-mini.md)); `_garminsync`
  holds the only Garmin session and is the only thing that talks to
  Garmin or Telegram (ADR 0010,
  [ADR 0013](adr/0013-mac-mini-owns-the-garmin-session.md)). No Garmin
  sync or credential is on GitHub.
- **Who changes what.** Code reaches the service only as merged PRs (it
  resets to `origin/master` every run). The schema needs the admin: the
  service checks `schema_version` first and stops, with one alert, while
  the database is older than its code. The agent's clone pulls at the
  start of each conversation.
- **Detect vs decide.** `signals.py` only detects; plan changes are
  decided by a human or the agent
  ([ADR 0005](adr/0005-separate-detection-from-plan-adjustment.md)).
- **Code vs data** (ADR 0011). Code and the phase plan change through
  PRs. A day's workout is data: the agent writes it, the service
  validates and pushes it, Telegram announces it.

## Daily data flow

```mermaid
sequenceDiagram
  participant L as launchd
  participant S as _garminsync repo/
  participant GH as GitHub
  participant G as Garmin Connect
  participant P as Postgres
  participant T as Telegram
  participant C as Claude (agent)
  actor A as Admin

  L->>S: StartCalendarInterval (06:30)
  S->>GH: fetch, reset --hard origin/master
  S->>P: schema_version as new as the code? (else alert, stop)
  S->>G: resume token, fetch yesterday's activities + wellness
  G-->>S: data (+ rotated token, saved locally)
  S->>P: upsert activities, laps, wellness_daily
  S->>P: detect → signals, sync_log
  S->>T: anomaly / failure alerts
```

## Same-day activity flow

ADR 0014: a finished workout is in the database within ~15 minutes
(06:00–23:00), without anyone asking; `request-fetch` makes it sooner.

```mermaid
sequenceDiagram
  actor A as Admin (phone)
  participant W as Watch → Garmin Connect
  participant L as launchd (5 min)
  participant S as sync_calendar.py
  participant P as Postgres
  participant T as Telegram
  participant C as Claude (agent)

  A->>W: workout, synced from the watch
  L->>S: StartInterval
  S->>P: fetch request pending, or last check ≥ 15 min ago?
  S->>W: list today's activities (laps for new ones)
  S->>P: upsert activities and laps, sync_log 'poll'
  S->>T: 🏃 New activity: …
  A->>C: "analyse today's workout"
  C->>C: git pull (clean master), plan_cli.py status
  C->>P: plan_vs_actual, activities, laps
  C-->>A: analysis against the plan
```

## Workout adjustment flow

ADR 0011: a day's change agreed in a session reaches the watch within
about 5 minutes, without a PR.

```mermaid
sequenceDiagram
  actor A as Admin (phone)
  participant C as Claude (agent)
  participant P as Postgres
  participant L as launchd (5 min)
  participant S as sync_calendar.py
  participant G as Garmin Connect
  participant T as Telegram

  A->>C: "today: 40 min easy instead of intervals"
  C->>P: set-workout: spec for the day (trigger → pending)
  L->>S: StartInterval
  S->>P: pending rows?
  S->>S: validate (date window, schema, limits)
  S->>G: upload / update / delete (own workouts only)
  S->>P: status synced / rejected / error, Garmin IDs
  S->>T: announce the change
  C->>P: list-workouts → report status
```

## What exists today

- Daily sync on the mini: `_garminsync` and `dozo-garmin.sync`, as
  drawn ([MAC_MINI_SETUP §13](MAC_MINI_SETUP.md)). The GitHub Actions
  copy is retired ([ADR 0013](adr/0013-mac-mini-owns-the-garmin-session.md)).
- Calendar sync and same-day activities: `dozo-garmin.calendar`, as
  drawn (§13.9). Whole phase weeks still go by hand with
  `scripts/push_week_runs.py` (§13.6).
- Health: `plan_cli.py status` reports the schema, grants, last daily
  sync, last activity check, latest activity, and stuck fetches or
  pushes; the service's schema guard alerts on an unapplied schema.
- History from 2026-09-01 (activities, wellness, past calendar
  workouts) is loaded once with `scripts/backfill.py` (§13.10);
  `plan_vs_actual` compares plan and execution.
- Postgres runs as `_garminpg` on the mini, as drawn.
- Not built yet: the .NET API that replaces the agent's direct database
  writes ([ADR 0012](adr/0012-dotnet-api-for-agent-data-access.md)).
