#!/usr/bin/env python3
"""Phase 0 — one-time interactive Garmin login (docs/PLAN.md).

Run it interactively, never unattended: logs in with your Garmin
credentials, handles MFA if enabled, and writes a small session-token
file. Automation resumes from that file (ADR 0004).

On the Mac mini it runs as the sync service user `_garminsync`
(docs/MAC_MINI_SETUP.md §13.4), whose token stays in its own home and is
the only copy the automation uses (ADR 0010, 0013). Anywhere else it's
for local test runs of the scripts.

Usage:
    python scripts/bootstrap_auth.py
"""

from __future__ import annotations

import os
import pwd
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_sync.auth import DEFAULT_TOKENSTORE, login_interactive

# The Mac mini sync service user (docs/adr/0010).
SERVICE_USER = "_garminsync"


def main() -> None:
    DEFAULT_TOKENSTORE.parent.mkdir(parents=True, exist_ok=True)
    garmin = login_interactive(str(DEFAULT_TOKENSTORE))

    print(f"\nLogged in as {garmin.full_name or garmin.display_name}.")
    print(f"Session tokens saved to: {DEFAULT_TOKENSTORE}\n")

    if pwd.getpwuid(os.geteuid()).pw_name == SERVICE_USER:
        print("This is the Mac mini sync service's own session. Keep it here:")
        print("don't copy it anywhere else (docs/MAC_MINI_SETUP.md §13.4,")
        print("ADR 0010/0013). Next: §13.5.")
        return

    print("For local test runs, set GARMIN_TOKENS in .env to this path.")
    print("Never copy the file to a GitHub secret or another machine: the")
    print("scheduled sync uses the Mac mini service's own session (ADR 0013).")


if __name__ == "__main__":
    main()
