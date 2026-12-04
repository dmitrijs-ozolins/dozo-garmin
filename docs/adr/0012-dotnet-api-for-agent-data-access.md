# ADR 0012: A .NET API, in a local cluster, is the agent's only way to the data

- **Status:** Accepted (2026-12-04)
- **Date:** 2026-12-04
- **Deciders:** Dmitrijs Ozolins
- **Amends:** [ADR 0010](0010-sync-service-user-holds-garmin-credentials.md),
  "The agent's database access" (`dozo_agent` becomes read-only).

## Context

The agent (`dozo.agent01`) connects to Postgres as `dozo_agent`: SELECT on
every table, INSERT/UPDATE on `planned_workouts` and `injury_log`
([ADR 0010](0010-sync-service-user-holds-garmin-credentials.md)). With
[ADR 0011](0011-workout-adjustments-as-data-code-as-prs.md) it also
submits workouts that reach the Garmin calendar. Rules on *what* it may
write (date window, step limits, which columns) are hard to express as
table grants, and SQL gives it far more freedom than the use cases need.

A narrow API is the usual answer: the agent calls a handful of methods,
and the rules live in reviewed code.

There is a second goal. The owner is a .NET developer and wants this part
to show it: an ASP.NET Core service, containerised, on a local cluster,
deployed the way production services are.

## Options considered

1. **Keep direct database access**, tightened with column grants and
   check constraints. Least work; validation stays in the sync only, so a
   bad workout is rejected minutes later instead of in the session.
2. **API as a plain process**: ASP.NET Core under a LaunchDaemon, as a
   hidden service user, like `_garminpg`. Simple and secure, but none of
   the container/cluster practice.
3. **API in Docker Compose** on a Linux VM. Containers, but no
   orchestration story.
4. **API in a local Kubernetes cluster** (k3s), deployed by GitOps.
   Most to learn and show; most moving parts.

## Decision

**Option 4**, with option 2 as the fallback if the hosting spike (below)
fails. The API code is the same either way.

- **The API.** ASP.NET Core minimal API on .NET 10 (LTS), in `api/`,
  with tests. It talks to Postgres as a new role, `garmin_api`, and is
  the only writer of agent-side data. Initial methods:
  - workouts: `GET /workouts?from=&to=` (with sync status),
    `PUT /workouts/{date}` (set a day's workout, validated),
    `DELETE /workouts/{date}` (cancel; the row stays, status
    `cancelled`);
  - injuries: `GET /injuries`, `POST /injuries`,
    `POST /injuries/{id}/resolve`;
  - reads for analysis: activities, laps, wellness, signals and sync
    runs by date range;
  - later: `POST /sync` to ask the sync service for an immediate check
    (ADR 0011).
- **One schema, two checks.** The workout format is a JSON Schema in the
  repo. The API validates against it so the session gets an error at
  once; the sync service (Python) validates again before calling Garmin,
  and stays the last gate (ADR 0011). Python and Garmin stay as they are
  ([ADR 0002](0002-python-garminconnect-as-single-data-source.md)).
- **Access.** The API listens on the host's loopback only. Every call
  needs an API key; the agent's key is in its `.env`. Keys are stored
  hashed. Claude uses it through `scripts/plan_cli.py` (or a small MCP
  server later), not through SQL.
- **Hosting.**
  - **Cluster:** k3s in a Colima (Lima) VM on the mini.
  - **Runs as** its own hidden service user, `_garminapi`. The agent must
    never reach the VM, the Docker socket or a kubeconfig: any of those is
    full control of the cluster, including the API's database password.
  - **Database:** Postgres stays native ([ADR 0009](0009-local-postgres-on-mac-mini.md)).
    The VM reaches it through Lima's host address, which arrives on the
    host's loopback, so Postgres keeps listening on loopback only.
  - **Spike first** (before building the hosting, not before the API
    code): prove that Colima runs headless at boot as a non-login
    service user, and that the VM can reach the host's loopback. If
    either fails, use option 2.
- **Deployment (GitOps).** On a merge to `master`, a *GitHub-hosted*
  workflow builds the image and pushes it to GHCR (public image, no
  secrets in it). Flux in the cluster follows the manifests in `deploy/`
  on `master` and pins images by digest. The agent's self-hosted runner
  never builds or deploys. Secrets (database password, key hashes) are
  created by the admin as Kubernetes secrets, never committed.
- **Cut-over: writes only through the API.** `dozo_agent` loses INSERT
  and UPDATE and stays **read-only**, for ad-hoc analysis in SQL. Whether
  to drop it entirely is decided later, once the read endpoints cover the
  usual analysis.
- **Dependabot** gains the `nuget`, `docker` and `github-actions`
  ecosystems for the new parts ([ADR 0008](0008-dependabot-version-updates.md)).

## Consequences

- The agent can do only what an endpoint allows, and gets validation
  errors in the session instead of a rejected sync later.
- **Ad-hoc SQL analysis stays, read-only.** The agent can still read
  everything, including health data; what changes is that it can no
  longer write by SQL.
- **A new stack to run:** a Linux VM (2–4 GB RAM), k3s, Flux, .NET,
  GHCR. More to update and more ways to break; the audit gains checks
  for the VM's user, the API's listen address and the absence of cluster
  credentials in the agent's home.
- The API is reachable by any local user on loopback; the API key is
  what keeps others out. Two service users now hold database passwords
  (`_garminsync`, `_garminapi`).
- The repo becomes a showcase as well as a tool: `api/`, `deploy/`,
  workflows and this ADR are meant to be read by others.
