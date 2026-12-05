# Mac mini setup — agent user

Goal: chat with Claude Code running on the Mac mini from the phone
(Claude app via Remote Control, optionally Telegram) and have it update
the training schedule and push workouts to the Garmin calendar.

Runs as a dedicated macOS user, `dozo.agent01`, which commits and opens
PRs as a dedicated GitHub user, `dozo-agent01`. Steps marked **(admin)**
need the administrator account; everything else runs as `dozo.agent01`.
The repo lives at `~/Projects/dozo-garmin`.

Related: [AUTOMATION_PLAN.md](AUTOMATION_PLAN.md),
[ADR 0001](adr/0001-remote-task-execution-via-github-issues.md),
[ADR 0004](adr/0004-token-only-garmin-session-in-automation.md),
[ADR 0007](adr/0007-github-issues-as-task-tracker.md).

## 1. Machine prerequisites (admin)

1. Create the user: System Settings → Users & Groups → Add User →
   **Standard** account, name `dozo.agent01`. Then lock it down
   (section 11).
2. Keep the machine up (check first with `pmset -g`; often already set):
   ```bash
   sudo pmset -a sleep 0 autorestart 1
   ```
   `disksleep` only matters for spinning disks — leave it on an SSD.
3. Auto-login as `dozo.agent01` (Users & Groups → Automatically log in
   as). The Claude login lives in the agent's login keychain, which is
   only unlocked in a logged-in desktop session. Auto-login is not
   available while FileVault is on. Trade-off:
   - FileVault **on** (current choice): the disk is encrypted at rest
     (Garmin token, `.env`, local DB); after every reboot someone has to
     type the password before the Remote Control server starts. For a
     planned restart, `sudo fdesetup authrestart` reboots past the
     FileVault unlock screen once.
   - FileVault **off**: unattended recovery after power cuts and
     updates, but anyone with physical access to the mini can read the
     disk.
4. Command-line tools (Homebrew belongs to the admin account; the agent
   user can't `brew install`):
   ```bash
   xcode-select --install             # git
   brew install tmux
   ```
   `gh` is installed per user in step 2.
5. Optional, for copying files from the laptop: System Settings →
   General → Sharing → **Remote Login** on (allow `dozo.agent01` only).

## 2. Shell and per-user tools (agent)

Log in as `dozo.agent01` (Screen Sharing or locally) and open Terminal.

```bash
# Homebrew binaries (installed by admin) on PATH
echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zprofile
exec zsh -l

# Python toolchain, per user (no admin needed)
curl -LsSf https://astral.sh/uv/install.sh | sh

# Claude Code, native installer, per user
curl -fsSL https://claude.ai/install.sh | bash

# GitHub CLI, per user: official release binary into ~/.local/bin
V=$(curl -fsSL https://api.github.com/repos/cli/cli/releases/latest \
    | python3 -c 'import sys,json;print(json.load(sys.stdin)["tag_name"].lstrip("v"))')
cd "$(mktemp -d)"
curl -fsSLO "https://github.com/cli/cli/releases/download/v$V/gh_${V}_macOS_arm64.zip"
curl -fsSLO "https://github.com/cli/cli/releases/download/v$V/gh_${V}_checksums.txt"
grep "gh_${V}_macOS_arm64.zip" "gh_${V}_checksums.txt" | shasum -a 256 -c
unzip -q "gh_${V}_macOS_arm64.zip" && cp "gh_${V}_macOS_arm64/bin/gh" ~/.local/bin/
cd ~

exec zsh -l
uv --version && claude --version && gh --version && tmux -V
```

## 3. GitHub access (agent)

The agent works as its own GitHub user, **`dozo-agent01`**, a
collaborator on this repo only. Its reach is limited by which repos it's
invited to, not by token scopes; its commits and PRs are clearly the
agent's; and you review and merge them as `dmitrijs-ozolins`.

1. As `dmitrijs-ozolins`: repo → Settings → Collaborators → invite
   `dozo-agent01` with the **Write** role (not Maintain/Admin); accept
   the invite as `dozo-agent01`.
2. SSH key for git (on the mini, as `dozo.agent01`): `ssh-keygen -t
   ed25519`, add `~/.ssh/id_ed25519.pub` to `dozo-agent01` → Settings →
   SSH and GPG keys. First connection — check the fingerprint matches
   GitHub's published ED25519 one
   (`SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`):
   ```bash
   ssh -T git@github.com        # "Hi dozo-agent01! ..."
   ```
3. `gh` for issues and PRs (the API needs its own login; SSH only covers
   git):
   ```bash
   gh auth login     # GitHub.com → SSH → skip key upload → web browser,
                     # approve signed in as dozo-agent01 (private window)
   gh auth status    # dozo-agent01, git protocol ssh
   ```
   The browser login always includes `repo`, `read:org` and `gist`, plus
   `admin:public_key` when SSH is chosen. To drop the extras, use a
   classic PAT on `dozo-agent01` with only `repo` + `read:org`
   (`gh auth login --with-token`) and revoke the GitHub CLI OAuth app.
   Fine-grained PATs don't help here: they can't reach another user's
   repo through a collaborator invite.
4. Commit identity — `dozo-agent01`'s no-reply address (its Settings →
   Emails, or `gh api user --jq '"\(.id)+\(.login)@users.noreply.github.com"'`):
   ```bash
   git config --global user.name  "dozo-agent01"
   git config --global user.email "347342578+dozo-agent01@users.noreply.github.com"
   ```

Optional hardening: a repository ruleset on `master` requiring PRs, with
a bypass for the admin role (so your own laptop pushes still work). The
agent's commits then can only reach `master` through a PR.

## 4. Repo and Python env (agent)

```bash
mkdir -p ~/Projects && cd ~/Projects
git clone git@github.com:dmitrijs-ozolins/dozo-garmin.git
cd dozo-garmin
git config core.hooksPath .githooks     # issue ref in every commit (ADR 0007)

uv venv --python 3.12 .venv
uv pip install --python .venv -r requirements.txt
.venv/bin/python -c 'import pydantic, garminconnect'   # both must import
```

`.venv` must be a directory — an editor can leave an empty `.venv`
*file* behind, which `uv venv` won't replace (`rm .venv` first).
`pydantic` comes from the `garminconnect[workout]` extra; without it
`push_week_runs.py` fails with `ExecutableStep() takes no arguments`.

## 5. Secrets (agent)

