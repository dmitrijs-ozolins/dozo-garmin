#!/bin/zsh
# Daily sync as the hidden service user _garminsync (docs/adr/0010,
# docs/MAC_MINI_SETUP.md §13). Started by launchd/dozo-garmin.sync.plist.
#
# Each run first resets the service's own clone to origin/master, so code
# reaches the service (and the Garmin token) only through a merged PR —
# never from the agent's checkout. If the fetch fails, the last-known-good
# checkout runs and the alert says so. requirements.txt is reinstalled only
# when it changed. Then it loads the service's .env, which lives outside
# the clone, and runs scripts/daily_sync.py. Extra arguments are passed on
# (e.g. --date 2026-12-01).
#
# A failed run sends a Telegram alert. A failure is retried once after 15
# minutes, unless the Garmin session is gone: that needs the admin to
# re-bootstrap (§13.4), and retrying only risks a Garmin lockout.
#
# Everything is inside main(): zsh reads a script as it runs, and the
# reset below may rewrite this very file mid-run.

main() {
  emulate -L zsh
  setopt no_unset pipe_fail

  local base=/opt/garmin-sync
  local repo=$base/repo venv=$base/.venv stamp=$base/.requirements.sha256
  local out=$base/log/last-run.out warning=""

  print -r -- "== $(date '+%F %T') start"

  # Telegram vars come from here, so load it before anything can fail.
  [[ -r $base/.env ]] || { print -r -- "ERROR $base/.env is missing"; return 1 }
  set -a
  source $base/.env
  set +a

  notify() {
    $venv/bin/python -I -c '
import sys
sys.path.insert(0, "/opt/garmin-sync/repo")
from garmin_sync.notify import send_telegram_message
send_telegram_message(sys.argv[1])' "$1" || print -r -- "WARN Telegram alert failed"
  }

  cd $repo || { notify "dozo-garmin sync: $repo is missing"; return 1 }
  if git fetch --quiet origin master && git reset --quiet --hard origin/master; then
    print -r -- "master at $(git rev-parse --short HEAD)"
  else
    warning=" (git fetch failed; ran last-known-good $(git rev-parse --short HEAD))"
    print -r -- "WARN$warning"
  fi

  local req=$(shasum -a 256 requirements.txt | cut -d' ' -f1)
  if [[ ! -f $stamp || $(<$stamp) != $req ]]; then
    if uv pip install --quiet --python $venv -r requirements.txt; then
      print -r -- $req > $stamp
    else
      notify "dozo-garmin sync: installing requirements failed$warning"
      return 1
    fi
  fi

  local rc
  $venv/bin/python scripts/daily_sync.py "$@" 2>&1 | tee $out
  rc=${pipestatus[1]}
  if (( rc != 0 )); then
    if grep -Eq 'MFA code|GarminConnectAuthenticationError|garmin_tokens\.json' $out; then
      notify "dozo-garmin sync: the Garmin session is gone; re-bootstrap as _garminsync (MAC_MINI_SETUP §13.4)$warning"
      return $rc
    fi
    print -r -- "retrying in 15 minutes"
    sleep 900
    $venv/bin/python scripts/daily_sync.py "$@" 2>&1 | tee $out
    rc=${pipestatus[1]}
  fi
  if (( rc != 0 )); then
    notify "dozo-garmin sync failed (exit $rc)$warning. Log: /opt/garmin-sync/log/sync.log"
    return $rc
  fi

  # The calendar sync joins here once scripts/sync_calendar.py exists
  # (docs/AUTOMATION_PLAN.md step 2).

  [[ -z $warning ]] || notify "dozo-garmin sync ok$warning"
  print -r -- "== $(date '+%F %T') done"
}

main "$@"
