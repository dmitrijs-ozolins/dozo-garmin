# Architecture overview

High-level components and data flow. The diagrams show the **target**
layout from [ADR 0010](adr/0010-sync-service-user-holds-garmin-credentials.md)
(status: Proposed); parts that don't exist yet are marked «planned».
See [What exists today](#what-exists-today) for the current state.

The diagrams are PlantUML: GitHub shows them as source; render them with
a PlantUML editor plugin or plantuml.com.

## Components

```plantuml
@startuml
title dozo-garmin — components (target per ADR 0010)

actor "Admin (dozo)" as admin
actor "Phone" as phone

cloud "Garmin Connect" as garmin
cloud "Telegram" as tg
cloud "GitHub\n(public repo, protected master)" as gh

node "Mac mini" {
  package "dozo.agent01 (untrusted)" {
    component "Claude Code\n(Remote Control, claude -p)" as claude
    component "Actions runner\n(agent.yml, pr-issue-link.yml)" as runner
    component "plan_cli.py" as plancli
  }

  package "_garminsync «planned»" {
    component "LaunchDaemon\ndozo-garmin.sync «planned»" as syncd
    component "daily_sync.py\n(activities, wellness, signals)" as daily
    component "sync_calendar.py «planned»\n(weeks/*.yaml → calendar)" as cal
    component "notify.py" as notify
    file "garmin_tokens.json\n.env (garmin_app, TELEGRAM_*)" as secrets
  }

  package "_garminpg" {
    database "Postgres 19\nroles: garmin_owner,\ngarmin_app, garmin_agent «planned»" as pg
  }

  folder "/opt/dozo-agent-share\n(read-only for agent)" as share
}

phone --> claude : prompts
gh --> runner : labelled issues
claude --> gh : branch + PR
admin --> gh : review + merge
gh --> syncd : git reset to origin/master\n(code only via merged PR)

syncd --> daily
syncd --> cal
daily --> garmin : token resume (ADR 0004)
cal --> garmin : schedule / update workouts
daily --> pg : write as garmin_app
cal --> pg : workout ID mapping
daily --> notify
notify --> tg : alerts, failures

claude --> pg : garmin_agent:\nSELECT all; write planned_workouts, injury_log
plancli --> pg
claude ..> share : read
admin --> secrets : sudo -u _garminsync\nbootstrap_auth.py
@enduml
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

```plantuml
@startuml
title Daily data flow (target)

participant "launchd" as L
participant "_garminsync\nrepo/" as S
participant "GitHub" as GH
participant "Garmin Connect" as G
database "Postgres" as P
participant "Telegram" as T
participant "Claude (agent)" as C
actor "Admin" as A

L -> S : StartCalendarInterval (e.g. 07:00)
S -> GH : fetch, reset --hard origin/master
S -> G : resume token, fetch activities + wellness
G --> S : data (+ rotated token, saved locally)
S -> P : upsert activities, laps, wellness_daily
S -> P : detect → signals, sync_log
S -> T : anomaly / failure alerts
S -> P : read planned_workouts
S -> G : sync_calendar: diff weeks/*.yaml vs calendar\nupload / update / unschedule
note over C,A : Planning loop
C -> P : SELECT (analysis)
C -> GH : PR editing training_plan/weeks/*.yaml
A -> GH : review + merge
note right of GH : next run picks it up
@enduml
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