The agent's `.env` holds **only** `DATABASE_URL`, as the restricted
`dozo_agent` role (password from §12.6, format in §12.7). It is never in
git. The Garmin token, the `garmin_sync` password and the alert bot's
Telegram token belong to the sync service user (§13,
[ADR 0010](adr/0010-sync-service-user-holds-garmin-credentials.md)); the
audit fails if they turn up in the agent's home.

```bash
cd ~/Projects/dozo-garmin
cp .env.example .env && chmod 600 .env
# set DATABASE_URL; leave GARMIN_TOKENS and TELEGRAM_* empty
```

Claude can't read it (deny rule in step 7.3).

## 6. Garmin (agent: dry runs only)

The agent does **not** log in to Garmin and holds no token: the sync
service user has its own session (§13.4). The agent can still build
workouts; the dry run never logs in:

```bash
.venv/bin/python scripts/push_week_runs.py --week 8 --dry-run
```

(Use the latest week number in `WEEKS` in `scripts/push_week_runs.py`.)
A real push needs the token, so the admin runs it as `_garminsync` from
merged `master` (§13.6), until the scheduled calendar sync exists
([AUTOMATION_PLAN](AUTOMATION_PLAN.md) step 2).

## 7. Claude Code (agent)

### 7.1 Login and trust

```bash
cd ~/Projects/dozo-garmin
claude          # /login → claude.ai subscription account; trust the folder; then /exit
```

### 7.2 Agent-user instructions

The laptop's Claude memory doesn't exist here. Put the mini-specific
rules in the agent user's global `CLAUDE.md` (machine-local, not in the
repo):

```bash
mkdir -p ~/.claude
cat > ~/.claude/CLAUDE.md <<'EOF'
# Mac mini agent

- Training conversations (analysing runs, progress log, plan changes,
  syncing weeks to Garmin): commit the changes yourself without asking.
  Scope: training_plan/ and workout builders / WEEKS in
  scripts/push_week_runs.py.
  - Branch `<issue>-<slug>` off an up-to-date master (git pull first);
    standing issue #1 "Training plan & log updates" unless a specific
    issue exists. If an open PR branch for #1 exists, add commits to it.
  - Commit only the files you changed (`git commit -- <paths>`); the
    commit-msg hook appends (#N).
  - Push the branch, open a PR with `Refs #1` (or `Closes #N` for a
    specific issue), switch back to master. Never push to master.
  - No personal reasons for missed sessions or raw health data in
    committed text — the repo is public.
- Before any real Garmin write, run the same command with --dry-run and
  show what will change; then run it for real.
- Reply with the PR link and what was pushed to the Garmin calendar.
EOF
```

### 7.3 Pre-approved commands

So a permission prompt doesn't stall the session while you're on the
phone. Machine-local file, ignored by `.gitignore` (check `git status`
stays clean afterwards). The `Read` deny rules also stop Claude from
writing those files. To approve each real Garmin write from the phone,
narrow the first rule to `push_week_runs.py --dry-run:*`.

```bash
cat > ~/Projects/dozo-garmin/.claude/settings.local.json <<'EOF'
{
  "permissions": {
    "allow": [
      "Bash(.venv/bin/python scripts/push_week_runs.py:*)",
      "Bash(git status:*)",
      "Bash(git diff:*)",
      "Bash(git log:*)",
      "Bash(git pull:*)",
      "Bash(git fetch:*)",
      "Bash(git switch:*)",
      "Bash(git checkout:*)",
      "Bash(git add:*)",
      "Bash(git commit:*)",
      "Bash(git push -u origin:*)",
      "Bash(git push origin:*)",
      "Bash(gh issue list:*)",
      "Bash(gh issue view:*)",
      "Bash(gh pr list:*)",
      "Bash(gh pr view:*)",
      "Bash(gh pr create:*)"
    ],
    "deny": [
      "Bash(git push origin master:*)",
      "Bash(git push --force:*)",
      "Bash(git push -f:*)",
      "Read(./.env)",
      "Read(~/.dozo-garmin/**)"
    ]
  }
}
EOF
```

File edits are covered by starting the server in `acceptEdits` mode
(next step). Anything not listed still asks — approve it from the phone.

### 7.4 Remote Control server

Start it from Terminal **in the agent's desktop session** (not over
SSH — the keychain with the Claude login must be unlocked):

```bash
cd ~/Projects/dozo-garmin
tmux new-session -A -s claude \
  "claude remote-control --name dozo-garmin --permission-mode acceptEdits"
```

First run asks `Enable Remote Control? (y/n)` → `y`, and possibly the
spawn mode → `1` (`same-dir`; worktrees wouldn't have `.venv` / `.env`).
Press space for a QR code. Detach with `Ctrl-b d`; reattach with
`tmux attach -t claude`.

Start it automatically after reboot / auto-login:

```bash
mkdir -p ~/bin
cat > ~/bin/claude-rc.command <<'EOF'
#!/bin/zsh -l
cd ~/Projects/dozo-garmin
exec tmux new-session -A -s claude \
  "claude remote-control --name dozo-garmin --permission-mode acceptEdits"
EOF
chmod +x ~/bin/claude-rc.command
```

System Settings → General → Login Items → **+** →
`~/bin/claude-rc.command`. It opens Terminal at login and starts (or
reattaches to) the server.

If the server was stopped, `claude remote-control` in the same folder
within ~4 hours brings the previous sessions back.

## 8. Phone

1. Claude app → **Code** → the `dozo-garmin` session from the mini (or
   scan the QR code).
2. Test read-only first:
   > Show week 8 from push_week_runs.py and what's currently scheduled in
   > Garmin for this week. Don't change anything.
3. Then a real change:
   > Move Thursday's hills to Friday, dry-run first, then push to Garmin
   > and open the PR.

Usage counts against the same Claude subscription limits as the laptop.

## 9. Optional: Telegram instead of / next to the Claude app

Official channel plugin (research preview, needs [Bun](https://bun.sh)):

```bash
curl -fsSL https://bun.sh/install | bash && exec zsh -l
cd ~/Projects/dozo-garmin && claude
```

In Claude Code:

```
/plugin install telegram@claude-plugins-official      # scope: user
/telegram:configure <bot token from @BotFather>
/exit
```

Run with the channel (instead of, or in a second tmux window next to,
the Remote Control server):

```bash
claude --channels plugin:telegram@claude-plugins-official --permission-mode acceptEdits
```

Message the bot → it replies with a pairing code →
`/telegram:access pair <code>` → `/telegram:access policy allowlist`.

Use a **separate bot** for this channel. The plugin keeps its token in
the agent's `~/.claude`, so reusing the sync-alert bot would hand the
agent that token and undo
[ADR 0010](adr/0010-sync-service-user-holds-garmin-credentials.md). The
alert bot's token (`garmin_sync/notify.py`) lives only in the service's
`.env` (§13.3).

## 10. GitHub Actions runner: issue label → work on the mini

Review issues on GitHub (web or mobile app) and add a label; the mini
picks it up ([`.github/workflows/agent.yml`](../.github/workflows/agent.yml),
ADR 0001 option 3b):

| Label you add | What the mini does |
|---|---|
| `agent:analyze` | Reads the issue and code, posts a proposed approach + numbered questions as an issue comment. No file changes. |
| `agent:implement` | Implements on branch `<issue>-<slug>`, commits, pushes, opens a PR `Closes #N`, links it on the issue. The push and PR are done as `dozo-agent01` (step 3's SSH key and `gh` login); issue comments come from `github-actions`. |

