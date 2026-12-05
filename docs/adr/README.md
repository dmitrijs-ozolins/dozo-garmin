# Architecture Decision Records

One file per decision: `NNNN-short-title.md`, numbered in order and never
renumbered. Each record has Status, Date, Context, Options considered,
Decision, and Consequences. A decision that's later replaced stays in
place with status `Superseded by ADR NNNN`.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-remote-task-execution-via-github-issues.md) | Remote task execution via GitHub issues and local Claude Code on a self-hosted Mac mini runner | Accepted |
| [0002](0002-python-garminconnect-as-single-data-source.md) | python-garminconnect as the single Garmin data source | Accepted |
| [0003](0003-health-data-in-external-postgres.md) | Health data in external Postgres, not in the public repo | Accepted; hosting superseded by ADR 0009 |
| [0004](0004-token-only-garmin-session-in-automation.md) | Token-only Garmin session in automation | Accepted; token storage superseded by ADR 0013 |
| [0005](0005-separate-detection-from-plan-adjustment.md) | Separate anomaly detection from plan adjustment | Accepted |
| [0006](0006-telegram-notifications.md) | Telegram for notifications | Accepted |
| [0007](0007-github-issues-as-task-tracker.md) | GitHub Issues + Projects as the task tracker | Accepted |
| [0008](0008-dependabot-version-updates.md) | Dependabot version updates | Accepted |
| [0009](0009-local-postgres-on-mac-mini.md) | Local Postgres on the Mac mini under a dedicated service user | Accepted |
| [0010](0010-sync-service-user-holds-garmin-credentials.md) | A service user, not the agent, holds the Garmin and Telegram credentials | Accepted |
| [0011](0011-workout-adjustments-as-data-code-as-prs.md) | Workout adjustments are data, applied directly; code changes go through PRs | Accepted |
| [0012](0012-dotnet-api-for-agent-data-access.md) | A .NET API, in a local cluster, is the agent's only way to the data | Accepted |
| [0013](0013-mac-mini-owns-the-garmin-session.md) | The Mac mini sync service owns the only Garmin session; the Actions sync is retired | Accepted |
| [0014](0014-check-for-todays-activities-every-15-minutes.md) | Check for today's activities every 15 minutes | Accepted |

0002–0006 were recorded retroactively from [PLAN.md](../PLAN.md) and the
module docstrings; their dates are when the decision was made.
