"""Planned-workout specs: validate, estimate, and build Garmin workouts
(docs/adr/0011).

A spec is the JSON the agent stores in planned_workouts.spec for one day.
The sync service runs every spec through `validate` before anything
reaches Garmin, so these checks are security-relevant: they bound what a
confused or compromised agent can put on the calendar (ADR 0011,
"Consequences"). Changes here go through a reviewed PR.

Two layers:

* schemas/workout.schema.json — shape and per-field limits. Shared with
  the .NET API (docs/adr/0012), so both reject the same input.
* `validate` below — rules about the whole workout: the date window,
  total duration, which targets fit which sport, and the treadmill
  conventions from training_plan/COACHING_RULES.md.

`build` replaces the hand-written builders in scripts/push_week_runs.py
(docs/AUTOMATION_PLAN.md step 1). It keeps their step layout: top-level
steps numbered 1..n, steps inside a repeat numbered from 1 again, which is
what Garmin has accepted from that script all along.

Example spec (treadmill intervals, COACHING_RULES "Treadmill"):

    {
      "sport": "running",
      "name": "6x1000m @15.0 (treadmill)",
      "treadmill": true,
      "steps": [
        {"type": "warmup", "time_s": 1200, "hr": [120, 140], "note": "10.4 km/h"},
        {"repeat": 6, "steps": [
          {"type": "interval", "time_s": 240, "note": "15.0 km/h"},
          {"type": "recovery", "time_s": 155, "note": "11.6 km/h"}
        ]},
        {"type": "cooldown", "time_s": 600, "note": "10.4 km/h"}
      ]
    }
"""

from __future__ import annotations

import datetime as dt
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "workout.schema.json"

# ADR 0011: adjustments are short-term; anything further out is the phase
# plan's job and goes through a PR.
DAYS_BACK = 1
DAYS_AHEAD = 7

MIN_TOTAL_S = 5 * 60
MAX_TOTAL_S = {"running": 4 * 3600, "cycling": 5 * 3600}
MAX_RUN_DISTANCE_M = 42_200

# Used only to estimate duration for steps that don't end on time.
DEFAULT_RUN_PACE_S_PER_KM = 360
DEFAULT_BIKE_SPEED_MPS = 30 / 3.6
LAP_BUTTON_ESTIMATE_S = 180

# Marks every workout the service creates. It changes and deletes only
# workouts whose description carries the marker for that row (ADR 0011).
MARKER_FORMAT = "[dozo-garmin #{row_id}]"

STEP_TYPE_IDS = {"warmup": 1, "cooldown": 2, "interval": 3, "recovery": 4, "rest": 5}
SPORT_TYPES = {
    "running": {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1},
    "cycling": {"sportTypeId": 2, "sportTypeKey": "cycling", "displayOrder": 2},
}


class SpecError(ValueError):
    """The spec or its date isn't allowed. The message says why."""


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def marker(row_id: int) -> str:
    return MARKER_FORMAT.format(row_id=row_id)


def _flat_steps(spec: dict[str, Any]) -> list[tuple[dict[str, Any], int]]:
    """Every executable step with how many times it runs."""
    out = []
    for item in spec["steps"]:
        if "repeat" in item:
            out.extend((step, item["repeat"]) for step in item["steps"])
        else:
            out.append((item, 1))
    return out


def _step_seconds(step: dict[str, Any], sport: str) -> float:
    if "time_s" in step:
        return step["time_s"]
    if "distance_m" in step:
        if sport == "running":
            pace = sum(step["pace_s_per_km"]) / 2 if "pace_s_per_km" in step else DEFAULT_RUN_PACE_S_PER_KM
            return step["distance_m"] / 1000 * pace
        return step["distance_m"] / DEFAULT_BIKE_SPEED_MPS
    return LAP_BUTTON_ESTIMATE_S


def estimated_seconds(spec: dict[str, Any]) -> int:
    return round(sum(_step_seconds(s, spec["sport"]) * n for s, n in _flat_steps(spec)))


def check_day(day: dt.date, today: dt.date) -> None:
    first = today - dt.timedelta(days=DAYS_BACK)
    last = today + dt.timedelta(days=DAYS_AHEAD)
    if not first <= day <= last:
        raise SpecError(
            f"{day} is outside {first}..{last}: direct adjustments cover yesterday "
            f"to {DAYS_AHEAD} days ahead; change the phase plan for later days (PR)"
        )


