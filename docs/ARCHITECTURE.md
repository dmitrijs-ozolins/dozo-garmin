# Architecture overview

High-level components and data flow. The diagrams show the **target**
layout from [ADR 0010](adr/0010-sync-service-user-holds-garmin-credentials.md)
(status: Accepted); parts that don't exist yet are marked «planned».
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
      plancli["plan_cli.py"]
    end
    subgraph sync["_garminsync «planned»"]
      syncd["LaunchDaemon<br/>dozo-garmin.sync «planned»"]
      daily["daily_sync.py<br/>activities, wellness, signals"]
      cal["sync_calendar.py «planned»<br/>weeks/*.yaml → calendar"]
      notify["notify.py"]
      secrets[/"garmin_tokens.json<br/>.env: garmin_app, TELEGRAM_*"/]
    end
    subgraph pgu["_garminpg"]
      pg[("Postgres 19<br/>garmin_owner, garmin_app,<br/>garmin_agent «planned»")]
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
  cal -->|schedule / update workouts| garmin
  daily -->|write as garmin_app| pg
  cal -->|workout ID mapping| pg
  daily --> notify
  notify -->|alerts, failures| tg

  claude -->|"garmin_agent: SELECT all,<br/>write planned_workouts, injury_log"| pg
  plancli --> pg
  claude -.->|read| share
  admin -->|"sudo -u _garminsync<br/>bootstrap_auth.py"| secrets
```

- **Trust boundary.** `dozo.agent01` runs Claude and the Actions runner
  and is treated as untrusted ([MAC_MINI_SETUP §11](MAC_MINI_SETUP.md)).
  It holds no Garmin or Telegram credentials; its code reaches the sync
  service only through a PR that a human merges.
- **Service users.** `_garminpg` runs Postgres
  ([ADR 0009](adr/0009-local-postgres-on-mac-mini.md)); `_garminsync`
  is the only thing that talks to Garmin or Telegram (ADR 0010).
- **Detect vs decide.** `signals.py` only detects; plan changes are
  decided by a human or the agent and land as PRs
  ([ADR 0005](adr/0005-separate-detection-from-plan-adjustment.md)).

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

  L->>S: StartCalendarInterval (e.g. 07:00)
  S->>GH: fetch, reset --hard origin/master
  S->>G: resume token, fetch activities + wellness
  G-->>S: data (+ rotated token, saved locally)
  S->>P: upsert activities, laps, wellness_daily
  S->>P: detect → signals, sync_log
  S->>T: anomaly / failure alerts
  S->>P: read planned_workouts
  S->>G: sync_calendar: diff weeks/*.yaml vs calendar (upload / update / unschedule)
  Note over C,A: Planning loop
  C->>P: SELECT (analysis)
  C->>GH: PR editing training_plan/weeks/*.yaml
  A->>GH: review + merge
  Note right of GH: next run picks it up
```

## What exists today

- Daily sync: `.github/workflows/daily-sync.yml` on GitHub Actions,
  manual-only; moving to the mini is
  [AUTOMATION_PLAN](AUTOMATION_PLAN.md) step 4.
- Calendar push: `scripts/push_week_runs.py`, run by hand
  (`--dry-run` first).
- Postgres runs as `_garminpg` on the mini, as drawn.
- Not built yet: the `_garminsync` user and LaunchDaemon,
  `sync_calendar.py`, `training_plan/weeks/*.yaml` and the
  `garmin_agent` role.