The label is removed when the run ends (success or failure), so adding it
again re-runs. Only labels you add, on issues you opened, count; runs
queue one at a time. The repo is public, so anyone can comment: Claude
sees the issue body and only your comments and earlier agent output.
For someone else's issue, copy what you want into a new issue of your own.

Typical flow: write the issue → `agent:analyze` → answer its questions in
a comment (or edit the issue) → `agent:implement` → review the PR →
merge. Comments on the issue take precedence over the original text.
Feedback on a PR: comment on the issue and add `agent:implement` again —
it continues on the same branch and comments on the open PR.

### 10.1 Install the runner (agent)

1. On github.com **as `dmitrijs-ozolins`** (adding runners needs repo
   admin; `dozo-agent01` only has Write): repo → Settings → Actions →
   Runners → **New self-hosted runner** → macOS, ARM64. Keep the page
   open — it shows the download URL and a one-time registration token
   (valid ~1 hour). The token only registers the runner; jobs don't act
   as either GitHub user.
2. On the mini, as `dozo.agent01` (the runner runs as whoever runs
   `config.sh` / `svc.sh`):
   ```bash
   mkdir -p ~/actions-runner && cd ~/actions-runner
   # download + extract: copy the two commands (curl …, tar xzf …) from the GitHub page
   ./config.sh --url https://github.com/dmitrijs-ozolins/dozo-garmin \
     --token <token from the page> \
     --name mac-mini --labels dozo-agent --unattended
   ```
3. Give the runner the same PATH as your login shell (it needs `claude`,
   `uv` and `gh`, which live in `~/.local/bin` / Homebrew). Run it from
   Terminal.app, not a VS Code terminal, or the editor's folders end up
   in it too:
   ```bash
   zsh -lc 'echo $PATH' > ~/actions-runner/.path
   ```
4. Run it as a service. On macOS `svc.sh` installs a **LaunchAgent**:
   ```bash
   ./svc.sh install && ./svc.sh start && ./svc.sh status
   ```
   Settings → Actions → Runners should show `mac-mini` as **Idle**.