def validate(spec: Any, day: dt.date | None = None, today: dt.date | None = None) -> None:
    """Raise SpecError if the spec (and, given `day`, its date) isn't allowed."""
    errors = sorted(_validator().iter_errors(spec), key=lambda e: list(e.absolute_path))
    if errors:
        raise SpecError("; ".join(
            f"{'/'.join(map(str, e.absolute_path)) or 'spec'}: {e.message}" for e in errors[:5]
        ))

    if day is not None:
        check_day(day, today or dt.date.today())

    sport = spec["sport"]
    problems = []
    for step, _ in _flat_steps(spec):
        for key in ("hr", "pace_s_per_km", "power_w"):
            if key in step and step[key][0] > step[key][1]:
                problems.append(f"{key} {step[key]}: first value must not exceed the second")
        if "pace_s_per_km" in step and sport != "running":
            problems.append("pace targets are for running only")
        if "power_w" in step and sport != "cycling":
            problems.append("power targets are for cycling only")
        if spec.get("treadmill"):
            if "distance_m" in step:
                problems.append("treadmill steps go by time, not distance (COACHING_RULES)")
            if "pace_s_per_km" in step:
                problems.append("treadmill steps have no pace target; put km/h in the note (COACHING_RULES)")

    if spec.get("treadmill") and sport != "running":
        problems.append("treadmill applies to running only")

    total = estimated_seconds(spec)
    if not MIN_TOTAL_S <= total <= MAX_TOTAL_S[sport]:
        problems.append(
            f"estimated duration {total // 60} min is outside "
            f"{MIN_TOTAL_S // 60}..{MAX_TOTAL_S[sport] // 60} min for {sport}"
        )
    if sport == "running":
        distance = sum(s.get("distance_m", 0) * n for s, n in _flat_steps(spec))
        if distance > MAX_RUN_DISTANCE_M:
            problems.append(f"{distance / 1000:.1f} km of distance steps is more than a marathon")

    if problems:
        raise SpecError("; ".join(dict.fromkeys(problems)))


def _target(step: dict[str, Any]) -> dict[str, Any]:
    if "hr" in step:
        low, high = step["hr"]
        key, type_id, order = "heart.rate.zone", 4, 4
    elif "power_w" in step:
        low, high = step["power_w"]
        key, type_id, order = "power.zone", 2, 2
    elif "pace_s_per_km" in step:
        fast, slow = step["pace_s_per_km"]
        # Garmin wants speed in m/s: the slow pace is the lower bound.
        low, high = 1000.0 / slow, 1000.0 / fast
        key, type_id, order = "pace.zone", 6, 6
    else:
        return {"targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}}
    return {
        "targetType": {"workoutTargetTypeId": type_id, "workoutTargetTypeKey": key, "displayOrder": order},
        "targetValueOne": low,
        "targetValueTwo": high,
    }


def _end_condition(step: dict[str, Any]) -> dict[str, Any]:
    if "time_s" in step:
        cond, value = {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2}, step["time_s"]
    elif "distance_m" in step:
        cond, value = {"conditionTypeId": 3, "conditionTypeKey": "distance", "displayOrder": 3}, step["distance_m"]
    else:
        cond, value = {"conditionTypeId": 1, "conditionTypeKey": "lap.button", "displayOrder": 1}, None
    out: dict[str, Any] = {"endCondition": {**cond, "displayable": True}}
    if value is not None:
        out["endConditionValue"] = float(value)
    return out


def _executable(step: dict[str, Any], order: int):
    from garminconnect.workout import ExecutableStep

    type_id = STEP_TYPE_IDS[step["type"]]
    kwargs: dict[str, Any] = {
        "stepOrder": order,
        "stepType": {"stepTypeId": type_id, "stepTypeKey": step["type"], "displayOrder": type_id},
        **_end_condition(step),
        **_target(step),
    }
    if step.get("note"):
        kwargs["description"] = step["note"]
    return ExecutableStep(**kwargs)


def build(spec: dict[str, Any], row_id: int):
    """The garminconnect workout for a validated spec, marked with `row_id`."""
    from garminconnect.workout import CyclingWorkout, RunningWorkout, WorkoutSegment, create_repeat_group

    steps = []
    for order, item in enumerate(spec["steps"], start=1):
        if "repeat" in item:
            inner = [_executable(s, i) for i, s in enumerate(item["steps"], start=1)]
            steps.append(create_repeat_group(iterations=item["repeat"], workout_steps=inner, step_order=order))
        else:
            steps.append(_executable(item, order))

    description = " ".join(filter(None, [spec.get("description", "").strip(), marker(row_id)]))
    cls = RunningWorkout if spec["sport"] == "running" else CyclingWorkout
    return cls(
        workoutName=spec["name"],
        estimatedDurationInSecs=estimated_seconds(spec),
        description=description,
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=SPORT_TYPES[spec["sport"]], workoutSteps=steps)
        ],
    )


