#!/bin/zsh
# Daily sync as the hidden service user _garminsync (docs/adr/0010,
# docs/MAC_MINI_SETUP.md §13). Started by launchd/dozo-garmin.sync.plist.
#
# Each run first resets the service's own clone to origin/master, so code
# reaches the service (and the Garmin token) only through a merged PR —
# never from the agent's checkout. requirements.txt is reinstalled only
# when it changed. Then it loads the service's .env, which lives outside
# the clone, and runs scripts/daily_sync.py. Extra arguments are passed on
# (e.g. --date 2026-12-01).
#
# Everything is inside main(): zsh reads a script as it runs, and the
# reset below may rewrite this very file mid-run.

main() {
  emulate -L zsh
  setopt err_exit no_unset pipe_fail

  local base=/opt/garmin-sync
  local repo=$base/repo venv=$base/.venv stamp=$base/.requirements.sha256

  cd $repo
  git fetch --quiet origin master
  git reset --quiet --hard origin/master
  print -r -- "$(date '+%F %T') master at $(git rev-parse --short HEAD)"

  local req=$(shasum -a 256 requirements.txt | cut -d' ' -f1)
  if [[ ! -f $stamp || $(<$stamp) != $req ]]; then
    uv pip install --quiet --python $venv -r requirements.txt
    print -r -- $req > $stamp
  fi

  set -a
  source $base/.env
  set +a

  $venv/bin/python scripts/daily_sync.py "$@"
}

main "$@"
