# ADR 0010: A service user, not the agent, holds the Garmin and Telegram credentials

- **Status:** Accepted (2026-12-03). Implemented in code and docs
  ([MAC_MINI_SETUP §13](../MAC_MINI_SETUP.md)); the admin runs the
  migration on the mini.
- **Date:** 2026-12-02
- **Deciders:** Dmitrijs Ozolins

## Context

`dozo.agent01` runs Claude Code unattended: Remote Control from the phone,
and `claude -p` in the GitHub Actions runner on labelled issues. It is
treated as untrusted ([MAC_MINI_SETUP.md §11](../MAC_MINI_SETUP.md)):
anything it can read, a confused or prompt-injected agent can read too and
commit to this public repo.

The same user also holds, or is about to hold
([AUTOMATION_PLAN.md](../AUTOMATION_PLAN.md) steps 3–4):

- the **Garmin session token** (`~/.dozo-garmin/garmin_tokens.json`).
  It is the whole Garmin account: all health history, and changes to
  workouts, the calendar and activities.
  ([ADR 0004](0004-token-only-garmin-session-in-automation.md));
- the **`garmin_sync` password**, with SELECT, INSERT and UPDATE on every
  table ([ADR 0009](0009-local-postgres-on-mac-mini.md));
- the **Telegram bot token** ([ADR 0006](0006-telegram-notifications.md)).

The sync, alerts and calendar push have to run *somewhere* with these
secrets. The question is which macOS user, and what the agent keeps.

## Options considered

1. **Status quo.** Everything in `dozo.agent01`. Simplest, but one bad
   prompt away from the token sitting in a public commit.
2. **Keep the secrets in the agent user, but hide them from Claude** —
   Claude's `deny` rules for those paths, `/sandbox`, or the login
   Keychain. Not an OS boundary: the runner, `.venv` scripts and any
   process that Claude starts run as the same user and can read the
   files or Keychain anyway. Worth keeping as an *extra* layer only.
3. **A new login user for Claude** (e.g. `dozo.claude`); `dozo.agent01`
   keeps the secrets and runs the sync. Separates the same things as
   option 4, but:
   - Claude needs a real login session (its OAuth login is in the login
     Keychain; Remote Control runs from a login item), so auto-login
     moves to the new user and MAC_MINI_SETUP steps 2–10 are redone:
     Claude login, `gh`, SSH key, runner registration, trust.
   - The user left holding the secrets is still a full login account with
     a password, a shell and a GUI history — more to attack than a hidden
     service user, for a job that never needs a login.
   - The `dozo-agent01` GitHub identity ends up on a user with another
     name.
4. **A hidden service user for the sync** (`_garminsync`), started by a
   LaunchDaemon, like `_garminpg`. Claude stays where it is.
5. **The sync runs as the admin.** As ADR 0009 option 3: a bug in the
   sync or a dependency then runs as the admin.

## Decision

**Option 4.**

- **User.** `_garminsync`: hidden, non-admin, shell `/usr/bin/false`,
  home `/opt/garmin-sync` (mode `700`). The agent can't enter it.
- **What lives there**, all owned by `_garminsync`:
  - `repo/`: its own clone of this public repo over HTTPS (no
    credentials), and its own `.venv`;
  - `.env` (`600`): `DATABASE_URL` as `garmin_sync`, `TELEGRAM_*`;
  - `.dozo-garmin/garmin_tokens.json` (`600`), written by
    `scripts/bootstrap_auth.py` that the admin runs as
    `sudo -u _garminsync -H …`. The Garmin password and MFA are typed
    only in the admin's terminal (ADR 0004 still holds).
- **What it runs.** A LaunchDaemon (`launchd/dozo-garmin.sync.plist`,
  `StartCalendarInterval`) runs `scripts/daily_sync.py` and, once it
  exists, the calendar sync from AUTOMATION_PLAN step 2. It is the only
  thing that talks to Garmin or Telegram.
- **What code it runs.** Each run first resets `repo/` to `origin/master`
  (and reinstalls `requirements.txt` when it changed). So code reaches
  the service only through a merged PR, which a human approves.
  - **Prerequisite:** `master` must actually be protected, or
    `dozo-agent01` (Write) could push to it directly and have its code
    run with the token. Done on 2026-12-02: the ruleset targets the
    default branch, requires a PR with an approval after the last push,
    and only the admin role may bypass it, and only through a PR.
- **Role names.** Each Postgres login role is named after the macOS user
  that uses it: `garmin_sync` for `_garminsync`, `dozo_agent` for
  `dozo.agent01`; the NOLOGIN owner is `db_owner` (renamed from
  `garmin_app` and `garmin_owner`).
- **The agent's database access.** A new role `dozo_agent` in the
  agent's `.env`, replacing `garmin_sync`:
  - SELECT on all tables, for analysis;
  - INSERT and UPDATE only on `planned_workouts` and `injury_log`
    (`scripts/plan_cli.py`);
  - no writes to synced data (`activities`, `laps`, `wellness_daily`,
    `signals`, `sync_log`).
- **How workouts reach Garmin.** The agent no longer calls Garmin. It
  proposes changes as a PR (the week YAML in AUTOMATION_PLAN step 1); after
  merge, the service's calendar sync pushes them. Until that exists,
  the admin runs `push_week_runs.py` as `_garminsync`, `--dry-run` first.
- **Clean-up.** The Garmin token, `garmin_sync` password and Telegram token
  are removed from `dozo.agent01` (and the `GARMIN_TOKENS` /
  `GH_SECRETS_PAT` GitHub secrets once the Actions sync is retired, step
  4). `scripts/audit_mac_mini.sh` checks that they stay gone.

## Consequences

- **What each compromise reaches:**
  - *Agent user:* reads health data (unchanged — it needs it for
    analysis); edits planned workouts and injury notes; can't reach
    Garmin, Telegram or synced rows. To get code run with the token, it
    has to get a PR merged.
  - *Sync service (`_garminsync`):* Garmin, Telegram, `garmin_sync`. Not
    the admin, not the agent's GitHub identity.
- The review gate is only as good as the review: a PR merged from the
  phone without reading it still ships the agent's code to the service.
  Dependabot PRs pass through the same gate.
- The agent loses "push this to Garmin now" in a session; a calendar
  change waits for a merge. That is the point, but it is slower.
- Garmin re-bootstraps (roughly yearly, or after a revoke) need the admin:
  `sudo -u _garminsync -H …/bootstrap_auth.py`.
- Two Python environments (agent and service) to keep in step;
  the service's follows `master` automatically.
- Supersedes nothing; extends ADR 0004 (where the token lives) and
  ADR 0009 (a third role). Option 2's Claude `deny` rules for the old
  paths can still be added as defence in depth.
