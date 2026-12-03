-- dozo_agent: dozo.agent01's database role (docs/adr/0010).
-- Run as the superuser, after garmin_sync/schema.sql, from the admin's own
-- checkout (docs/MAC_MINI_SETUP.md §12.6). Safe to rerun.
--
--   sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d garmin \
--     -v ON_ERROR_STOP=1 -f - < postgres/agent_role.sql
--
-- The agent is untrusted (MAC_MINI_SETUP §11). It reads everything, for
-- analysis, but writes only what plan_cli.py writes: planned workouts and
-- injury notes. Synced data (activities, laps, wellness_daily, signals,
-- sync_log) is written only by the sync service as garmin_sync. No DELETE,
-- TRUNCATE or DDL anywhere. The password is set with psql's \password.

SELECT 'CREATE ROLE dozo_agent LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dozo_agent')
\gexec

GRANT CONNECT ON DATABASE garmin TO dozo_agent;
GRANT USAGE ON SCHEMA public TO dozo_agent;

GRANT SELECT ON ALL TABLES IN SCHEMA public TO dozo_agent;
GRANT INSERT, UPDATE ON planned_workouts, injury_log TO dozo_agent;
GRANT USAGE ON SEQUENCE planned_workouts_id_seq, injury_log_id_seq TO dozo_agent;

-- Tables added to schema.sql later are readable without a rerun; write
-- access to a new table needs an explicit GRANT above.
ALTER DEFAULT PRIVILEGES FOR ROLE db_owner IN SCHEMA public
    GRANT SELECT ON TABLES TO dozo_agent;
