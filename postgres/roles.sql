-- Database and roles for the dozo-garmin Postgres (docs/adr/0009).
-- Run once as the superuser, from the admin's own checkout
-- (docs/MAC_MINI_SETUP.md §12):
--
--   sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d postgres \
--     -v ON_ERROR_STOP=1 -f - < postgres/roles.sql
--
-- Passwords are set afterwards with psql's \password, so they never appear
-- in this file, in shell history or in `ps`.
--
--   garmin_owner   owns the database and the tables. NOLOGIN: schema changes
--                  run as the superuser with SET ROLE garmin_owner.
--   garmin_app     the sync and plan_cli.py (dozo.agent01's .env). SELECT,
--                  INSERT, UPDATE only: no DELETE, TRUNCATE or DDL, so a
--                  confused agent can overwrite rows but not wipe tables.
--   garmin_backup  the admin's nightly pg_dump. Read-only.

CREATE ROLE garmin_owner NOLOGIN;
CREATE ROLE garmin_app LOGIN;
CREATE ROLE garmin_backup LOGIN;
GRANT pg_read_all_data TO garmin_backup;

CREATE DATABASE garmin OWNER garmin_owner;
REVOKE ALL ON DATABASE garmin FROM PUBLIC;
GRANT CONNECT ON DATABASE garmin TO garmin_app, garmin_backup;

\connect garmin

ALTER SCHEMA public OWNER TO garmin_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO garmin_app, garmin_backup;

-- Applies to every table/sequence garmin_owner creates from now on, so
-- adding a table to garmin_sync/schema.sql needs no extra GRANT.
ALTER DEFAULT PRIVILEGES FOR ROLE garmin_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE ON TABLES TO garmin_app;
ALTER DEFAULT PRIVILEGES FOR ROLE garmin_owner IN SCHEMA public
    GRANT USAGE ON SEQUENCES TO garmin_app;
