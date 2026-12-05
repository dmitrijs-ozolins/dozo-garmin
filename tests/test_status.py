"""Tests for the schema version guard (garmin_sync/db.py) and `plan_cli.py
status` (garmin_sync/status.py), issue #58. The ones marked db need
TEST_DATABASE_URL: see conftest.py.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import pytest

from garmin_sync import db, status

NOON = dt.datetime(2026, 12, 5, 12, 0)
NIGHT = dt.datetime(2026, 12, 5, 23, 30)


def test_schema_sql_writes_the_version_the_code_needs():
    sql = (Path(__file__).resolve().parent.parent / "garmin_sync" / "schema.sql").read_text()
    assert re.findall(r"INSERT INTO schema_version \(version\) VALUES \((\d+)\)", sql) == [str(db.SCHEMA_VERSION)]


@pytest.fixture
def old_schema(admin):
    admin.execute("UPDATE schema_version SET version = version - 1")
    yield
    admin.execute("UPDATE schema_version SET version = version + 1")


@pytest.mark.db
def test_check_schema_passes_when_applied(service):
    db.check_schema(service)


@pytest.mark.db
def test_check_schema_refuses_an_older_database(service, old_schema):
    with pytest.raises(db.SchemaOutdated, match="schema is behind the code"):
        db.check_schema(service)


@pytest.mark.db
def test_service_cannot_change_the_version(service):
    import psycopg
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        service.execute("UPDATE schema_version SET version = 99")


def lines(conn, now=NOON):
    return {c.text.split(":")[0]: c for c in status.report(conn, now)}


@pytest.mark.db
def test_empty_database_warns(agent):
    got = lines(agent)
    assert got["Database"].ok and "connected as dozo_agent" in got["Database"].text
    assert got["Agent grants"].ok
    assert not got["Daily sync"].ok and not got["Activity checks"].ok and not got["Latest activity"].ok
    assert got["Fetch requests"].ok and got["Calendar pushes"].ok


@pytest.mark.db
def test_everything_current(admin, agent):
    admin.execute("INSERT INTO sync_log (kind, status) VALUES ('daily', 'ok'), ('poll', 'ok')")
    admin.execute("INSERT INTO activities (activity_id, start_time_local, activity_type, name)"
                  " VALUES (1, '2026-12-05 12:30', 'running', 'Easy run')")
    checks = status.report(agent, NOON)
    assert all(c.ok for c in checks), [c.line() for c in checks if not c.ok]
    assert "Easy run" in lines(agent)["Latest activity"].text


@pytest.mark.db
def test_stale_and_stuck_things_warn(admin, agent):
    admin.execute("INSERT INTO sync_log (kind, status, run_at) VALUES"
                  " ('daily', 'ok', now() - interval '27 hours'), ('poll', 'ok', now() - interval '40 minutes')")
    admin.execute("INSERT INTO sync_requests (note, requested_at) VALUES ('x', now() - interval '20 minutes')")
    agent.execute("INSERT INTO planned_workouts (day, workout_type, description, spec) VALUES"
                  " (current_date + 1, 'running', 'Easy', '{\"sport\": \"running\"}')")
    admin.execute("UPDATE planned_workouts SET updated_at = now() - interval '20 minutes'")
    got = lines(agent)
    assert not got["Daily sync"].ok and "more than a day ago" in got["Daily sync"].text
    assert not got["Activity checks"].ok and "may be stopped" in got["Activity checks"].text
    assert not got["Fetch requests"].ok
    assert not got["Calendar pushes"].ok and "pending over 15 min" in got["Calendar pushes"].text
    assert lines(agent, NIGHT)["Activity checks"].ok  # no checks expected at night


@pytest.mark.db
def test_older_schema_warns(agent, old_schema):
    got = lines(agent)
    assert not got["Database"].ok and "schema.sql" in got["Database"].text
