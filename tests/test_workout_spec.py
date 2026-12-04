"""Tests for garmin_sync/workout_spec.py: the validation is what bounds
what the agent can put on the calendar (docs/adr/0011)."""

from __future__ import annotations

import copy
import datetime as dt

import pytest

from garmin_sync import workout_spec
from garmin_sync.workout_spec import SpecError, build, estimated_seconds, validate

TODAY = dt.date(2026, 12, 4)

TREADMILL = {
    "sport": "running",
    "name": "6x1000m @15.0 (treadmill)",
    "treadmill": True,
    "steps": [
        {"type": "warmup", "time_s": 1200, "hr": [120, 140], "note": "10.4 km/h"},
        {"repeat": 6, "steps": [
            {"type": "interval", "time_s": 240, "note": "15.0 km/h"},
            {"type": "recovery", "time_s": 155, "note": "11.6 km/h"},
        ]},
        {"type": "cooldown", "time_s": 600, "note": "10.4 km/h"},
    ],
}

OUTDOOR = {
    "sport": "running",
    "name": "8x500m",
    "description": "Even splits",
    "steps": [
        {"type": "warmup", "distance_m": 4000},
        {"repeat": 8, "steps": [
            {"type": "interval", "distance_m": 500, "pace_s_per_km": [252, 260]},
            {"type": "recovery", "lap_button": True},
        ]},
        {"type": "cooldown", "distance_m": 2000},
    ],
}

BIKE = {
    "sport": "cycling",
    "name": "Bike easy",
    "steps": [{"type": "interval", "time_s": 3600, "power_w": [130, 160]}],
}


def with_change(spec: dict, path: list, value) -> dict:
    spec = copy.deepcopy(spec)
    target = spec
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return spec


@pytest.mark.parametrize("spec", [TREADMILL, OUTDOOR, BIKE])
def test_valid_specs_pass(spec):
    validate(spec, TODAY, TODAY)


@pytest.mark.parametrize("day, ok", [
    (TODAY - dt.timedelta(days=1), True),
    (TODAY + dt.timedelta(days=7), True),
    (TODAY - dt.timedelta(days=2), False),
    (TODAY + dt.timedelta(days=8), False),
])
def test_date_window(day, ok):
    if ok:
        validate(BIKE, day, TODAY)
    else:
        with pytest.raises(SpecError, match="outside"):
            validate(BIKE, day, TODAY)


@pytest.mark.parametrize("spec, message", [
    ({"sport": "swimming", "name": "x", "steps": [{"type": "interval", "time_s": 600}]}, "sport"),
    (with_change(BIKE, ["extra"], 1), "Additional properties"),
    (with_change(BIKE, ["steps", 0], {"type": "interval"}), "steps/0"),
    (with_change(BIKE, ["steps", 0], {"type": "interval", "time_s": 600, "distance_m": 1000}), "steps/0"),
    (with_change(BIKE, ["steps", 0, "hr"], [120, 140]), "steps/0"),  # two targets
    (with_change(BIKE, ["steps", 0, "power_w"], [130, 900]), "steps/0"),
    (with_change(OUTDOOR, ["steps", 1, "repeat"], 31), "steps/1"),
    (with_change(BIKE, ["name"], "x" * 81), "name"),
])
def test_schema_rejects(spec, message):
    with pytest.raises(SpecError, match=message):
        validate(spec)


@pytest.mark.parametrize("spec, message", [
    (with_change(BIKE, ["steps", 0, "power_w"], [160, 130]), "must not exceed"),
    (with_change(OUTDOOR, ["steps", 1, "steps", 0, "pace_s_per_km"], [260, 252]), "must not exceed"),
    (with_change(BIKE, ["steps", 0], {"type": "interval", "time_s": 600, "pace_s_per_km": [250, 260]}),
     "running only"),
    (with_change(OUTDOOR, ["steps", 0, "power_w"], [200, 250]), "cycling only"),
    (with_change(TREADMILL, ["steps", 0], {"type": "warmup", "distance_m": 3000}), "by time"),
    (with_change(TREADMILL, ["steps", 1, "steps", 0, "pace_s_per_km"], [235, 245]), "no pace target"),
    (with_change(BIKE, ["treadmill"], True), "running only"),
    (with_change(BIKE, ["steps", 0, "time_s"], 120), "estimated duration"),
    (with_change(BIKE, ["steps"], [{"repeat": 30, "steps": [{"type": "interval", "time_s": 700}]}]),
     "estimated duration"),
    (with_change(OUTDOOR, ["steps", 0, "distance_m"], 45000), "marathon"),
])
def test_rules_reject(spec, message):
    with pytest.raises(SpecError, match=message):
        validate(spec)


