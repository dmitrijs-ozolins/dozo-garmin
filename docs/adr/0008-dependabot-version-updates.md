# ADR 0008: Dependabot version updates

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Dmitrijs Ozolins
- **Issue:** #15

## Context

`requirements.txt` uses `>=` floors and the workflows use `actions/*`
major tags. Nothing tells us when they go stale. Every change must trace
to an issue ([ADR 0007](0007-github-issues-as-task-tracker.md)), and
Dependabot PRs are opened by a bot with no issue of their own.

## Options considered

1. **Dependabot with a standing issue (#15)**, like #1 for training-plan
   updates. Free, native to GitHub.
2. **Renovate.** More features, but another app to install and configure.
3. **Manual checks.** Dependencies would silently go stale.

## Decision

**Option 1.** `.github/dependabot.yml` covers `pip` (weekly) and
`github-actions` (monthly). The commit-message prefix `Refs #15:` puts the
reference in the PR title, so `pr-issue-link.yml` passes.

- Minor/patch pip updates are grouped; major bumps get their own PR.
- `garminconnect` is excluded from the group and always comes alone.
- No exact pinning (Dependabot raises the `>=` floor) and no auto-merge:
  there is no test suite to gate on.

Review checklist for Dependabot PRs:

- `garminconnect`: read the changelog, run `push_week_runs.py --dry-run`
  and a token login on the Mac mini before merging.
- GitHub Actions major bumps: read the release notes for breaking changes.

## Consequences

- Issue #15 stays open permanently.
- Dependabot security PRs are a repo setting and don't carry the prefix;
  add `Refs #15` to their description by hand.
- Dependabot PRs run only `pr-issue-link.yml` (GitHub-hosted). `agent.yml`
  triggers on issue labels only, so they never reach the self-hosted
  runner.
- The first Dependabot PR should confirm the title passes the link check
  and that the prefix is not doubled by the commit hook.
