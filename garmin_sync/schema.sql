-- Schema for the Garmin sync database (see garmin_sync/db.py).
--
-- Applied by the admin as the schema owner, never by the sync itself: the
-- sync's role (garmin_sync) can't create tables (docs/adr/0009). On the Mac
-- mini (docs/MAC_MINI_SETUP.md §12):
--
--   sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d garmin \
--     -v ON_ERROR_STOP=1 -c "SET ROLE db_owner" -f - < garmin_sync/schema.sql
--
-- (stdin, because _garminpg can't read the admin's home folder).
--
-- Idempotent (IF NOT EXISTS), so it is safe to re-run after adding a table.

CREATE TABLE IF NOT EXISTS activities (
    activity_id BIGINT PRIMARY KEY,
    start_time_local TIMESTAMPTZ NOT NULL,
    activity_type TEXT,
    name TEXT,
    duration_s DOUBLE PRECISION,
    distance_m DOUBLE PRECISION,
    calories DOUBLE PRECISION,
    avg_hr INTEGER,
    max_hr INTEGER,
    avg_speed_mps DOUBLE PRECISION,
    elevation_gain_m DOUBLE PRECISION,
    training_effect_aerobic DOUBLE PRECISION,
    training_effect_anaerobic DOUBLE PRECISION,
    raw JSONB,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS laps (
    activity_id BIGINT NOT NULL REFERENCES activities(activity_id) ON DELETE CASCADE,
    lap_index INTEGER NOT NULL,
    start_time_local TIMESTAMPTZ,
    duration_s DOUBLE PRECISION,
    distance_m DOUBLE PRECISION,
    avg_hr INTEGER,
    max_hr INTEGER,
    avg_speed_mps DOUBLE PRECISION,
    raw JSONB,
    PRIMARY KEY (activity_id, lap_index)
);

CREATE TABLE IF NOT EXISTS wellness_daily (
    day DATE PRIMARY KEY,
    sleep_score INTEGER,
    sleep_duration_s DOUBLE PRECISION,
    deep_sleep_s DOUBLE PRECISION,
    light_sleep_s DOUBLE PRECISION,
    rem_sleep_s DOUBLE PRECISION,
    awake_s DOUBLE PRECISION,
    resting_hr INTEGER,
    hrv_last_night_avg DOUBLE PRECISION,
    hrv_status TEXT,
    body_battery_high INTEGER,
    body_battery_low INTEGER,
    stress_avg INTEGER,
    training_readiness INTEGER,
    training_status TEXT,
    raw JSONB,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS signals (
    id BIGSERIAL PRIMARY KEY,
    day DATE NOT NULL,
    signal_type TEXT NOT NULL,  -- missed_workout | low_sleep | rhr_spike | manual_injury
    severity TEXT,
    detail TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Planned workouts and injury flags. docs/PLAN.md originally sketched these as
-- YAML files in the repo, but this repo is public — personal training-plan
-- and injury details stay out of git entirely and live here instead. Manage
-- them with scripts/plan_cli.py.
CREATE TABLE IF NOT EXISTS planned_workouts (
    id BIGSERIAL PRIMARY KEY,
    day DATE NOT NULL,
    workout_type TEXT,
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS injury_log (
    id BIGSERIAL PRIMARY KEY,
    day DATE NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',  -- active | resolved
    severity TEXT,
    note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS sync_log (
    id BIGSERIAL PRIMARY KEY,
    run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind TEXT NOT NULL,  -- daily, calendar, fetch, poll, backfill
    range_start DATE,
    range_end DATE,
    activities_fetched INTEGER,
    status TEXT,
    detail TEXT
);

-- Direct workout adjustments (docs/adr/0011). The agent writes a day's
-- workout as JSON (spec, schemas/workout.schema.json) or cancels it; the
-- sync service (scripts/sync_calendar.py) validates each pending row,
-- pushes it to Garmin and records the outcome.
--
-- Who writes what is enforced here, not by convention:
--   * the agent (dozo_agent) has column grants on day, workout_type,
--     description, spec and cancelled only (postgres/agent_role.sql);
--   * the trigger below bumps `revision` and sets status 'pending' when
--     any of those change, so the agent can't fake a sync;
--   * only garmin_sync writes status, the Garmin IDs and the timestamps.
-- Rows without a spec are notes only (status NULL); the service ignores
-- them unless it put a workout on Garmin for them earlier.
ALTER TABLE planned_workouts
    ADD COLUMN IF NOT EXISTS spec JSONB,
    ADD COLUMN IF NOT EXISTS cancelled BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS revision INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS status TEXT
        CHECK (status IN ('pending', 'synced', 'rejected', 'error', 'cancelled', 'imported')),
    ADD COLUMN IF NOT EXISTS status_detail TEXT,
    ADD COLUMN IF NOT EXISTS attempts INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS synced_revision INTEGER,
    ADD COLUMN IF NOT EXISTS garmin_workout_id BIGINT,
    ADD COLUMN IF NOT EXISTS garmin_schedule_id BIGINT,
    ADD COLUMN IF NOT EXISTS garmin_day DATE,
    ADD COLUMN IF NOT EXISTS garmin_sport TEXT,
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS synced_at TIMESTAMPTZ,
    -- Imported history (issue #53, scripts/backfill.py): the Garmin
    -- calendar item it came from, and Garmin's raw JSON.
    ADD COLUMN IF NOT EXISTS garmin_import_key TEXT,
    ADD COLUMN IF NOT EXISTS imported_raw JSONB;

-- Installs from before 'imported' existed: widen the status check.
ALTER TABLE planned_workouts DROP CONSTRAINT IF EXISTS planned_workouts_status_check;
ALTER TABLE planned_workouts ADD CONSTRAINT planned_workouts_status_check
    CHECK (status IN ('pending', 'synced', 'rejected', 'error', 'cancelled', 'imported'));

CREATE UNIQUE INDEX IF NOT EXISTS planned_workouts_import_key
    ON planned_workouts (garmin_import_key) WHERE garmin_import_key IS NOT NULL;

-- Imported rows are history: they keep status 'imported', so the service
-- never pushes them, and only garmin_sync (the import) may change them.
CREATE OR REPLACE FUNCTION planned_workouts_track_changes() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' AND NEW.status = 'imported' THEN
        NEW.revision := 1;
        NEW.updated_at := now();
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.status = 'imported' THEN
        IF NOT pg_has_role(current_user, 'garmin_sync', 'MEMBER') THEN
            RAISE EXCEPTION 'planned_workouts #% is imported history and read-only', OLD.id
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        NEW.status := 'imported';
        NEW.updated_at := now();
        RETURN NEW;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF (NEW.day, NEW.workout_type, NEW.description, NEW.spec, NEW.cancelled)
           IS NOT DISTINCT FROM
           (OLD.day, OLD.workout_type, OLD.description, OLD.spec, OLD.cancelled) THEN
            RETURN NEW;  -- the service recording an outcome
        END IF;
        NEW.revision := OLD.revision + 1;
    ELSE
        NEW.revision := 1;
    END IF;
    NEW.updated_at := now();
    NEW.attempts := 0;
    NEW.status_detail := NULL;
    NEW.status := CASE
        WHEN NEW.spec IS NULL AND NEW.garmin_workout_id IS NULL
             AND NOT (TG_OP = 'UPDATE' AND OLD.status IS NOT NULL) THEN NULL
        ELSE 'pending'
    END;
    RETURN NEW;
END
$$;

CREATE OR REPLACE TRIGGER planned_workouts_track_changes
    BEFORE INSERT OR UPDATE ON planned_workouts
    FOR EACH ROW EXECUTE FUNCTION planned_workouts_track_changes();

-- Fetch-now requests (docs/adr/0011 "check now", issue #53). The agent
-- inserts a row (it may set only `note`); the calendar job, every 5
-- minutes, fetches today's and yesterday's activities once for all
-- pending rows, at most every 10 minutes, and records the outcome. The
-- .NET API's POST /sync (docs/adr/0012) will insert the same rows.
CREATE TABLE IF NOT EXISTS sync_requests (
    id BIGSERIAL PRIMARY KEY,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    note TEXT CHECK (length(note) <= 200),
    handled_at TIMESTAMPTZ,
    status TEXT CHECK (status IN ('done', 'error')),
    detail TEXT
);

-- Plan versus execution (issue #53): planned workouts and activities side
-- by side, per day and sport. outcome: done, missed (a past plan with no
-- activity), upcoming (today or later, not done yet) or unplanned (an
-- activity without a plan). Plain notes
-- and cancelled or never-pushed rows (rejected, error) are left out.
CREATE OR REPLACE VIEW plan_vs_actual AS
WITH planned AS (
    SELECT id, day, status, description AS name, spec,
           COALESCE(spec->>'sport', workout_type) AS sport
    FROM planned_workouts
    WHERE NOT cancelled AND status IN ('synced', 'pending', 'imported')
), done AS (
    SELECT activity_id, start_time_local::date AS day, activity_type, name,
           duration_s, distance_m, avg_hr, max_hr, avg_speed_mps,
           CASE
               WHEN activity_type LIKE '%running%' THEN 'running'
               WHEN activity_type LIKE '%cycling%' OR activity_type LIKE '%biking%'
                    OR activity_type = 'virtual_ride' THEN 'cycling'
               ELSE activity_type
           END AS sport
    FROM activities
)
SELECT COALESCE(p.day, d.day) AS day,
       COALESCE(p.sport, d.sport) AS sport,
       p.id AS planned_id, p.status AS planned_status, p.name AS planned_name, p.spec,
       d.activity_id, d.activity_type, d.name AS activity_name, d.duration_s,
       d.distance_m, d.avg_hr, d.max_hr, d.avg_speed_mps,
       CASE
           WHEN p.id IS NULL THEN 'unplanned'
           WHEN d.activity_id IS NULL AND p.day >= current_date THEN 'upcoming'
           WHEN d.activity_id IS NULL THEN 'missed'
           ELSE 'done'
       END AS outcome
FROM planned p
FULL JOIN done d ON d.day = p.day AND d.sport = p.sport;

-- Schema version (issue #58). The service checks it on every run
-- (garmin_sync/db.py check_schema) and stops with one alert while the
-- database is older than its code. Bump the number here and SCHEMA_VERSION
-- in db.py together, whenever the code starts relying on a change above.
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
REVOKE INSERT, UPDATE ON schema_version FROM garmin_sync;
DELETE FROM schema_version;
INSERT INTO schema_version (version) VALUES (1);
