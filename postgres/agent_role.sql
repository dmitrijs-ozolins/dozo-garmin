-- dozo_agent: dozo.agent01's database role (docs/adr/0010).
-- Run as the superuser, after garmin_sync/schema.sql, from the admin's own
-- checkout (docs/MAC_MINI_SETUP.md §12.6). Safe to rerun.
--
--   sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d garmin \
--     -v ON_ERROR_STOP=1 -f - < postgres/agent_role.sql
--
-- The agent is untrusted (MAC_MINI_SETUP §11). It reads everything, for
-- analysis, but writes only what plan_cli.py writes: planned workouts,
-- injury notes and fetch requests. On planned_workouts it may set a day's
-- workout and cancel it, but not the status or Garmin IDs: those belong to
-- the sync service (docs/adr/0011), so the agent can't fake a sync. Synced
-- data (activities, laps, wellness_daily, signals, sync_log) is written
-- only by the sync service as garmin_sync. No DELETE, TRUNCATE or DDL
-- anywhere.
-- The password is set with psql's \password.

SELECT 'CREATE ROLE dozo_agent LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dozo_agent')
\gexec

GRANT CONNECT ON DATABASE garmin TO dozo_agent;
GRANT USAGE ON SCHEMA public TO dozo_agent;

GRANT SELECT ON ALL TABLES IN SCHEMA public TO dozo_agent;
GRANT INSERT, UPDATE ON injury_log TO dozo_agent;
-- Column grants only. The REVOKE drops the table-wide grant older
-- versions of this file gave; the trigger in schema.sql sets the rest.
REVOKE INSERT, UPDATE ON planned_workouts FROM dozo_agent;
GRANT INSERT (day, workout_type, description, spec, cancelled),
      UPDATE (day, workout_type, description, spec, cancelled)
    ON planned_workouts TO dozo_agent;
-- Fetch-now requests: insert only, and only the note (issue #53).
GRANT INSERT (note) ON sync_requests TO dozo_agent;
GRANT USAGE ON SEQUENCE planned_workouts_id_seq, injury_log_id_seq, sync_requests_id_seq TO dozo_agent;

-- Tables added to schema.sql later are readable without a rerun; write
-- access to a new table needs an explicit GRANT above.
ALTER DEFAULT PRIVILEGES FOR ROLE db_owner IN SCHEMA public
    GRANT SELECT ON TABLES TO dozo_agent;
