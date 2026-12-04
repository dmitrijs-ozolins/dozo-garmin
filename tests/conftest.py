"""Run the tests from the repo root: `pip install -r requirements-dev.txt`,
then `python -m pytest`."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
