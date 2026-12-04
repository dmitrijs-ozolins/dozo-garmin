#!/bin/zsh
# Read-only security audit of the Mac mini agent user (docs/MAC_MINI_SETUP.md §11).
#
# The agent user runs Claude Code and the GitHub Actions runner unattended, so
# anything that user can read could end up in a commit to this public repo.
# The boundary is macOS user permissions, not Claude's allow-list — this
# script checks that boundary from the agent's side (`sudo -u <agent>`).
#
# Run as the admin, from a copy the agent user can't modify (never from the
# agent's own checkout — root would run whatever the agent put there):
#   sudo zsh audit_mac_mini.sh [agent-user]
# Changes nothing. Exits 1 if any check FAILs.
set -u

AGENT=${1:-dozo.agent01}
[[ $EUID -eq 0 ]] || { print "Run with sudo (checks impersonate $AGENT)."; exit 2; }
id "$AGENT" >/dev/null 2>&1 || { print "No such user: $AGENT"; exit 2; }
AHOME=$(dscl . -read "/Users/$AGENT" NFSHomeDirectory | awk '{print $2}')

fails=0
pass() { print "PASS  $1" }
fail() { print "FAIL  $1"; (( fails++ )) }
warn() { print "WARN  $1" }
# allow <description> <cmd...>: PASS if the command succeeds
allow() { local d=$1; shift; if "$@" >/dev/null 2>&1; then pass "$d"; else fail "$d"; fi }
# deny <description> <cmd...>: PASS if the command fails
deny() { local d=$1; shift; if "$@" >/dev/null 2>&1; then fail "$d"; else pass "$d"; fi }
as_agent() { sudo -u "$AGENT" "$@" }
mode() { stat -f %Lp "$1" }
owner() { stat -f %Su "$1" }

print "== Account"
deny "$AGENT is not in admin" dseditgroup -o checkmember -m "$AGENT" admin
deny "$AGENT is not in wheel" dseditgroup -o checkmember -m "$AGENT" wheel
deny "$AGENT has no sudo rights" sh -c "sudo -n -l -U '$AGENT' | grep -q 'may run'"
deny "Guest user is off" sh -c \
  '[ "$(defaults read /Library/Preferences/com.apple.loginwindow GuestEnabled 2>/dev/null)" = 1 ]'

print "== Other users' data"
for d in /Users/*(/N); do
  [[ $d == /Users/Shared || $d == "$AHOME" || $d == /Users/Guest ]] && continue
  deny "$AGENT can't enter $d (mode $(mode "$d"))" as_agent test -x "$d"
done
allow "$AHOME is 700 (now $(mode "$AHOME"))" test "$(mode "$AHOME")" = 700
others=$(find /Users/Shared -mindepth 1 -maxdepth 1 ! -name '.*' ! -name 'SC Info' 2>/dev/null)
[[ -z $others ]] && pass "/Users/Shared is empty" || warn "/Users/Shared has files every user can see: ${others//$'\n'/, }"
deny "No volume mounted with 'Ignore ownership'" sh -c 'mount | grep -q noowners'

print "== System locations the admin runs code from"
for d in /Applications /Library /opt/homebrew /opt/homebrew/bin /usr/local /usr/local/bin; do
  [[ -e $d ]] || continue
  deny "$AGENT can't write $d" as_agent test -w "$d"
done

print "== Agent's own secrets (ADR 0010: none of the sync service's)"
SVC=_garminsync
# Until the sync service exists the agent may still hold them (migration,
# MAC_MINI_SETUP §13.7): WARN then, FAIL after.
if id "$SVC" >/dev/null 2>&1; then not_held() { deny "$@" }; else
  not_held() { local d=$1; shift; if "$@" >/dev/null 2>&1; then warn "$d (migrate: §13.7)"; else pass "$d"; fi }
fi
not_held "No Garmin token under $AHOME" test -e "$AHOME/.dozo-garmin/garmin_tokens.json"
for f in "$AHOME/Projects/dozo-garmin/.env" "$AHOME/.env"; do
  [[ -f $f ]] || continue
  not_held "$f has no TELEGRAM_BOT_TOKEN value" grep -Eq '^[[:space:]]*TELEGRAM_BOT_TOKEN=[^[:space:]]' "$f"
  not_held "$f has no garmin_sync / garmin_app / db_owner DSN" \
    grep -Eq '^[[:space:]]*DATABASE_URL=.*//(garmin_sync|garmin_app|db_owner|garmin_owner)[:@]' "$f"
  not_held "$f has no GARMIN_TOKENS / GARMIN_PASSWORD value" \
    grep -Eq '^[[:space:]]*GARMIN_(TOKENS|PASSWORD)=[^[:space:]]' "$f"
