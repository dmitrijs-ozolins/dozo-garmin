-- Schema for the Garmin sync database (see garmin_sync/db.py).
--
-- Applied by the admin as the schema owner, never by the sync itself: the
-- sync's role (garmin_app) can't create tables (docs/adr/0009). On the Mac
-- mini (docs/MAC_MINI_SETUP.md §12):
--
--   sudo -u _garminpg "$PG/psql" -h /opt/garmin-pg/run -d garmin \
--     -v ON_ERROR_STOP=1 -c "SET ROLE garmin_owner" -f - < garmin_sync/schema.sql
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
    kind TEXT NOT NULL,  -- e.g. 'daily'
    range_start DATE,
    range_end DATE,
    activities_fetched INTEGER,
    status TEXT,
    detail TEXT
);