# --- Garmin → spec, for importing past calendar workouts (issue #53) ------


def _number(value: Any) -> int | float:
    value = float(value)
    return int(value) if value.is_integer() else round(value, 1)


def _step_from_garmin(step: dict[str, Any]) -> dict[str, Any]:
    key = (step.get("stepType") or {}).get("stepTypeKey")
    if key not in STEP_TYPE_IDS:
        raise SpecError(f"step type {key!r} has no spec equivalent")
    out: dict[str, Any] = {"type": key}

    cond = (step.get("endCondition") or {}).get("conditionTypeKey")
    value = step.get("endConditionValue")
    if cond == "time" and value:
        out["time_s"] = _number(value)
    elif cond == "distance" and value:
        out["distance_m"] = _number(value)
    elif cond == "lap.button":
        out["lap_button"] = True
    else:
        raise SpecError(f"end condition {cond!r} has no spec equivalent")

    target = (step.get("targetType") or {}).get("workoutTargetTypeKey")
    one, two = step.get("targetValueOne"), step.get("targetValueTwo")
    if target in (None, "no.target"):
        pass
    elif one is None or two is None:
        raise SpecError(f"{target} target without values (a Garmin zone number?)")
    elif target == "heart.rate.zone":
        out["hr"] = [round(one), round(two)]
    elif target == "power.zone":
        out["power_w"] = [round(one), round(two)]
    elif target == "pace.zone":
        # Garmin stores speed in m/s; the higher speed is the faster pace.
        out["pace_s_per_km"] = [round(1000 / max(one, two)), round(1000 / min(one, two))]
    else:
        raise SpecError(f"target {target!r} has no spec equivalent")

    if step.get("description"):
        out["note"] = str(step["description"])[:120]
    return out


def from_garmin(workout: dict[str, Any]) -> dict[str, Any]:
    """The spec for a Garmin workout, as returned by get_workout_by_id.

    The inverse of `build`, for importing history: raises SpecError for
    anything the spec format can't express (zone-number targets, nested
    repeats, other sports, several segments). The result is validated
    without a date, so it obeys the same limits as a submitted spec.
    """
    sport = (workout.get("sportType") or {}).get("sportTypeKey")
    if sport not in SPORT_TYPES:
        raise SpecError(f"sport {sport!r} has no spec equivalent")
    segments = workout.get("workoutSegments") or []
    if len(segments) != 1:
        raise SpecError(f"{len(segments)} segments; specs have one")

    steps: list[dict[str, Any]] = []
    for item in segments[0].get("workoutSteps") or []:
        is_repeat = (item.get("stepType") or {}).get("stepTypeKey") == "repeat" or "numberOfIterations" in item
        if is_repeat:
            inner = item.get("workoutSteps") or []
            if any("numberOfIterations" in s for s in inner):
                raise SpecError("nested repeats have no spec equivalent")
            steps.append({"repeat": int(item.get("numberOfIterations") or 0),
                          "steps": [_step_from_garmin(s) for s in inner]})
        else:
            steps.append(_step_from_garmin(item))

    spec: dict[str, Any] = {"sport": sport, "name": str(workout.get("workoutName") or "Workout")[:80], "steps": steps}
    description = (workout.get("description") or "").strip()
    if description:
        spec["description"] = description[:600]
    validate(spec)
    return spec