done
for f in "$AHOME/Projects/dozo-garmin/.env" "$AHOME/.env" \
         "$AHOME/.ssh/id_ed25519" "$AHOME/actions-runner/.credentials"; do
  [[ -e $f ]] || continue
  allow "$f is 600 and owned by $AGENT (now $(mode "$f") $(owner "$f"))" \
    test "$(mode "$f")" = 600 -a "$(owner "$f")" = "$AGENT"
done
[[ -d $AHOME/.ssh ]] && allow "$AHOME/.ssh is 700" test "$(mode "$AHOME/.ssh")" = 700

print "== Postgres (docs/MAC_MINI_SETUP.md §12)"
PGUSER_SVC=_garminpg
PGROOT=/opt/garmin-pg
if id "$PGUSER_SVC" >/dev/null 2>&1; then
  deny "$PGUSER_SVC is not in admin" dseditgroup -o checkmember -m "$PGUSER_SVC" admin
  pg_shell=$(dscl . -read "/Users/$PGUSER_SVC" UserShell 2>/dev/null | awk '{print $2}')
  allow "$PGUSER_SVC has no login shell (now $pg_shell)" test "$pg_shell" = /usr/bin/false
  pg_users=$(ps -axo user=,comm= | awk '$2 ~ /(^|\/)postgres$/ {print $1}' | sort -u | tr '\n' ' ')
  if [[ -z $pg_users ]]; then
    warn "Postgres is not running"
  else
    allow "Postgres runs only as $PGUSER_SVC (now: ${pg_users% })" test "${pg_users% }" = "$PGUSER_SVC"
  fi
  for d in "$PGROOT/data" "$PGROOT/run" "$PGROOT/log"; do
    [[ -d $d ]] || { fail "$d is missing"; continue; }
    allow "$d is 700 and owned by $PGUSER_SVC (now $(mode "$d") $(owner "$d"))" \
      test "$(mode "$d")" = 700 -a "$(owner "$d")" = "$PGUSER_SVC"
    deny "$AGENT can't enter $d" as_agent test -x "$d"
  done
  [[ -f $PGROOT/data/pg_hba.conf ]] && deny "pg_hba.conf has no 'trust' line" \
    grep -Eq '^[[:space:]]*[^#].*[[:space:]]trust([[:space:]]|$)' "$PGROOT/data/pg_hba.conf"
  listen=$(lsof -nP -iTCP:5432 -sTCP:LISTEN -Fn 2>/dev/null | sed -n 's/^n//p' | sort -u | tr '\n' ' ')
  if [[ -n $listen ]]; then
    deny "Postgres listens on loopback only (now: ${listen% })" \
      sh -c "printf '%s\n' $listen | grep -Evq '^(127\.0\.0\.1|\[::1\]):5432$'"
  fi
else
  pass "No $PGUSER_SVC user (Postgres not set up)"
fi

print "== Sync service (docs/MAC_MINI_SETUP.md §13, ADR 0010)"
SROOT=/opt/garmin-sync
PLISTS=(/Library/LaunchDaemons/dozo-garmin.{sync,calendar}.plist)
if id "$SVC" >/dev/null 2>&1; then
  deny "$SVC is not in admin" dseditgroup -o checkmember -m "$SVC" admin
  svc_shell=$(dscl . -read "/Users/$SVC" UserShell 2>/dev/null | awk '{print $2}')
  allow "$SVC has no login shell (now $svc_shell)" test "$svc_shell" = /usr/bin/false
  allow "$SVC is hidden" test "$(dscl . -read "/Users/$SVC" IsHidden 2>/dev/null | awk '{print $2}')" = 1
  allow "$SVC uid is below 500" test "$(id -u "$SVC")" -lt 500
  deny "$AGENT can't sudo as $SVC" as_agent sudo -n -u "$SVC" true
  if [[ -d $SROOT ]]; then
    allow "$SROOT is 700 and owned by $SVC (now $(mode "$SROOT") $(owner "$SROOT"))" \
      test "$(mode "$SROOT")" = 700 -a "$(owner "$SROOT")" = "$SVC"
    deny "$AGENT can't enter $SROOT" as_agent test -x "$SROOT"
    for f in "$SROOT/.env" "$SROOT/.dozo-garmin/garmin_tokens.json"; do
      [[ -e $f ]] || { warn "$f is missing (service not set up yet?)"; continue; }
      allow "$f is 600 and owned by $SVC (now $(mode "$f") $(owner "$f"))" \
        test "$(mode "$f")" = 600 -a "$(owner "$f")" = "$SVC"
    done
    [[ -d $SROOT/log ]] && allow "$SROOT/log is 700 and owned by $SVC" \
      test "$(mode "$SROOT/log")" = 700 -a "$(owner "$SROOT/log")" = "$SVC"
    deny "$SROOT/repo has no stored credentials in its git config" \
      grep -Eqs 'https://[^/@ ]+@|extraheader' "$SROOT/repo/.git/config"
  else
    warn "$SROOT is missing (service not set up yet?)"
  fi
  for PLIST in $PLISTS; do
    if [[ -e $PLIST ]]; then
      allow "$PLIST is root-owned 644 (now $(mode "$PLIST") $(owner "$PLIST"))" \
        test "$(mode "$PLIST")" = 644 -a "$(owner "$PLIST")" = root
      allow "$PLIST runs as $SVC" sh -c "plutil -extract UserName raw '$PLIST' | grep -qx '$SVC'"
    else
      warn "$PLIST is not installed"
    fi
  done
  sync_users=$(ps -axo user=,command= | awk '/scripts\/(sync_service\.sh|daily_sync\.py|sync_calendar\.py|backfill\.py)/ && !/awk/ {print $1}' | sort -u | tr '\n' ' ')
  if [[ -z $sync_users ]]; then
    pass "No sync is running right now"
  else
    allow "The sync runs only as $SVC (now: ${sync_users% })" test "${sync_users% }" = "$SVC"
  fi