5. Give the runner's Claude a login — pick **one** of the two options.
   Without this every job fails with `Not logged in · Please run
   /login`, and in `--output-format text` that message goes into the
   output file rather than the run log.

   **Option A — the agent's keychain login (current choice).** The plist
   `svc.sh` generates has `SessionCreate = true`, which starts the
   runner in its own security session, cut off from the login keychain
   that holds the `claude` `/login` from step 7.1. Turn it off so the
   runner joins the logged-in desktop session. Run in Terminal on the
   mini's desktop, not over SSH:
   ```bash
   P=~/Library/LaunchAgents/actions.runner.dmitrijs-ozolins-dozo-garmin.mac-mini.plist
   cd ~/actions-runner && ./svc.sh stop
   plutil -replace SessionCreate -bool false "$P"
   plutil -p "$P" | grep SessionCreate        # => false
   ./svc.sh start && ./svc.sh status
   ```
   Repeat the `plutil` line after any `./svc.sh install` — it rewrites
   the plist. Needs `dozo.agent01` logged in (auto-login or the password
   after a reboot), same as the Remote Control server.

   **Option B — a long-lived token in the runner's environment.** Works
   without the keychain, e.g. if the runner should keep working without
   a desktop session. `claude setup-token` creates a 1-year token for
   the same subscription; the runner loads `~/actions-runner/.env` into
   every job, and Claude Code uses `CLAUDE_CODE_OAUTH_TOKEN` instead of
   the keychain:
   ```bash
   claude setup-token                          # browser login, prints the token
   cd ~/actions-runner && touch .env && chmod 600 .env
   echo 'CLAUDE_CODE_OAUTH_TOKEN=<token>' >> .env   # or edit .env, keeping existing lines
   ./svc.sh stop && ./svc.sh start
   ```
   Trade-offs: a plaintext credential on disk (outside the repo, never
   commit it — ADR 0004's rule for Garmin tokens applies in spirit), and
   it's visible to every step of every job. Put a renewal reminder in
   the calendar for a year out. Storing it as a GitHub secret instead
   would work too, but puts the credential on GitHub for no gain on a
   single self-hosted runner. Option A's `SessionCreate` change isn't
   needed with this option.

### 10.2 Repo settings (once, on github.com)

- Settings → Actions → General → **Fork pull request workflows from
  outside collaborators** → *Require approval for all outside
  collaborators*. The agent workflow never runs on PRs anyway; this
  keeps it that way for any future workflow.
- Same page → **Workflow permissions**: leave *Read repository contents*
  as the default — `agent.yml` requests its own write permissions.

### 10.3 First test

1. Open a throwaway issue, e.g. "Agent smoke test: list the ADRs in a
   comment", add `agent:analyze`.
2. Within a minute: a "🤖 started" comment, then the analysis comment;
   the label disappears. Run log: repo → Actions → *Mac mini agent*.
3. Then the real one: #10 → `agent:analyze` first.

What the runner's Claude may do: read/edit files in its own checkout
(`~/actions-runner/_work/…`, separate from `~/Projects/dozo-garmin`, so it
doesn't collide with the Remote Control session), `git add/commit`,
`py_compile` / `pytest`, and Garmin scripts with
`--dry-run` only. Pushing, PRs and real Garmin writes are done by the
fixed workflow steps or by you.

## 11. Lock down the agent user (admin)

`dozo.agent01` runs Claude unattended (`acceptEdits`, the runner) on
instructions that arrive from GitHub and the phone. Assume anything that
user can read, a confused or prompt-injected agent can read too and
commit to this **public** repo. Claude's allow/deny rules (step 7.3) only
narrow what Claude does. The real boundary is macOS user permissions, so
set them as if the agent were an untrusted user.

1. **No admin rights.** It must be a Standard account (step 1). Check
   with `dseditgroup -o checkmember -m dozo.agent01 admin`. If it's an
   admin, remove it with
   `sudo dseditgroup -o edit -d dozo.agent01 -t user admin`. Never add it
   to `admin` "to make brew work".
2. **Close every other home folder.** macOS creates home folders as
   `755`. Any user can then list them and read the files at their top
   level, such as `~/.zshrc`, `~/.gitconfig` and anything saved straight
   into the home folder. `750` isn't enough, because all users share the
   `staff` group. Repeat for every user except the agent:
   ```bash
   sudo chmod 700 /Users/<admin>             # each other user
   sudo chmod 700 /Users/dozo.agent01        # and the agent's own
   ```
   Desktop, Documents, Downloads and Library are already `700` inside.
   The only side effect is that other users lose access to that user's
   `~/Public` Drop Box.
3. **No shared spots for data.** Every user can read `/Users/Shared`,
   `/tmp` and any external drive set to *Ignore ownership on this volume*
   (Finder → Get Info). Don't put files you want kept from the agent
   there. To hand the agent files it may read but not change, use the
   share in §11.2.
4. **Keep the admin's tools admin-owned.** The agent must not be able to
   write to `/opt/homebrew` or `/Applications`. Otherwise it could
   replace a binary that the admin later runs, and the next `brew` run
   would execute the agent's code as the admin. Don't `chown` them to the
   agent.
5. **No admin or personal credentials on the agent's side.**
   - Give the admin a different password from the agent.
   - Don't type the admin password in the agent's session.
   - Don't copy the admin's or laptop's SSH keys, `gh` login or PATs
     into it.
   - The agent acts only as `dozo-agent01`, a Write collaborator on this
     repo (step 3). Its GitHub reach is that, and nothing of
     `dmitrijs-ozolins`'s.
6. **Remote access only for whom it's needed.**
   - System Settings → General → Sharing: **Remote Login** and **Screen
     Sharing** → *Only these users*, or turn them off.
   - With Remote Login on, use key-only SSH. Add your laptop's public
     key to the target user's `~/.ssh/authorized_keys` **first**, then
     turn off password login:
     ```bash
     printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\n' \
       | sudo tee /etc/ssh/sshd_config.d/100-no-passwords.conf
     sudo launchctl kickstart -k system/com.openssh.sshd
     ```
7. **Machine basics.**
   - Firewall on: System Settings → Network → Firewall.
   - Guest User off: Users & Groups.
   - FileVault on (step 1).
   - Automatic updates: Software Update → *Install Security Responses
     and system files* on.
8. **No extra privacy grants.** Under Privacy & Security, don't grant
   Full Disk Access, Accessibility or Screen Recording to Terminal,
   `claude` or the runner in the agent's session. Nothing in this setup
   needs them.

What stays visible by design:
- `ps` shows every user's processes and their command lines, so never
  pass secrets as arguments in the admin's session.
- System files and `/Applications` stay readable.

Optional extra layer: Claude Code's `/sandbox` (Seatbelt on macOS) also
confines the agent's own Bash commands. Points 1–4 hold regardless.

### 11.1 Verify

[`scripts/audit_mac_mini.sh`](../scripts/audit_mac_mini.sh) is read-only.
It runs each check *as the agent*, for example "can `dozo.agent01` enter
`/Users/<admin>`?", and prints PASS / FAIL / WARN. Run it as the admin from
a copy the agent can't edit. Never run it from `~dozo.agent01/Projects/…`:
under `sudo`, root would execute whatever the agent put in that file.

```bash
# as the admin
curl -fsSLo ~/audit_mac_mini.sh \
  https://raw.githubusercontent.com/dmitrijs-ozolins/dozo-garmin/master/scripts/audit_mac_mini.sh
less ~/audit_mac_mini.sh          # read it before running it as root
sudo zsh ~/audit_mac_mini.sh      # default user: dozo.agent01
```

Rerun it after adding a user, macOS upgrades and changes to Sharing.

### 11.2 Read-only share for the agent

`/opt/dozo-agent-share` is where the admin puts data files for the agent.
The admin owns the folder and the files. The group `agentshare`, holding
only `dozo.agent01`, can read them. Nobody else can enter. The agent can't
add, change, rename or delete anything there. It sits in `/opt`, not in
the agent's home, where the agent could rename it, and not in
`/Users/Shared`, which every user can read (point 3).

```bash
# as the admin: a group with only the agent in it
sudo dseditgroup -o create -r "dozo.agent01 read-only share" agentshare
sudo dseditgroup -o edit -a dozo.agent01 -t user agentshare

# the folder: admin writes, the group reads, others get nothing.
# setgid (the 2 in 2750) gives new files the agentshare group.
sudo install -d -o "$USER" -g agentshare -m 2750 /opt/dozo-agent-share
```

Add files as the admin, readable by the group only:

```bash
install -m 640 ~/some-data.yml /opt/dozo-agent-share/
```

Files saved straight into the folder (Finder, an editor) get your default
`644`. That's still closed to other users, because the folder is `750`;
the audit flags it as a warning. Fix with
`chmod 640 /opt/dozo-agent-share/*`.

Check from the agent's side:

```bash
sudo -u dozo.agent01 ls -l /opt/dozo-agent-share             # lists files
sudo -u dozo.agent01 touch /opt/dozo-agent-share/x           # Permission denied
sudo -u dozo.agent01 rm /opt/dozo-agent-share/some-data.yml  # Permission denied
```

- Processes already running as `dozo.agent01` (the runner, Claude
  sessions) see the new group only after the agent logs in again or the
  mini reboots.
- Anything here is as readable to the agent as its own files: a confused
  agent could commit it to this public repo. Only put data here that the
  agent is meant to have.

## 12. Postgres (admin)

Why it's set up this way:
[ADR 0009](adr/0009-local-postgres-on-mac-mini.md). In short, the server is
a LaunchDaemon running as the hidden service user `_garminpg`, never as the
admin or the agent. The sync connects as `garmin_sync`, which can only
SELECT, INSERT and UPDATE. The agent connects as `dozo_agent`, which can
read everything but write only planned workouts and injury notes
([ADR 0010](adr/0010-sync-service-user-holds-garmin-credentials.md)).
Nothing listens on the network.

Run everything as the admin, from **the admin's own clone** of the repo.
Never use the agent's `~dozo.agent01/Projects/…`: these files get installed
as root.

```bash
cd ~/Projects/dozo-garmin && git pull     # the admin's clone
```

The blocks below that use `$PG` set it first, so each one also works in a
fresh terminal.

### 12.1 Install

```bash
brew install postgresql@19
ls /opt/homebrew/opt/postgresql@19/bin/initdb    # must exist
```

Never run `brew services start postgresql@19`. That would start a second
server as the admin, from Homebrew's own data directory.

### 12.2 Service user

Pick an ID below 500, so macOS hides the user. It must be unused as both a
user ID and a group ID, so both commands must print nothing:

```bash
dscl . -list /Users UniqueID | awk '$2==451'
dscl . -list /Groups PrimaryGroupID | awk '$2==451'

sudo dscl . -create /Groups/_garminpg
sudo dscl . -create /Groups/_garminpg PrimaryGroupID 451
sudo dscl . -create /Groups/_garminpg Password '*'
sudo dscl . -create /Users/_garminpg
sudo dscl . -create /Users/_garminpg UniqueID 451
sudo dscl . -create /Users/_garminpg PrimaryGroupID 451
sudo dscl . -create /Users/_garminpg UserShell /usr/bin/false
sudo dscl . -create /Users/_garminpg NFSHomeDirectory /var/empty
sudo dscl . -create /Users/_garminpg RealName "dozo-garmin Postgres"
sudo dscl . -create /Users/_garminpg Password '*'
sudo dscl . -create /Users/_garminpg IsHidden 1
id _garminpg        # uid=451(_garminpg) gid=451(_garminpg)
```

It has no password, no shell, no home folder and no admin rights. Nothing
can log in as it. Only root can act as it, with `sudo -u`.

### 12.3 Data directory

```bash
PG=/opt/homebrew/opt/postgresql@19/bin
sudo install -d -o root -g wheel -m 755 /opt/garmin-pg
sudo install -d -o _garminpg -g _garminpg -m 700 \
  /opt/garmin-pg/data /opt/garmin-pg/run /opt/garmin-pg/log
cd /tmp && sudo -u _garminpg "$PG/initdb" -D /opt/garmin-pg/data \
  --auth-local=peer --auth-host=scram-sha-256 --encoding=UTF8 --locale=en_US.UTF-8
cd ~/Projects/dozo-garmin
```

The superuser is named after the OS user, `_garminpg`, so `peer` login
works without a user map.

### 12.4 Config

These commands replace initdb's `pg_hba.conf` and add
[`postgres/garmin.conf`](../postgres/garmin.conf): localhost only, socket
in `/opt/garmin-pg/run`, logs in `/opt/garmin-pg/log`.

```bash
sudo install -o _garminpg -g _garminpg -m 600 \
  postgres/garmin.conf postgres/pg_hba.conf /opt/garmin-pg/data/
echo "include 'garmin.conf'" | sudo -u _garminpg tee -a /opt/garmin-pg/data/postgresql.conf >/dev/null
```

### 12.5 Start the server

```bash
sudo install -o root -g wheel -m 644 launchd/dozo-garmin.postgres.plist /Library/LaunchDaemons/
sudo launchctl bootstrap system /Library/LaunchDaemons/dozo-garmin.postgres.plist
sudo launchctl print system/dozo-garmin.postgres | grep -E 'state|pid'   # state = running
sudo lsof -nP -iTCP:5432 -sTCP:LISTEN     # 127.0.0.1 and [::1] only
```

It starts at every boot, before anyone logs in. If it doesn't come up,
look in `sudo cat /opt/garmin-pg/log/launchd.log` and
`sudo sh -c 'tail -20 /opt/garmin-pg/log/postgresql-*.log'`.

After changing the plist, reload it. `bootstrap` alone doesn't replace a
job that's already loaded:

```bash
sudo launchctl bootout system/dozo-garmin.postgres
sudo install -o root -g wheel -m 644 launchd/dozo-garmin.postgres.plist /Library/LaunchDaemons/
sudo launchctl bootstrap system /Library/LaunchDaemons/dozo-garmin.postgres.plist
```

### 12.6 Database, roles, schema

[`postgres/roles.sql`](../postgres/roles.sql) creates the `garmin`
database and two roles. `db_owner` (NOLOGIN) owns the tables.
`garmin_sync` gets SELECT, INSERT and UPDATE.
Then apply [`garmin_sync/schema.sql`](../garmin_sync/schema.sql) as the
owner. Both files go in through stdin, because `_garminpg` can't read your
home folder.

```bash
PG=/opt/homebrew/opt/postgresql@19/bin
sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d postgres \
  -v ON_ERROR_STOP=1 -f - < postgres/roles.sql
sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d garmin \
  -v ON_ERROR_STOP=1 -c "SET ROLE db_owner" -f - < garmin_sync/schema.sql
```

Rerun the second command whenever `schema.sql` gains a table or column,
then rerun `agent_role.sql` (below): its grants name columns. The sync
never creates tables itself. If a table is missing, it fails with
`relation "…" does not exist`.

**Set up before the roles were renamed** (`garmin_owner`, `garmin_app`)?
Rename them once and load the new `pg_hba.conf` (it adds `dozo_agent`).
Grants, default privileges and ownership follow the role, so nothing else
changes. Do this before creating the agent's role below:

```bash
PG=/opt/homebrew/opt/postgresql@19/bin
sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d postgres -v ON_ERROR_STOP=1 \
  -c "ALTER ROLE garmin_owner RENAME TO db_owner" \
  -c "ALTER ROLE garmin_app RENAME TO garmin_sync"
sudo install -o _garminpg -g _garminpg -m 600 postgres/pg_hba.conf /opt/garmin-pg/data/
sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d postgres -c "SELECT pg_reload_conf()"
```

Then create the agent's role,
[`postgres/agent_role.sql`](../postgres/agent_role.sql). It can be rerun;
new tables are readable by the agent automatically, but writable only if
the file grants it:

```bash
PG=/opt/homebrew/opt/postgresql@19/bin
sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d garmin \
  -v ON_ERROR_STOP=1 -f - < postgres/agent_role.sql
```

Set the `dozo_agent` and `garmin_sync` passwords, a different one each.
Use hex, so they need no escaping in a URL.
Use `\password` so it stays out of shell history and `ps`. `PSQL_HISTORY`
stops psql, running as `_garminpg` but with your `HOME`, from trying to
write `~/.psql_history` (it can't, and would say so on `\q`). Generate
each password in your terminal and paste it straight where it goes —
never into a file in this repo:

- `dozo_agent` → the agent's `.env` (§12.7);
- `garmin_sync` → the sync service's `.env` (§13.3). Never the agent's.

```bash
PG=/opt/homebrew/opt/postgresql@19/bin
openssl rand -hex 24
sudo -u _garminpg env PSQL_HISTORY=/dev/null "$PG/psql" -h /opt/garmin-pg/run -d postgres
#   \password dozo_agent
#   \q
```

### 12.7 Agent connection (agent)

As `dozo.agent01`, in `~/Projects/dozo-garmin/.env` (step 5), with the
`dozo_agent` password:

```bash
DATABASE_URL=postgresql://dozo_agent:<hex>@localhost:5432/garmin
```

Check that it connects, and that it **can't** write synced data, delete,
truncate or create tables. Each statement runs inside a transaction that
is rolled back. Every line should say `denied`:

```bash
cd ~/Projects/dozo-garmin
.venv/bin/python scripts/plan_cli.py list-workouts    # no error (empty is fine)
.venv/bin/python - <<'EOF'
import os, psycopg
from dotenv import load_dotenv
load_dotenv(".env")    # explicit path: find_dotenv() fails on a script from stdin
with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    for sql in ("INSERT INTO sync_log (kind) VALUES ('x')",
                "UPDATE wellness_daily SET raw = NULL",
                "UPDATE activities SET raw = NULL",
                "DELETE FROM planned_workouts", "TRUNCATE sync_log",
                "UPDATE planned_workouts SET status = 'synced'",
                "UPDATE planned_workouts SET garmin_workout_id = 1",
                "UPDATE sync_requests SET status = 'done'",
                "DROP TABLE sync_log", "CREATE TABLE t (x int)",
                "COPY sync_log TO PROGRAM 'id'"):
        try:
            conn.execute(sql)
            print("ALLOWED (bad):", sql)
        except psycopg.errors.InsufficientPrivilege:
            print("denied:", sql)
        conn.rollback()
EOF
```

### 12.8 Upgrades and checks

- **Minor updates** (`brew upgrade postgresql@19`): restart the server with
  `sudo launchctl kickstart -k system/dozo-garmin.postgres`.
- **A new major version** (20): needs `pg_upgrade` or a dump and restore,
  plus the new path in the plist. Plan it as its own issue.
- **Backups:** none yet. Add them as their own issue once a backup disk
  exists.
- **After any change**, rerun the audit (§11.1). Its Postgres checks:
  - the server runs only as `_garminpg`
  - `/opt/garmin-pg/*` is `700` and the agent can't enter it
  - `pg_hba.conf` has no `trust` line
  - the server listens on loopback only

## 13. Sync service (admin)

Why: [ADR 0010](adr/0010-sync-service-user-holds-garmin-credentials.md).
In short, the daily sync runs as the hidden service user `_garminsync`,
started by a LaunchDaemon. It is the only user that holds the Garmin
token, the `garmin_sync` password and the Telegram token. It runs code
from its own clone, which it resets to `origin/master` before every run,
so the agent's code reaches it only through a merged PR.

Layout, all owned by `_garminsync`, and the agent can't enter any of it:

| Path | What |
|---|---|
| `/opt/garmin-sync/` (`700`) | its home folder |
| `repo/` | its own clone, over HTTPS, no credentials |
| `.venv/` | its Python environment |
| `.env` (`600`) | `DATABASE_URL`, `GARMIN_TOKENS`, `TELEGRAM_*` |
| `.dozo-garmin/garmin_tokens.json` (`600`) | the Garmin session |
| `log/sync.log` | output of each daily run |
| `log/calendar.log` | output of the calendar sync, when it does something |
| `state/` | marks a calendar sync that is failing, so it alerts once |

As with §12, run everything as the admin from **your own clone**, after
`git pull`. `uv` comes from Homebrew, so the service user can run it:

```bash
cd ~/Projects/dozo-garmin && git pull
brew install uv
```

`sudo -u` keeps your current folder, which `_garminsync` can't read; the
blocks below `cd /` first so it doesn't complain.

### 13.1 Service user

As in §12.2, with an ID that is free as both a user and a group ID — both
`dscl` lines must print nothing:

```bash
dscl . -list /Users UniqueID | awk '$2==452'
dscl . -list /Groups PrimaryGroupID | awk '$2==452'

sudo dscl . -create /Groups/_garminsync
sudo dscl . -create /Groups/_garminsync PrimaryGroupID 452
sudo dscl . -create /Groups/_garminsync Password '*'
sudo dscl . -create /Users/_garminsync
sudo dscl . -create /Users/_garminsync UniqueID 452
sudo dscl . -create /Users/_garminsync PrimaryGroupID 452
sudo dscl . -create /Users/_garminsync UserShell /usr/bin/false
sudo dscl . -create /Users/_garminsync NFSHomeDirectory /opt/garmin-sync
sudo dscl . -create /Users/_garminsync RealName "dozo-garmin sync"
sudo dscl . -create /Users/_garminsync Password '*'
sudo dscl . -create /Users/_garminsync IsHidden 1
id _garminsync      # uid=452(_garminsync) gid=452(_garminsync)

sudo install -d -o _garminsync -g _garminsync -m 700 /opt/garmin-sync /opt/garmin-sync/log
```

Unlike `_garminpg`, its home is a real folder: the Garmin token and `uv`'s
Python live there.

### 13.2 Clone and Python

```bash
cd /
sudo -u _garminsync -H git clone --quiet \
  https://github.com/dmitrijs-ozolins/dozo-garmin.git /opt/garmin-sync/repo
sudo -u _garminsync -H uv venv --quiet --python 3.12 /opt/garmin-sync/.venv
sudo -u _garminsync -H uv pip install --quiet --python /opt/garmin-sync/.venv \
  -r /opt/garmin-sync/repo/requirements.txt
sudo -u _garminsync -H /opt/garmin-sync/.venv/bin/python -c 'import pydantic, garminconnect, psycopg'
```

### 13.3 Secrets

Set a new `garmin_sync` password as in §12.6 (`\password garmin_sync`).
Then write the `.env`. `cat` reads what you paste, so none of it lands in
shell history; finish with Enter, then Ctrl-D:

```bash
cd /
sudo -u _garminsync -H sh -c 'umask 077; cat > /opt/garmin-sync/.env'
```

Paste, with the real values:

```bash
DATABASE_URL=postgresql://garmin_sync:<hex>@localhost:5432/garmin
GARMIN_TOKENS=/opt/garmin-sync/.dozo-garmin/garmin_tokens.json
TELEGRAM_BOT_TOKEN=<token>
TELEGRAM_CHAT_ID=<chat id>
```

`GARMIN_TOKENS` is a path, not the token itself: the Garmin library then
writes refreshed tokens back to that file after each run (mode `600`,
atomic replace).

### 13.4 Garmin login

A fresh login for this user (ADR 0004): your Garmin email, password and
MFA code are typed only here, in your terminal. Keep the token where it
is: never copy it to the `GARMIN_TOKENS` GitHub secret.

```bash
cd /
sudo -u _garminsync -H sh -c \
  'cd /opt/garmin-sync/repo && ../.venv/bin/python scripts/bootstrap_auth.py'
```

Do the same after Garmin revokes the session (roughly yearly, or when a
run fails asking for MFA).

### 13.5 First run, then schedule

Run it once by hand, as launchd would. It should print `master at …`,
then `Synced N activities + wellness for …`:

```bash
cd /
sudo -u _garminsync -H env PATH=/opt/homebrew/bin:/usr/bin:/bin \
  /bin/zsh /opt/garmin-sync/repo/scripts/sync_service.sh
```

Then install [`launchd/dozo-garmin.sync.plist`](../launchd/dozo-garmin.sync.plist)
— daily at 06:30, syncing yesterday (UTC):

```bash
cd ~/Projects/dozo-garmin     # your clone: the paths below are relative to it
sudo install -o root -g wheel -m 644 launchd/dozo-garmin.sync.plist /Library/LaunchDaemons/
sudo launchctl bootstrap system /Library/LaunchDaemons/dozo-garmin.sync.plist
```

To run it now, and to read its log:

```bash
sudo launchctl kickstart system/dozo-garmin.sync
sudo tail -n 30 /opt/garmin-sync/log/sync.log
```

After changing the plist: `bootout`, `install`, `bootstrap`, as in §12.5.

A failed run sends a Telegram alert, and shows in the log and as a
non-zero `last exit code` in `sudo launchctl print system/dozo-garmin.sync`.
A failure is retried once after 15 minutes, except when the Garmin session
is gone: then the alert says to re-bootstrap (§13.4). If `git fetch`
fails, the last-known-good checkout runs and the alert says so.

Rotate the log monthly, keeping a year:

```bash
cd ~/Projects/dozo-garmin
sudo install -o root -g wheel -m 644 \
  launchd/dozo-garmin-sync.newsyslog.conf /etc/newsyslog.d/dozo-garmin-sync.conf
```

The log folder is closed to the agent; it sees run results in the
`sync_log` table. If it needs a detail, paste it a redacted excerpt.

### 13.6 Pushing a whole week by hand

Day-to-day changes go through the calendar sync (§13.9). A whole phase
week from `push_week_runs.py` still goes by hand: only from merged
`master`, and always `--dry-run` first:

```bash
cd /
P="sudo -u _garminsync -H /opt/garmin-sync/.venv/bin/python /opt/garmin-sync/repo/scripts/push_week_runs.py"
sudo -u _garminsync -H git -C /opt/garmin-sync/repo pull --quiet --ff-only
$P --week 8 --dry-run
$P --week 8
```

### 13.7 Migrating from the agent's secrets

After §13.5 and a day of scheduled runs, as the admin:

1. Delete the agent's Garmin token:
   `sudo rm ~dozo.agent01/.dozo-garmin/garmin_tokens.json`.
2. In the agent's `.env`, keep only `DATABASE_URL` as `dozo_agent`; empty
   `GARMIN_TOKENS` and `TELEGRAM_*`.
3. Rotate what the agent has seen:
   - the `garmin_sync` password: it is the old `garmin_app` one, which
     the agent's `.env` held, unless you set a new one in §13.3;
   - the alert bot's token: `/revoke` in BotFather, and put the new one
     only in the service's `.env`.
4. Run the audit (§11.1). "Agent's own secrets" and "Sync service" must
   have no FAIL or WARN.
5. Retire the GitHub copy of the Garmin session
   ([ADR 0013](adr/0013-mac-mini-owns-the-garmin-session.md)). The
   workflow that used it is gone from the repo; delete the secret, and
   any secrets PAT, so only `_garminsync` holds a session:

   ```bash
   gh secret list                   # expect GARMIN_TOKENS, nothing else
   gh secret delete GARMIN_TOKENS
   ```

   If a `GH_SECRETS_PAT` token still exists under GitHub → Settings →
   Developer settings → Fine-grained tokens, delete it there too.

### 13.8 Upkeep

- **Garmin session gone** (the alert says so, roughly yearly): §13.4.
- **"The database schema is behind the code"**: a merged PR changed
  `schema.sql`; rerun §13.9 step 1.
- **After a merge**, the service runs the new code within 5 minutes. The
  agent's clone pulls at the start of its next conversation (project
  instructions). Steps the admin has to do are listed in the PR.
- **Review with care** any PR that touches `scripts/sync_service.sh`, the
  plist, `garmin_sync/` or `requirements.txt` (Dependabot's too): once
  merged, the service runs it with the credentials.
- The audit can't check GitHub: now and then confirm that the `master`
  ruleset still requires a PR.
- After any change, rerun the audit (§11.1).

### 13.9 Calendar sync

Why: [ADR 0011](adr/0011-workout-adjustments-as-data-code-as-prs.md). In
short, the agent stores a day's workout in `planned_workouts`
(`plan_cli.py set-workout`), and every 5 minutes the service validates
pending rows and puts them on the Garmin calendar. Each outcome is
announced on Telegram. The agent can't mark a row as synced or point it
at a Garmin workout: the column grants and a trigger keep those to
`garmin_sync`.

1. Apply the new columns and trigger, then the agent's new column
   grants (as in §12.6):

   ```bash
   cd ~/Projects/dozo-garmin && git pull
   PG=/opt/homebrew/opt/postgresql@19/bin
   sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d garmin \
     -v ON_ERROR_STOP=1 -c "SET ROLE db_owner" -f - < garmin_sync/schema.sql
   sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d garmin \
     -v ON_ERROR_STOP=1 -f - < postgres/agent_role.sql
   ```

2. Install [`launchd/dozo-garmin.calendar.plist`](../launchd/dozo-garmin.calendar.plist)
   and the updated log rotation (it adds `calendar.log`). The job runs
   at once: it updates the clone, installs the new requirements
   (`jsonschema`) and finds nothing pending:

   ```bash
   cd ~/Projects/dozo-garmin
   sudo install -o root -g wheel -m 644 launchd/dozo-garmin.calendar.plist /Library/LaunchDaemons/
   sudo launchctl bootstrap system /Library/LaunchDaemons/dozo-garmin.calendar.plist
   sudo install -o root -g wheel -m 644 \
     launchd/dozo-garmin-sync.newsyslog.conf /etc/newsyslog.d/dozo-garmin-sync.conf
   sudo launchctl print system/dozo-garmin.calendar | grep 'last exit code'   # 0
   ```

3. Preview, as the service. A dry run makes no Garmin calls and no
   writes; the agent can run it too, from its own clone:

   ```bash
   cd /
   sudo -u _garminsync -H sh -c 'cd /opt/garmin-sync/repo && set -a && . ../.env && \
     ../.venv/bin/python scripts/sync_calendar.py --dry-run'      # Nothing pending.
   ```

4. Test it end to end with a workout you're fine to see on the watch,
   as the agent (its clone and `.env`):

   ```bash
   cd ~/Projects/dozo-garmin && git pull
   uv pip install --python .venv -r requirements.txt     # adds jsonschema
   cat > /tmp/easy.json <<'JSON'
   {"sport": "running", "name": "Test: easy 30'",
    "steps": [{"type": "interval", "time_s": 1800, "hr": [120, 140]}]}
   JSON
   .venv/bin/python scripts/plan_cli.py set-workout "$(date -v+1d +%F)" /tmp/easy.json
   # within 5 minutes: a Telegram message and the workout on tomorrow's calendar
   .venv/bin/python scripts/plan_cli.py list-workouts --from-date "$(date +%F)"   # status synced
   .venv/bin/python scripts/plan_cli.py cancel-workout <id>                      # and it's gone again
   ```

**Today's activities** ([ADR 0014](adr/0014-check-for-todays-activities-every-15-minutes.md)).
Every 15 minutes between 06:00 and 23:00 the same job lists today's
activities on Garmin and stores new ones with their laps; Telegram says
"🏃 New activity: …" for each. For a workout that just finished, the
agent can run `plan_cli.py request-fetch`: within ~5 minutes yesterday's
and today's activities and laps are in the database (at most one fetch
per 10 minutes; Telegram lists what came in). Wellness and the anomaly
checks stay with the 06:30 run.

**Schema version** (issue #58). Each run first compares the database's
`schema_version` with what the code needs. While the database is older
(a merged PR changed `schema.sql` and step 1 hasn't been rerun yet),
both jobs stop and Telegram says so once: rerun step 1, and after a
missed 06:30 run, `sudo launchctl kickstart system/dozo-garmin.sync`.

`plan_cli.py status`, as the agent or with your own `dozo_agent` login,
shows whether everything is current: schema, grants, the last daily
sync, the last activity check (the calendar job's heartbeat), the latest
activity, and stuck fetches or pushes.

Each run is quiet unless something is pending; `calendar.log` holds what
happened. A failing run (Garmin session gone, database down) alerts once,
stays quiet while it keeps failing, and alerts again when it works. A
failure on a single workout is retried by the next two runs, then the row
becomes `error` and the announcement says why; changing the row retries
it.

### 13.10 History backfill (once)

Issue #53. So the agent can compare plan and execution, fill the database
from the start of the plan (2026-09-01) to yesterday:

- the workouts on the Garmin calendar → `planned_workouts`, status
  `imported` (history: never pushed, read-only for the agent);
- activities and laps;
- daily wellness.

It only reads from Garmin, pausing between calls; the full range takes a
few minutes. Apply the schema first (§13.9 step 1: it adds the
`imported` status and the `plan_vs_actual` view), then dry-run. Check
that the planned workouts listed match the calendar you remember:

```bash
cd /
B="cd /opt/garmin-sync/repo && set -a && . ../.env && ../.venv/bin/python scripts/backfill.py --from 2026-09-01"
sudo -u _garminsync -H sh -c "$B --dry-run"
sudo -u _garminsync -H sh -c "$B"
```

`kept raw` lines are workouts the spec format can't express (a Garmin
zone-number target, say): their rows keep the name and Garmin's raw JSON,
with `spec` empty. Rerunning is safe; it updates what's there.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `claude remote-control` exits with a login error | `claude` → `/login` with the subscription account (API keys aren't supported) |
| `Workspace not trusted` when started from Login Items | Run `claude` once interactively in the folder and trust it |
| Session doesn't appear on the phone after reboot | Agent user not auto-logged in (FileVault?) or the login item didn't run — check `tmux ls` |
| Garmin asks for MFA / 401 | Token expired or revoked — rerun `scripts/bootstrap_auth.py` |
| Commit rejected: "no issue reference" | Branch name must start with the issue number, e.g. `1-progress-log` |
| `git push` asks for credentials | Remote is HTTPS — `git remote set-url origin git@github.com:dmitrijs-ozolins/dozo-garmin.git` |
| `Host key verification failed` | First SSH connection — run `ssh -T git@github.com` and check the fingerprint (step 3) |
| `brew install` → permission denied | Homebrew belongs to the admin account — install as admin, or per user (gh: step 2) |
| Server log: `postmaster became multithreaded during startup` | The plist lacks `LC_ALL` — reinstall the current `launchd/dozo-garmin.postgres.plist` and reload it (§12.5) |
| Sync: `connection refused` on localhost:5432 | Server not running: `sudo launchctl print system/dozo-garmin.postgres`, then `/opt/garmin-pg/log/` (§12.5) |
| `password authentication failed for user "dozo_agent"` (or `garmin_sync`) | `.env` password doesn't match — reset it with `\password dozo_agent` (§12.6) |
| Sync: `relation "…" does not exist` / `permission denied for table` | Schema not applied, or a new table — rerun the `schema.sql` command in §12.6 |
| `ExecutableStep() takes no arguments` | `pydantic` missing — reinstall `requirements.txt` (step 4) |
| `gh` not found from Claude | Claude's shell doesn't read `~/.zprofile`; use `~/.local/bin/gh` |
| Labelled issue, nothing happens | Runner offline (Settings → Actions → Runners), the label was added by someone else / by a bot, or the issue wasn't opened by you |
| Runner job: `claude: command not found` | Rewrite `~/actions-runner/.path` (step 10.1.3), then `./svc.sh stop && ./svc.sh start` |
| Runner job: Claude step exits 1 within a second, empty log | Claude printed `Not logged in` into the output file — runner can't reach the login. Step 10.1.5: `SessionCreate` → false (option A) or `CLAUDE_CODE_OAUTH_TOKEN` (option B) |
| Runner job: Claude login / 401 errors after a reinstall | `./svc.sh install` reset `SessionCreate` to true — redo step 10.1.5 option A; check `dozo.agent01` is logged in |
| Runner job: 401 with option B | Token expired (1 year) — `claude setup-token` again, update `~/actions-runner/.env`, restart the service |
