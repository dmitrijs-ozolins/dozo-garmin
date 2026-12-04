"""Run the tests from the repo root: `pip install -r requirements-dev.txt`,
then `python -m pytest`.

Tests marked `db` need a throwaway Postgres set up like the mini's
(postgres/roles.sql, garmin_sync/schema.sql as db_owner,
postgres/agent_role.sql) that lets garmin_sync and dozo_agent log in from
loopback without a password, and TEST_DATABASE_URL set to a superuser URL
for its `garmin` database, e.g. postgresql://postgres@127.0.0.1:55432/garmin.
They are skipped otherwise. Never point it at the real database: the
fixtures truncate tables.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ADMIN_URL = os.environ.get("TEST_DATABASE_URL")


def pytest_configure(config):
    config.addinivalue_line("markers", "db: needs TEST_DATABASE_URL (a scratch Postgres)")


def pytest_collection_modifyitems(config, items):
    if ADMIN_URL:
        return
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL not set")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)


def url_as(user: str) -> str:
    parts = urlsplit(ADMIN_URL)
    host = parts.netloc.split("@")[-1]
    return urlunsplit(parts._replace(netloc=f"{user}@{host}"))


@pytest.fixture
def admin():
    with psycopg.connect(ADMIN_URL, row_factory=dict_row, autocommit=True) as conn:
        conn.execute("TRUNCATE planned_workouts, sync_requests, laps, activities, sync_log RESTART IDENTITY")
        yield conn


@pytest.fixture
def agent(admin):
    with psycopg.connect(url_as("dozo_agent"), row_factory=dict_row, autocommit=True) as conn:
        yield conn


@pytest.fixture
def service(admin):
    with psycopg.connect(url_as("garmin_sync"), row_factory=dict_row) as conn:
        yield conn