else
  warn "No $SVC user (sync service not set up, §13)"
fi

print "== Read-only share (§11.2)"
SHARE=/opt/dozo-agent-share
if [[ -d $SHARE ]]; then
  sowner=$(owner "$SHARE")
  allow "$SHARE is owned by an admin, not $AGENT (now $sowner)" \
    sh -c "[ '$sowner' != '$AGENT' ] && dseditgroup -o checkmember -m '$sowner' admin"
  allow "$SHARE is 750 (now $(mode "$SHARE"))" test "$(mode "$SHARE")" = 750
  allow "$SHARE group is agentshare (now $(stat -f %Sg "$SHARE"))" \
    test "$(stat -f %Sg "$SHARE")" = agentshare
  ingroup=$(dscl . -read /Groups/agentshare GroupMembership 2>/dev/null | cut -d' ' -f2-)
  allow "agentshare holds only $AGENT (now: ${ingroup:-nobody})" test "$ingroup" = "$AGENT"
  allow "$AGENT can list $SHARE" as_agent ls "$SHARE"
  for f in $SHARE $SHARE/**/*(DN); do
    deny "$AGENT can't write ${f#$SHARE/}" as_agent test -w "$f"
    [[ -f $f ]] && (( $(mode "$f") % 10 != 0 )) && warn "${f#$SHARE/} is $(mode "$f"), use 640"
  done
else
  print "skip  no $SHARE"
fi

print "== Machine"
allow "FileVault is on" sh -c 'fdesetup status | grep -q "FileVault is On"'
allow "Firewall is on" sh -c '/usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate | grep -q enabled'
allow "Automatic security updates are on" sh -c \
  '[ "$(defaults read /Library/Preferences/com.apple.SoftwareUpdate CriticalUpdateInstall 2>/dev/null)" = 1 ]'

if lsof -nP -iTCP:22 -sTCP:LISTEN >/dev/null 2>&1; then
  ssh_users=$(dscl . -read /Groups/com.apple.access_ssh GroupMembership 2>/dev/null | cut -d' ' -f2-)
  [[ -n $ssh_users ]] && pass "Remote Login limited to: $ssh_users" \
    || fail "Remote Login is on for all users (Sharing → Remote Login → Only these users)"
  sshd -T 2>/dev/null | grep -qx 'passwordauthentication no' \
    && pass "SSH password login is off" || warn "SSH accepts passwords (§11 step 6)"
else
  pass "Remote Login is off"
fi
if lsof -nP -iTCP:5900 -sTCP:LISTEN >/dev/null 2>&1; then
  vnc_users=$(dscl . -read /Groups/com.apple.access_screensharing GroupMembership 2>/dev/null | cut -d' ' -f2-)
  [[ -n $vnc_users ]] && pass "Screen Sharing limited to: $vnc_users" \
    || fail "Screen Sharing is on for all users (Sharing → Screen Sharing → Only these users)"
else
  pass "Screen Sharing is off"
fi

print
(( fails == 0 )) && print "All checks passed." || { print "$fails check(s) failed — see docs/MAC_MINI_SETUP.md §11."; exit 1; }
