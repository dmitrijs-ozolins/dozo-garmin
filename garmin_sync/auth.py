"""Garmin Connect auth (see docs/PLAN.md, Phase 0 and the CAPTCHA/anti-bot note).

`garminconnect` (>=0.3) ships its own token store: a single small JSON
blob (refresh-token pair), loadable from a file path or a JSON string.

Two entry points:
  * `login_interactive` — Phase 0 bootstrap and any local run. Prompts for
    credentials/MFA the first time, then reuses the cached token file.
  * `login_from_env` — automation (ADR 0004). Resumes from GARMIN_TOKENS:
    on the Mac mini, the path of the sync service's token file, which
    garminconnect rewrites when Garmin rotates the refresh token (ADR
    0010, 0013). Never falls back to a username/password login: nobody is
    there to answer MFA, and repeated logins risk Garmin's CAPTCHA wall.
"""

from __future__ import annotations

import getpass
import os
from pathlib import Path
from typing import Callable

from garminconnect import Garmin

# Outside the repo on purpose — never something that could get committed.
DEFAULT_TOKENSTORE = Path.home() / ".dozo-garmin" / "garmin_tokens.json"


def _prompt_mfa() -> str:
    return input("Enter the MFA code Garmin just sent you: ").strip()


def login_interactive(
    tokenstore: str = str(DEFAULT_TOKENSTORE),
    email: str | None = None,
    password: str | None = None,
) -> Garmin:
    """Local, interactive login. Reuses a cached, still-valid token at
    `tokenstore`; otherwise prompts for credentials + MFA and writes fresh
    tokens there. Never use this unattended.
    """
    email = email or os.environ.get("GARMIN_EMAIL") or input("Garmin email: ").strip()
    password = password or os.environ.get("GARMIN_PASSWORD") or getpass.getpass("Garmin password: ")

    garmin = Garmin(email, password, prompt_mfa=_prompt_mfa)
    garmin.login(tokenstore=tokenstore)
    return garmin


def login_from_env(env_var: str = "GARMIN_TOKENS") -> Garmin:
    """Non-interactive login: resumes from the token file path (or token
    JSON) in `env_var`. Deliberately does not fall back to a credential
    login — see the module docstring.
    """
    tokenstore = os.environ.get(env_var)
    if not tokenstore:
        raise RuntimeError(
            f"${env_var} is not set. Run `python scripts/bootstrap_auth.py` "
            "and point it at the token file (MAC_MINI_SETUP §13.4)."
        )

    def _no_mfa_unattended() -> str:
        raise RuntimeError(
            "Garmin is asking for an MFA code, which means the cached "
            "session has expired or been revoked. This can't be answered "
            "unattended — re-run `python scripts/bootstrap_auth.py` as the "
            "token's owner (MAC_MINI_SETUP §13.4)."
        )

    garmin = Garmin(prompt_mfa=_no_mfa_unattended)
    garmin.login(tokenstore=tokenstore)
    return garmin


class LoginFailed(RuntimeError):
    """Garmin login failed. The run stops; nothing is charged to a row."""


def lazy_login(login: Callable[[], Garmin]) -> Callable[[], Garmin]:
    """Wrap `login` so it runs at most once, on first use.

    The 5-minute calendar job calls Garmin only when there's work, and the
    calendar sync and the fetch requests share one session. Any failure
    becomes LoginFailed, so callers can tell it from a failure on one item.
    """
    garmin: Garmin | None = None

    def get() -> Garmin:
        nonlocal garmin
        if garmin is None:
            try:
                garmin = login()
            except LoginFailed:
                raise
            except Exception as e:
                raise LoginFailed(f"Garmin login failed: {e}") from e
        return garmin

    return get
