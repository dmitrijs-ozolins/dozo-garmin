# ADR 0009: Local Postgres on the Mac mini under a dedicated service user

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Dmitrijs Ozolins
- **Supersedes:** where Postgres runs in [ADR 0003](0003-health-data-in-external-postgres.md)
  (option 3, "Supabase free tier or similar"). 0003's split of what goes
  where — health data in Postgres, never in the repo — is unchanged.

## Context

ADR 0003 put all health data in an external Postgres reached via
`DATABASE_URL`, but no database was ever provisioned, so the daily sync
never succeeded (#9). Paid cloud services are out. The Mac mini is
becoming the runtime for the sync anyway
([AUTOMATION_PLAN.md](../AUTOMATION_PLAN.md) step 4).

The mini has two macOS accounts:

- the admin (`dozo`), normally not logged in;
- `dozo.agent01`, auto-logged-in. It runs Claude Code unattended and the
  GitHub Actions runner, and is treated as untrusted
  ([MAC_MINI_SETUP.md §11](../MAC_MINI_SETUP.md)).

The sync runs as `dozo.agent01`, so that account needs *some* way to write
to the database. The question is what kind of access it gets. It must not
open a path from the agent to the admin account.

## Options considered

1. **Docker (Docker Desktop) under the admin.** Data out of the agent's
   reach, but Docker Desktop starts only when the admin logs in — after a
   reboot there is no database. A permanent Linux VM for a few MB of data.
2. **docker-compose under `dozo.agent01`.** Simplest to operate, but the
   agent can't install Docker (no admin), and whoever controls Docker owns
   the data volume and its backups: one confused agent or runner job can
   delete both.
3. **Native Postgres (Homebrew) as a LaunchDaemon running as the admin.**
   Starts at boot, no VM. But a compromised server (a Postgres privilege
   escalation bug, then `COPY … TO PROGRAM`) runs code as the admin: home
   folder, keys, and the admin-owned `/opt/homebrew` that later runs under
   `sudo`.
4. **Native Postgres as a LaunchDaemon running as a dedicated service
   user.** As 3, but the server's OS identity is a hidden, non-admin user
   with no shell and nothing else on it.
5. **Postgres.app.** Per-user GUI app: same login problem as 1, or same
   ownership problem as 2.
6. **SQLite in the agent's home.** No server, but a rewrite of
   `garmin_sync/db.py` (JSONB, psycopg), and the agent owns the file as in 2.

## Decision

**Option 4.** Homebrew `postgresql@19`, started by the LaunchDaemon
[`launchd/dozo-garmin.postgres.plist`](../../launchd/dozo-garmin.postgres.plist)
as the service user `_garminpg`. Set-up steps:
[MAC_MINI_SETUP.md §12](../MAC_MINI_SETUP.md).

- **Files.** Data, socket and logs in `/opt/garmin-pg/{data,run,log}`,
  owned by `_garminpg`, mode `700`. Binaries stay admin-owned in
  `/opt/homebrew`: the server can run them but not change them.
- **Network.** `listen_addresses = 'localhost'`; no laptop or LAN access.
  The Unix socket sits in the `700` directory, so only `_garminpg` reaches
  it.
- **Authentication** ([`postgres/pg_hba.conf`](../../postgres/pg_hba.conf)).
  The superuser logs in only by `peer` over that socket, i.e. via
  `sudo -u _garminpg psql`, and has no password. Everything else is
  `scram-sha-256` over loopback. No `trust`.
- **Roles** ([`postgres/roles.sql`](../../postgres/roles.sql)):
  - Role names as renamed in #36 (originally `garmin_owner` and
    `garmin_app`). ADR 0010 moves `garmin_sync` to the sync service user
    and gives the agent its own role, `dozo_agent`.
  - `db_owner` (NOLOGIN) owns the tables. Schema changes run as the
    superuser with `SET ROLE db_owner`, from
    [`garmin_sync/schema.sql`](../../garmin_sync/schema.sql).
  - `garmin_sync` — the sync and `plan_cli.py`, in the agent's `.env`.
    SELECT, INSERT, UPDATE only, via default privileges.
- **Code.** The sync no longer runs `CREATE TABLE IF NOT EXISTS` on every
  connect; `garmin_sync` couldn't, and shouldn't.
- **Backups.** None yet. When added, they should run as the admin, so
  neither the agent nor `_garminpg` can delete them.

## Consequences

- No external dependency or cost; FileVault covers the data at rest.
- **What each compromise reaches:**
  - *Agent user* (`dozo.agent01`): rows via `garmin_sync` — it can read and
    overwrite data, not delete tables or rows, and not touch the files.
  - *Postgres server* (`_garminpg`): its own data directory and
    world-readable files. Not the admin, not Homebrew.
    Going further needs a separate macOS privilege escalation.
- GitHub-hosted runners can't reach the database, so
  `.github/workflows/daily-sync.yml` stays manual-only until the sync
  moves to launchd on the mini (AUTOMATION_PLAN step 4).
- One-off admin set-up with `sudo`, and the admin applies schema changes.
  `scripts/audit_mac_mini.sh` checks the service user, directory modes,
  `pg_hba.conf` and the listen address.
- **Upgrades.** `brew upgrade` keeps 19.x and needs a daemon restart. A new
  major version needs `pg_upgrade` or dump/restore, plus a path change in
  the plist.
- **No backups yet.** Losing the mini's disk loses the data. Garmin
  remains the source for activities and wellness, so most of it can be
  re-synced; planned workouts and the injury log can't.
