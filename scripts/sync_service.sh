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
# minutes, unless the Garmin session is gone or the database schema is
# older than the code: both need the admin (re-bootstrap, §13.4; apply the
# schema, §13.9 step 1), and retrying only risks a Garmin lockout.
#
# With --calendar it runs scripts/sync_calendar.py instead (docs/adr/0011),
# every 5 minutes from launchd/dozo-garmin.calendar.plist: same clone,
# same update step, quiet unless something happens. No retry (the next run
# is minutes away); one alert when it starts failing, one when it
# recovers, instead of one every 5 minutes.
#
# Both modes share the clone, so the git and requirements update runs
# under a lock.
#
# Everything is inside main(): zsh reads a script as it runs, and the
# reset below may rewrite this very file mid-run.

main() {
  emulate -L zsh
  setopt no_unset pipe_fail
  zmodload zsh/system

  local mode=daily
  if [[ ${1-} == --calendar ]]; then
    mode=calendar
    shift
  fi

  local base=/opt/garmin-sync
  local repo=$base/repo venv=$base/.venv stamp=$base/.requirements.sha256
  local out=$base/log/last-$mode.out warning="" lock=$base/.update.lock
  local failing=$base/state/calendar-failing

  [[ $mode == daily ]] && print -r -- "== $(date '+%F %T') start"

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

  # Daily: always alert. Calendar: alert once, then stay quiet until it
  # works again.
  fail() {
    if [[ $mode == daily ]]; then
      notify "$1"
    elif [[ ! -e $failing ]]; then
      mkdir -p ${failing:h} && : > $failing
      notify "$1 (further failures stay quiet until it recovers)"
    fi
  }

  cd $repo || { fail "dozo-garmin $mode: $repo is missing"; return 1 }

  local lockfd before=$(git rev-parse --short HEAD)
  : >> $lock
  if ! zsystem flock -t 600 -f lockfd $lock; then
    fail "dozo-garmin $mode: the checkout stayed locked for 10 minutes"
    return 1
  fi
  if git fetch --quiet origin master && git reset --quiet --hard origin/master; then
    local now=$(git rev-parse --short HEAD)
    [[ $mode == daily || $now != $before ]] && print -r -- "$(date '+%F %T') master at $now"
  else
    warning=" (git fetch failed; ran last-known-good $(git rev-parse --short HEAD))"
    print -r -- "$(date '+%F %T') WARN$warning"
  fi

  local req=$(shasum -a 256 requirements.txt | cut -d' ' -f1)
  if [[ ! -f $stamp || $(<$stamp) != $req ]]; then
    if uv pip install --quiet --python $venv -r requirements.txt; then
      print -r -- $req > $stamp
    else
      zsystem flock -u $lockfd
      fail "dozo-garmin $mode: installing requirements failed$warning"
      return 1
    fi
  fi
  zsystem flock -u $lockfd

  local rc
  local gone='MFA code|GarminConnectAuthenticationError|garmin_tokens\.json'
  # garmin_sync/db.py check_schema: the admin hasn't applied schema.sql yet.
  local behind='schema is behind the code'
  local apply='apply schema.sql, then agent_role.sql (MAC_MINI_SETUP §13.9 step 1)'

  if [[ $mode == calendar ]]; then
    $venv/bin/python scripts/sync_calendar.py "$@" 2>&1 | tee $out
    rc=${pipestatus[1]}
    (( rc == 3 )) && return 0  # another calendar run holds the lock
    if (( rc != 0 )); then
      if grep -Eq $gone $out; then
        fail "dozo-garmin calendar: the Garmin session is gone; re-bootstrap as _garminsync (MAC_MINI_SETUP §13.4)"
      elif grep -q $behind $out; then
        fail "dozo-garmin calendar: the database schema is behind the code; $apply"
      else
        fail "dozo-garmin calendar sync failed (exit $rc)$warning. Log: $base/log/calendar.log"
      fi
      return $rc
    fi
    if [[ -e $failing ]]; then
      rm -f $failing
      notify "dozo-garmin calendar sync works again$warning"
    fi
    return 0
  fi

  $venv/bin/python scripts/daily_sync.py "$@" 2>&1 | tee $out
  rc=${pipestatus[1]}
  if (( rc != 0 )); then
    if grep -Eq $gone $out; then
      notify "dozo-garmin sync: the Garmin session is gone; re-bootstrap as _garminsync (MAC_MINI_SETUP §13.4)$warning"
      return $rc
    fi
    if grep -q $behind $out; then
      notify "dozo-garmin sync: the database schema is behind the code; $apply, then sudo launchctl kickstart system/dozo-garmin.sync"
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

  [[ -z $warning ]] || notify "dozo-garmin sync ok$warning"
  print -r -- "== $(date '+%F %T') done"
}

main "$@"
