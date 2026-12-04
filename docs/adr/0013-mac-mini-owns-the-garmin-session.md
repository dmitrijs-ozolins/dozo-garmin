# ADR 0013: The Mac mini sync service owns the only Garmin session; the Actions sync is retired

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Dmitrijs Ozolins
- **Supersedes:** the token storage and re-upload parts of
  [ADR 0004](0004-token-only-garmin-session-in-automation.md)

## Context

[ADR 0004](0004-token-only-garmin-session-in-automation.md) kept the
Garmin session token in the `GARMIN_TOKENS` GitHub Actions secret.
Because Garmin rotates the refresh token on use,
`.github/workflows/daily-sync.yml` re-uploaded the token after every run
with `GH_SECRETS_PAT`, a PAT that could write repo secrets. ADR 0004
expected this to go once the sync moved to the Mac mini, and asked for a
new ADR when it did.

That move is done:

- Postgres runs on the mini ([ADR 0009](0009-local-postgres-on-mac-mini.md)),
  which GitHub-hosted runners can't reach. The workflow has been
  manual-only since #9 and couldn't succeed.
- The daily sync, calendar sync and history backfill run on the mini as
  `_garminsync`, from its own token file
  ([ADR 0010](0010-sync-service-user-holds-garmin-credentials.md),
  [MAC_MINI_SETUP §13](../MAC_MINI_SETUP.md)).

Two consumers of one session break each other: whichever refreshes the
token second holds a revoked one. A second copy in a GitHub secret is
also one more place the token can leak from.

## Options considered

1. **Keep the workflow, manual-only, as a fallback.** It can't reach the
   database, and one manual run would rotate the token under the mini.
2. **Retire it.** The mini is the only place the sync runs.

## Decision

**Option 2.**

- Delete `.github/workflows/daily-sync.yml`, the `--dump-tokens-to`
  option of `scripts/daily_sync.py` and `garmin_sync.auth.dump_tokens`.
- The only automated Garmin session is `_garminsync`'s token file.
  `GARMIN_TOKENS` holds its path; garminconnect writes the rotated token
  back to it.
- The admin deletes the `GARMIN_TOKENS` repo secret and any secrets PAT
  ([MAC_MINI_SETUP §13.7](../MAC_MINI_SETUP.md) step 5).
- Unchanged from ADR 0004: automation resumes from a stored token and
  never logs in with a password; re-running `bootstrap_auth.py` about
  once a year is manual maintenance.

## Consequences

- One owner of the Garmin session, and no Garmin credential in GitHub.
- No token re-upload, so no PAT that can write repo secrets.
- No cloud fallback: if the mini is down, nothing syncs until it's back.
  Missed days can be filled with `scripts/backfill.py`
  ([MAC_MINI_SETUP §13.10](../MAC_MINI_SETUP.md)).
- A local development login (`bootstrap_auth.py` on another machine) is
  a separate Garmin session. It doesn't share a token with the mini, but
  its file must stay on that machine.