def test_estimate():
    assert estimated_seconds(TREADMILL) == 1200 + 6 * (240 + 155) + 600
    # 4 km + 2 km at the default 6:00/km, 8 x (500 m at 4:16/km + 3 min lap-button guess)
    assert estimated_seconds(OUTDOOR) == round(6 * 360 + 8 * (0.5 * 256 + 180))


def test_build_treadmill():
    workout = build(TREADMILL, 42).to_dict()
    assert workout["workoutName"] == TREADMILL["name"]
    assert workout["description"] == "[dozo-garmin #42]"
    steps = workout["workoutSegments"][0]["workoutSteps"]
    assert [s["stepOrder"] for s in steps] == [1, 2, 3]
    warmup, repeat, cooldown = steps
    assert warmup["endCondition"]["conditionTypeKey"] == "time"
    assert warmup["endConditionValue"] == 1200
    assert warmup["targetType"]["workoutTargetTypeKey"] == "heart.rate.zone"
    assert (warmup["targetValueOne"], warmup["targetValueTwo"]) == (120, 140)
    assert warmup["description"] == "10.4 km/h"
    assert repeat["numberOfIterations"] == 6
    assert [s["stepOrder"] for s in repeat["workoutSteps"]] == [1, 2]
    assert repeat["workoutSteps"][1]["stepType"]["stepTypeKey"] == "recovery"
    assert cooldown["stepType"]["stepTypeKey"] == "cooldown"


def test_build_pace_and_lap_button():
    workout = build(OUTDOOR, 7).to_dict()
    assert workout["description"] == "Even splits [dozo-garmin #7]"
    work, recovery = workout["workoutSegments"][0]["workoutSteps"][1]["workoutSteps"]
    assert work["targetType"]["workoutTargetTypeKey"] == "pace.zone"
    # slower pace is the lower speed bound
    assert work["targetValueOne"] == pytest.approx(1000 / 260)
    assert work["targetValueTwo"] == pytest.approx(1000 / 252)
    assert recovery["endCondition"]["conditionTypeKey"] == "lap.button"
    assert recovery.get("endConditionValue") is None


def test_build_bike():
    workout = build(BIKE, 1).to_dict()
    assert workout["sportType"]["sportTypeKey"] == "cycling"
    step = workout["workoutSegments"][0]["workoutSteps"][0]
    assert step["targetType"]["workoutTargetTypeKey"] == "power.zone"


def test_marker_is_per_row():
    assert workout_spec.marker(3) != workout_spec.marker(30)
    assert workout_spec.marker(3) not in workout_spec.marker(30)


# --- from_garmin: the inverse of build, for importing history ---------------

@pytest.mark.parametrize("spec", [TREADMILL, OUTDOOR, BIKE])
def test_round_trip(spec):
    garmin = json_round_trip(build(spec, 5).to_dict())
    back = workout_spec.from_garmin(garmin)
    expected = {k: v for k, v in spec.items() if k != "treadmill"}  # not stored on Garmin
    assert {k: v for k, v in back.items() if k != "description"} == \
        {k: v for k, v in expected.items() if k != "description"}


def test_every_push_week_runs_workout_converts():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "scripts" / "push_week_runs.py"
    module_spec = importlib.util.spec_from_file_location("push_week_runs", path)
    pw = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(pw)
    builders = {b for items in pw.WEEKS.values() for _, b in items}
    for builder in builders:
        workout_spec.from_garmin(json_round_trip(builder().to_dict()))


@pytest.mark.parametrize("change, message", [
    (lambda w: w["sportType"].update(sportTypeKey="swimming"), "sport"),
    (lambda w: w["workoutSegments"].append(w["workoutSegments"][0]), "segments"),
    (lambda w: w["workoutSegments"][0]["workoutSteps"][0].update(targetValueOne=None), "without values"),
    (lambda w: w["workoutSegments"][0]["workoutSteps"][0]["endCondition"].update(conditionTypeKey="calories"),
     "end condition"),
    (lambda w: w["workoutSegments"][0]["workoutSteps"][0]["stepType"].update(stepTypeKey="other"), "step type"),
])
def test_from_garmin_rejects_what_specs_cant_express(change, message):
    garmin = json_round_trip(build(TREADMILL, 1).to_dict())
    change(garmin)
    with pytest.raises(SpecError, match=message):
        workout_spec.from_garmin(garmin)


def json_round_trip(data):
    import json
    return json.loads(json.dumps(data, default=str))
