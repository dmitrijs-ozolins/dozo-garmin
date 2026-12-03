-- Database and roles for the dozo-garmin Postgres (docs/adr/0009).
-- Run once as the superuser, from the admin's own checkout
-- (docs/MAC_MINI_SETUP.md §12):
--
--   sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d postgres \
--     -v ON_ERROR_STOP=1 -f - < postgres/roles.sql
--
-- The password is set afterwards with psql's \password, so it never appears
-- in this file, in shell history or in `ps`.
--
--   garmin_owner   owns the database and the tables. NOLOGIN: schema changes
--                  run as the superuser with SET ROLE garmin_owner.
--   garmin_app     the sync (_garminsync's .env, docs/adr/0010). SELECT,
--                  INSERT, UPDATE only: no DELETE, TRUNCATE or DDL, so a
--                  buggy sync can overwrite rows but not wipe tables.
--
-- The agent's own role, garmin_agent, is in agent_role.sql: it grants on
-- specific tables, so it runs after garmin_sync/schema.sql.

CREATE ROLE garmin_owner NOLOGIN;
CREATE ROLE garmin_app LOGIN;

CREATE DATABASE garmin OWNER garmin_owner;
REVOKE ALL ON DATABASE garmin FROM PUBLIC;
GRANT CONNECT ON DATABASE garmin TO garmin_app;

\connect garmin

ALTER SCHEMA public OWNER TO garmin_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO garmin_app;

-- Applies to every table/sequence garmin_owner creates from now on, so
-- adding a table to garmin_sync/schema.sql needs no extra GRANT.
ALTER DEFAULT PRIVILEGES FOR ROLE garmin_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE ON TABLES TO garmin_app;
ALTER DEFAULT PRIVILEGES FOR ROLE garmin_owner IN SCHEMA public
    GRANT USAGE ON SEQUENCES TO garmin_app;
