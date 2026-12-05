#!/usr/bin/env python3
"""Push a week's running workouts to the Garmin Connect calendar
(training_plan/phases/phase_1_special_prep_1.md, phase_2_special_prep_2.md).

Gym/pool days are intentionally left out — Garmin can't represent them
usefully as structured workouts, and the ask was running only.

Usage:
    python scripts/push_week_runs.py --week 2            # upload + schedule
    python scripts/push_week_runs.py --week 2 --dry-run  # build and print, no API calls
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from garmin_sync.auth import DEFAULT_TOKENSTORE
from garminconnect import Garmin
from garminconnect.workout import (
    ConditionType,
    CyclingWorkout,
    ExecutableStep,
    RepeatGroup,
    RunningWorkout,
    StepType,
    TargetType,
    WorkoutSegment,
    create_repeat_group,
)

RUNNING_SPORT_TYPE = {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1}
CYCLING_SPORT_TYPE = {"sportTypeId": 2, "sportTypeKey": "cycling", "displayOrder": 2}
NO_TARGET = {"workoutTargetTypeId": TargetType.NO_TARGET, "workoutTargetTypeKey": "no.target", "displayOrder": 1}


def hr_target(low_bpm: float, high_bpm: float) -> dict:
    return {
        "targetType": {
            "workoutTargetTypeId": TargetType.HEART_RATE_ZONE,
            "workoutTargetTypeKey": "heart.rate.zone",
            "displayOrder": 4,
        },
        "one": low_bpm,
        "two": high_bpm,
    }


def power_target(low_w: float, high_w: float) -> dict:
    return {
        "targetType": {
            "workoutTargetTypeId": TargetType.POWER_ZONE,
            "workoutTargetTypeKey": "power.zone",
            "displayOrder": 2,
        },
        "one": low_w,
        "two": high_w,
    }


def pace_target(low_kmh_pace_s: float, high_kmh_pace_s: float) -> dict:
    """low/high given as seconds-per-km; converts to Garmin's m/s speed bounds."""
    return {
        "targetType": {
            "workoutTargetTypeId": TargetType.PACE_ZONE,
            "workoutTargetTypeKey": "pace.zone",
            "displayOrder": 6,
        },
        # faster pace (fewer seconds/km) -> higher speed
        "one": 1000.0 / high_kmh_pace_s,
        "two": 1000.0 / low_kmh_pace_s,
    }


def distance_step(order: int, meters: float, step_type_id: int, step_type_key: str, target: dict | None = None) -> ExecutableStep:
    kwargs = dict(
        stepOrder=order,
        stepType={"stepTypeId": step_type_id, "stepTypeKey": step_type_key, "displayOrder": step_type_id},
        endCondition={
            "conditionTypeId": ConditionType.DISTANCE,
            "conditionTypeKey": "distance",
            "displayOrder": 3,
            "displayable": True,
        },
        endConditionValue=meters,
        targetType=target["targetType"] if target else NO_TARGET,
    )
    if target:
        kwargs["targetValueOne"] = target["one"]
        kwargs["targetValueTwo"] = target["two"]
    return ExecutableStep(**kwargs)


def time_step(order: int, seconds: float, step_type_id: int, step_type_key: str, target: dict | None = None) -> ExecutableStep:
    kwargs = dict(
        stepOrder=order,
        stepType={"stepTypeId": step_type_id, "stepTypeKey": step_type_key, "displayOrder": step_type_id},
        endCondition={
            "conditionTypeId": ConditionType.TIME,
            "conditionTypeKey": "time",
            "displayOrder": 2,
            "displayable": True,
        },
        endConditionValue=seconds,
        targetType=target["targetType"] if target else NO_TARGET,
    )
    if target:
        kwargs["targetValueOne"] = target["one"]
        kwargs["targetValueTwo"] = target["two"]
    return ExecutableStep(**kwargs)


def progression_steps(paces: list[tuple[int, int]], start_order: int = 1) -> list[ExecutableStep]:
    """One 1 km step per entry, each with its own pace range (fast_s, slow_s per km).

    COACHING_RULES: outdoor progression runs are built km by km, so the watch
    shows the expected range for the current km instead of one wide target.
    """
    return [
        distance_step(start_order + i, 1000, StepType.INTERVAL, "interval", pace_target(fast, slow))
        for i, (fast, slow) in enumerate(paces)
    ]


def lap_button_step(order: int, step_type_id: int, step_type_key: str) -> ExecutableStep:
    return ExecutableStep(
        stepOrder=order,
        stepType={"stepTypeId": step_type_id, "stepTypeKey": step_type_key, "displayOrder": step_type_id},
        endCondition={
            "conditionTypeId": ConditionType.LAP_BUTTON,
            "conditionTypeKey": "lap.button",
            "displayOrder": 1,
            "displayable": True,
        },
        targetType=NO_TARGET,
    )


def build_friday() -> RunningWorkout:
    # Ф1 Нед1 Пт 25.09 — Run 8km @HR<=145 (phase_1_special_prep_1.md L47)
    step = distance_step(1, 8000, StepType.INTERVAL, "interval", hr_target(125, 145))
    return RunningWorkout(
        workoutName="Phase1: Recovery 8km",
        estimatedDurationInSecs=2520,
        description="Recovery run, HR <=145 (phase_1_special_prep_1.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_saturday() -> RunningWorkout:
    # Ф1 Нед1 Сб 26.09 — 4km w + 8x500m in 2:08 (p500m jog 2:30) + 2km c (phase_1_special_prep_1.md L48)
    warmup = distance_step(1, 4000, StepType.WARMUP, "warmup")
    work = distance_step(1, 500, StepType.INTERVAL, "interval", pace_target(4 * 60 + 12, 4 * 60 + 20))
    recovery = distance_step(2, 500, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=8, workout_steps=[work, recovery], step_order=2)
    cooldown = distance_step(3, 2000, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase1: 8x500m intervals",
        estimatedDurationInSecs=4234,
        description="4km warmup + 8x500m @ ~4:16/km (500m jog recovery ~2:30) + 2km cooldown "
        "(phase_1_special_prep_1.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_sunday() -> RunningWorkout:
    # Ф1 Нед1 Вс 27.09 — Run 12km @HR145 (phase_1_special_prep_1.md L49)
    step = distance_step(1, 12000, StepType.INTERVAL, "interval", hr_target(140, 150))
    return RunningWorkout(
        workoutName="Phase1: Long run 12km",
        estimatedDurationInSecs=3780,
        description="Long run, HR ~145 (phase_1_special_prep_1.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_w2_tuesday() -> RunningWorkout:
    # Ф1 Нед2 Вт 29.09 — Run 10km @HR145-160
    step = distance_step(1, 10000, StepType.INTERVAL, "interval", hr_target(145, 160))
    return RunningWorkout(
        workoutName="Phase1: Base 10km",
        estimatedDurationInSecs=2880,
        description="Base run, HR 145-160, aim 150-155 (phase_1_special_prep_1.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_w2_thursday() -> RunningWorkout:
    # Ф1 Нед2 Ср 30.09 (moved from Чт 01.10: 10k race Sat) — 4km w + 10x200m uphill 5-7% (p: walk down + 2' jog) + 2km c
    warmup = distance_step(1, 4000, StepType.WARMUP, "warmup")
    # No HR target on the rep: 200m is too short for HR to catch up; press lap after recovery.
    work = distance_step(1, 200, StepType.INTERVAL, "interval")
    recovery = lap_button_step(2, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=10, workout_steps=[work, recovery], step_order=2)
    cooldown = distance_step(3, 2000, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase1: 10x200m hills",
        estimatedDurationInSecs=4500,
        description="4km warmup + 10x200m uphill 5-7%, RPE 8-9, HR 169-179 (>179 ease off). "
        "Recovery: walk down + 2' jog, press LAP to start next rep. 2km cooldown + stretch "
        "(phase_1_special_prep_1.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_w2_friday() -> RunningWorkout:
    # Ф1 Нед2 Пт 02.10 — pre-race: 5km easy + 4x100m strides
    easy = distance_step(1, 5000, StepType.INTERVAL, "interval", hr_target(120, 140))
    stride = distance_step(1, 100, StepType.INTERVAL, "interval")
    jog = distance_step(2, 150, StepType.RECOVERY, "recovery")
    strides = create_repeat_group(iterations=4, workout_steps=[stride, jog], step_order=2)
    return RunningWorkout(
        workoutName="Phase1: Easy 6km + strides",
        estimatedDurationInSecs=2100,
        description="Pre-race: 5km easy HR<=140 + 4x100m strides (fast & relaxed, ~3:20-3:30/km) "
        "with 150m easy jog (phase_1_special_prep_1.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[easy, strides])],
    )


def build_w2_saturday() -> RunningWorkout:
    # Ф1 Нед2 Сб 03.10 — 4km w + 10x500m in 2:07 (p500m jog 2:30) + 2km c
    warmup = distance_step(1, 4000, StepType.WARMUP, "warmup")
    work = distance_step(1, 500, StepType.INTERVAL, "interval", pace_target(4 * 60 + 10, 4 * 60 + 18))
    recovery = distance_step(2, 500, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=10, workout_steps=[work, recovery], step_order=2)
    cooldown = distance_step(3, 2000, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase1: 10x500m intervals",
        estimatedDurationInSecs=5000,
        description="4km warmup + 10x500m in 2:07 (~4:14/km; 2:08-2:10 ok, HR cap ~172) "
        "(500m jog recovery ~2:30) + 2km cooldown + stretch (phase_1_special_prep_1.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_w2_sunday() -> RunningWorkout:
    # Ф1 Нед2 Вс 04.10 — day after 10k race: 11km very easy @HR<=140 (was 14km @HR145)
    step = distance_step(1, 11000, StepType.INTERVAL, "interval", hr_target(120, 140))
    return RunningWorkout(
        workoutName="Phase1: Recovery 11km",
        estimatedDurationInSecs=3800,
        description="Day after 10k race: very easy, HR <=140 (phase_1_special_prep_1.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_w3_tuesday() -> RunningWorkout:
    # Ф1 Нед3 Вт 06.10 — Run 12km @HR145-160
    step = distance_step(1, 12000, StepType.INTERVAL, "interval", hr_target(145, 160))
    return RunningWorkout(
        workoutName="Phase1: Base 12km",
        estimatedDurationInSecs=3480,
        description="Base run, HR 145-160 (phase_1_special_prep_1.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_w3_thursday() -> RunningWorkout:
    # Ф1 Нед3 Чт 08.10 — treadmill 5%: 20' w @HR<=140 + 16x200m @19 km/h (~38s), HR<=179 (p: 2' easy) + 10' c
    # Time-based steps: treadmill distance on the watch is unreliable, and the
    # warm-up is by time/HR, not distance.
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 38, StepType.INTERVAL, "interval")
    recovery = time_step(2, 120, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=16, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase1: 16x200m hills (treadmill)",
        estimatedDurationInSecs=20 * 60 + 16 * (38 + 120) + 10 * 60,
        description="Treadmill 5%: 20' warmup HR<=140 + 16x200m @19 km/h (~38s), HR<=179 "
        "(>179 ease off) with 2' easy + 10' cooldown + stretch (phase_1_special_prep_1.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_w3_friday() -> RunningWorkout:
    # Ф1 Нед3 Пт 09.10 — Run 8km @HR<=145
    step = distance_step(1, 8000, StepType.INTERVAL, "interval", hr_target(125, 145))
    return RunningWorkout(
        workoutName="Phase1: Recovery 8km",
        estimatedDurationInSecs=2520,
        description="Recovery run, HR <=145 (phase_1_special_prep_1.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_w3_saturday() -> RunningWorkout:
    # Ф1 Нед3 Сб 10.10 — 4km w + 10x600m in 2:34 (p500m jog 2:30) + 2km c
    warmup = distance_step(1, 4000, StepType.WARMUP, "warmup")
    work = distance_step(1, 600, StepType.INTERVAL, "interval", pace_target(4 * 60 + 13, 4 * 60 + 21))
    recovery = distance_step(2, 500, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=10, workout_steps=[work, recovery], step_order=2)
    cooldown = distance_step(3, 2000, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase1: 10x600m intervals",
        estimatedDurationInSecs=5400,
        description="4km warmup + 10x600m in 2:34 (~4:17/km) (500m jog recovery ~2:30) "
        "+ 2km cooldown + stretch (phase_1_special_prep_1.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_w3_sunday() -> RunningWorkout:
    # Ф1 Нед3 Вс 11.10 — Run 14km @HR145
    step = distance_step(1, 14000, StepType.INTERVAL, "interval", hr_target(140, 150))
    return RunningWorkout(
        workoutName="Phase1: Long run 14km",
        estimatedDurationInSecs=4400,
        description="Long run, HR ~145 (phase_1_special_prep_1.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_w4_tuesday() -> RunningWorkout:
    # Ф1 Нед4 Вт 13.10 — Run 14km @HR145-160
    step = distance_step(1, 14000, StepType.INTERVAL, "interval", hr_target(145, 160))
    return RunningWorkout(
        workoutName="Phase1: Base 14km",
        estimatedDurationInSecs=3850,
        description="Base run, HR 145-160 (phase_1_special_prep_1.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_w4_thursday() -> RunningWorkout:
    # Ф1 Нед4 Чт 15.10 — treadmill 5%: 20' w @HR<=140 + 14x200m @19.5 km/h (~37s), HR<=179 (p: 2' easy) + 10' c
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 37, StepType.INTERVAL, "interval")
    recovery = time_step(2, 120, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=14, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase1: 14x200m hills @19.5 (treadmill)",
        estimatedDurationInSecs=20 * 60 + 14 * (37 + 120) + 10 * 60,
        description="Treadmill 5%: 20' warmup HR<=140 + 14x200m @19.5 km/h (~37s), HR<=179 "
        "(>179 ease off) with 2' easy + 10' cooldown + stretch (phase_1_special_prep_1.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_w4_saturday() -> RunningWorkout:
    # Ф1 Нед4 Сб 17.10 — 4km w + 12x600m in 2:32 (p500m jog 2:30) + 2km c
    warmup = distance_step(1, 4000, StepType.WARMUP, "warmup")
    work = distance_step(1, 600, StepType.INTERVAL, "interval", pace_target(4 * 60 + 9, 4 * 60 + 17))
    # Jog capped at 5:00/km: on 10.10 jogs drifted to 4:41-4:56 and HR never dropped below ~150.
    recovery = distance_step(2, 500, StepType.RECOVERY, "recovery", pace_target(5 * 60, 5 * 60 + 15))
    repeats = create_repeat_group(iterations=12, workout_steps=[work, recovery], step_order=2)
    cooldown = distance_step(3, 2000, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase1: 12x600m intervals",
        estimatedDurationInSecs=5500,
        description="4km warmup + 12x600m in 2:32 (~4:13/km), even splits, first rep 2:33-2:34 "
        "(500m jog 2:30-2:38 = 5:00-5:15/km, not faster) "
        "+ 2km cooldown + stretch (phase_1_special_prep_1.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_w4_saturday_bike() -> CyclingWorkout:
    # Ф1 Нед4 Сб 17.10 — SWAP (can't run outside): trainer 8x3' @205-215W instead of 12x600m.
    # Power + RPE, not HR: on the bike legs are the limiter (26.09: 8x3' @212-227W felt hard).
    warmup = time_step(1, 15 * 60, StepType.WARMUP, "warmup", power_target(120, 160))
    work = time_step(1, 3 * 60, StepType.INTERVAL, "interval", power_target(205, 215))
    recovery = time_step(2, 90, StepType.RECOVERY, "recovery", power_target(110, 130))
    repeats = create_repeat_group(iterations=8, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown", power_target(110, 130))
    return CyclingWorkout(
        workoutName="Phase1: Bike 8x3' @205-215W",
        estimatedDurationInSecs=15 * 60 + 8 * (3 * 60 + 90) + 10 * 60,
        description="Trainer, replaces 12x600m. 15' warmup 120->160W + 3x20s spin-ups; "
        "8x3' @205-215W, cadence 90+, RPE 7-8 (last 2 up to 215-220W if good, drop to 200W "
        "rather than cut reps) / 1:30 easy ~120W; 10' cooldown. Optional +15-20' easy ~140W. "
        "Ignore HR (phase_1_special_prep_1.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=CYCLING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_w5_thursday() -> RunningWorkout:
    # Ф1 Нед5 Чт 22.10 — recovery week: treadmill 5%, 20' w + 10x200m @19.5 km/h (~37s) (p: 2' easy) + 10' c
    # Keep the new speed from 15.10, cut reps (was 10x @19 in the original plan).
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 37, StepType.INTERVAL, "interval")
    recovery = time_step(2, 120, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=10, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase1: 10x200m hills @19.5 (treadmill)",
        estimatedDurationInSecs=20 * 60 + 10 * (37 + 120) + 10 * 60,
        description="Recovery week. Treadmill 5%: 20' warmup HR<=140 + 10x200m @19.5 km/h (~37s), "
        "HR<=179 with 2' easy + 10' cooldown + stretch (phase_1_special_prep_1.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_w5_saturday() -> RunningWorkout:
    # Ф1 Нед5 Сб 24.10 — 4km w + 8x500m in 2:06 (p500m jog 2:30-2:38) + 2km c
    warmup = distance_step(1, 4000, StepType.WARMUP, "warmup")
    work = distance_step(1, 500, StepType.INTERVAL, "interval", pace_target(4 * 60 + 8, 4 * 60 + 16))
    recovery = distance_step(2, 500, StepType.RECOVERY, "recovery", pace_target(5 * 60, 5 * 60 + 15))
    repeats = create_repeat_group(iterations=8, workout_steps=[work, recovery], step_order=2)
    cooldown = distance_step(3, 2000, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase1: 8x500m intervals",
        estimatedDurationInSecs=4300,
        description="4km warmup + 8x500m in 2:06 (~4:12/km), even splits, first rep 2:07-2:08 "
        "(500m jog 2:30-2:38 = 5:00-5:15/km, not faster) + 2km cooldown + stretch (phase_1_special_prep_1.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_w5_saturday_treadmill() -> RunningWorkout:
    # Ф1 Нед5 Сб 24.10 — SWAP to treadmill: 8x500m in 2:06 (p500m jog 2:30-2:38) as km/h + time steps.
    # 500m/2:06 = 14.3 km/h; jog 5:00-5:15/km = 11.4-12.0 km/h. Time-based: watch treadmill distance is unreliable.
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 126, StepType.INTERVAL, "interval")
    recovery = time_step(2, 155, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=8, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase1: 8x500m @14.3 (treadmill)",
        estimatedDurationInSecs=20 * 60 + 8 * (126 + 155) + 10 * 60,
        description="Treadmill 1%: 20' warmup ~10.4 km/h HR<=140 + 8x 2:06 @14.3 km/h (first rep 14.1), "
        "HR cap ~172 / 2:35 jog @11.5 km/h + 10' cooldown + stretch (phase_1_special_prep_1.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p2w1_tuesday() -> RunningWorkout:
    # Ф2 Нед1 Вт 27.10 — Run 12km @HR145-160
    step = distance_step(1, 12000, StepType.INTERVAL, "interval", hr_target(145, 160))
    return RunningWorkout(
        workoutName="Phase2: Base 12km",
        estimatedDurationInSecs=3300,
        description="Base run, HR 145-160 (phase_2_special_prep_2.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_p2w1_thursday() -> RunningWorkout:
    # Ф2 Нед1 Чт 29.10 — treadmill 5%: 20' w @HR<=140 + 12x200m @19.5 km/h (~37s), HR<=179 (p: 2' easy) + 10' c
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 37, StepType.INTERVAL, "interval")
    recovery = time_step(2, 120, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=12, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase2: 12x200m hills @19.5 (treadmill)",
        estimatedDurationInSecs=20 * 60 + 12 * (37 + 120) + 10 * 60,
        description="Treadmill 5%: 20' warmup HR<=140 + 12x200m @19.5 km/h (~37s), HR<=179 "
        "(>179 ease off) with 2' easy + 10' cooldown + stretch (phase_2_special_prep_2.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p2w1_friday() -> RunningWorkout:
    # Ф2 Нед1 Пт 30.10 — Run 8km @HR<=145
    step = distance_step(1, 8000, StepType.INTERVAL, "interval", hr_target(125, 145))
    return RunningWorkout(
        workoutName="Phase2: Recovery 8km",
        estimatedDurationInSecs=2520,
        description="Recovery run, HR <=145 (phase_2_special_prep_2.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_p2w1_saturday() -> RunningWorkout:
    # Ф2 Нед1 Сб 31.10 — 4km w + 8x800m in 3:08 (p500m jog 2:30-2:38) + 2km c
    warmup = distance_step(1, 4000, StepType.WARMUP, "warmup")
    work = distance_step(1, 800, StepType.INTERVAL, "interval", pace_target(3 * 60 + 51, 3 * 60 + 59))
    recovery = distance_step(2, 500, StepType.RECOVERY, "recovery", pace_target(5 * 60, 5 * 60 + 15))
    repeats = create_repeat_group(iterations=8, workout_steps=[work, recovery], step_order=2)
    cooldown = distance_step(3, 2000, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase2: 8x800m intervals",
        estimatedDurationInSecs=4600,
        description="4km warmup + 8x800m in 3:08 (~3:55/km), even splits, first rep 3:09-3:10 "
        "(500m jog 2:30-2:38 = 5:00-5:15/km, not faster) + 2km cooldown + stretch (phase_2_special_prep_2.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p2w1_saturday_treadmill() -> RunningWorkout:
    # Ф2 Нед1 Вс 01.11 — SWAP to treadmill: 8x800m in 3:08 (p500m jog 2:30-2:38) as km/h + time steps.
    # 800m/3:08 = 15.3 km/h (first rep 3:10 = 15.2); jog 500m/2:35 = 11.6 km/h. Day after 20.5km Z1:
    # if reps 2-3 feel forced or HR >176 -> stop at 6.
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 188, StepType.INTERVAL, "interval")
    recovery = time_step(2, 155, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=8, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase2: 8x800m @15.3 (treadmill)",
        estimatedDurationInSecs=20 * 60 + 8 * (188 + 155) + 10 * 60,
        description="Treadmill 1%: 20' warmup ~10.4 km/h HR<=140 + 8x 3:08 @15.3 km/h (first rep 15.2), "
        "HR cap ~176 (stop at 6 if forced) / 2:35 jog @11.6 km/h + 10' cooldown + stretch "
        "(phase_2_special_prep_2.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p2w1_sunday() -> RunningWorkout:
    # Ф2 Нед1 Вс 01.11 — Run 14km @HR145
    step = distance_step(1, 14000, StepType.INTERVAL, "interval", hr_target(140, 150))
    return RunningWorkout(
        workoutName="Phase2: Long run 14km",
        estimatedDurationInSecs=4400,
        description="Long run, HR ~145 (phase_2_special_prep_2.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_p2w2_saturday() -> RunningWorkout:
    # Ф2 Нед2 Сб 07.11 — 4km w + 10x800m in 3:08 (p500m jog 2:30-2:38) + 2km c
    warmup = distance_step(1, 4000, StepType.WARMUP, "warmup")
    work = distance_step(1, 800, StepType.INTERVAL, "interval", pace_target(3 * 60 + 51, 3 * 60 + 59))
    recovery = distance_step(2, 500, StepType.RECOVERY, "recovery", pace_target(5 * 60, 5 * 60 + 15))
    repeats = create_repeat_group(iterations=10, workout_steps=[work, recovery], step_order=2)
    cooldown = distance_step(3, 2000, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase2: 10x800m intervals",
        estimatedDurationInSecs=5300,
        description="4km warmup + 10x800m in 3:08 (~3:55/km), even splits, first rep 3:09-3:10 "
        "(500m jog 2:30-2:38 = 5:00-5:15/km, not faster) + 2km cooldown + stretch (phase_2_special_prep_2.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p2w2_sunday() -> RunningWorkout:
    # Ф2 Нед2 Вс 08.11 — long run 18km @HR<=142 (plan 14; 31.10 showed 20.5km @HR134 is easy),
    # day after 10x800m -> HR a bit lower than usual; extend to 20 if HR stable at 14km.
    step = distance_step(1, 18000, StepType.INTERVAL, "interval", hr_target(132, 142))
    return RunningWorkout(
        workoutName="Phase2: Long run 18km",
        estimatedDurationInSecs=5800,
        description="Long run 18km, HR <=142 (day after 10x800m). If HR stable and legs fine at 14km, "
        "extend to 20km (phase_2_special_prep_2.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_p2w2_saturday_treadmill() -> RunningWorkout:
    # Ф2 Нед2 Сб 07.11 — SWAP to treadmill: 10x800m in 3:08 (p500m jog 2:35) as km/h + time steps.
    # 01.11: 8x @15.2-15.4 (reps 4-8 @15.4), peaks 166-173 -> start @15.3, then 15.4; +2 reps, same speed.
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 188, StepType.INTERVAL, "interval")
    recovery = time_step(2, 155, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=10, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase2: 10x800m @15.4 (treadmill)",
        estimatedDurationInSecs=20 * 60 + 10 * (188 + 155) + 10 * 60,
        description="Treadmill 1%: 20' warmup @10.4 km/h HR<=140 + 10x 3:08 @15.4 km/h (rep 1 @15.3), "
        "HR cap ~176 / 2:35 jog @11.6 km/h + 10' cooldown @10.4 + stretch. Don't go above 15.4 "
        "even if it feels easy -- the progression is +2 reps (phase_2_special_prep_2.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p2w3_tuesday() -> RunningWorkout:
    # Ф2 Нед3 Вт 10.11 — 16km easy-steady @HR140-150 instead of 14km base: Sun 08.11 long run
    # and Fri 06.11 easy run missed -> replace lost easy volume rather than Garmin's suggested sprints.
    step = distance_step(1, 16000, StepType.INTERVAL, "interval", hr_target(140, 150))
    return RunningWorkout(
        workoutName="Phase2: Easy-steady 16km",
        estimatedDurationInSecs=4700,
        description="16km easy-steady, HR 140-150 (replaces 14km base; makes up part of the missed "
        "Sun long run) (phase_2_special_prep_2.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_p2w3_thursday() -> RunningWorkout:
    # Ф2 Нед3 Чт 12.11 — treadmill 6%: 20' w @HR<=140 + 12x200m @19.5 km/h (~37s), HR<=179 (p: 2' easy) + 10' c
    # 05.11: reps 9-12 @6% didn't raise HR -> all reps @6% now.
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 37, StepType.INTERVAL, "interval")
    recovery = time_step(2, 120, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=12, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase2: 12x200m hills @19.5 6% (treadmill)",
        estimatedDurationInSecs=20 * 60 + 12 * (37 + 120) + 10 * 60,
        description="Treadmill 6%: 20' warmup HR<=140 + 12x200m @19.5 km/h (~37s), HR<=179 "
        "(>179 ease off) with 2' easy + 10' cooldown + stretch (phase_2_special_prep_2.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p2w3_saturday_treadmill() -> RunningWorkout:
    # Ф2 Нед3 Сб 14.11 — treadmill 1%: 6x1000m in 4:00 = 15.0 km/h (p500m jog 2:35 @11.6), time steps.
    # Treadmill by default: the last 3 Saturday interval sessions all moved indoors.
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 240, StepType.INTERVAL, "interval")
    recovery = time_step(2, 155, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=6, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase2: 6x1000m @15.0 (treadmill)",
        estimatedDurationInSecs=20 * 60 + 6 * (240 + 155) + 10 * 60,
        description="Treadmill 1%: 20' warmup @10.4 km/h HR<=140 + 6x 4:00 @15.0 km/h, HR cap ~176 "
        "/ 2:35 jog @11.6 km/h + 10' cooldown @10.4 + stretch. Wear the HR strap "
        "(phase_2_special_prep_2.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p2w4_tuesday_treadmill() -> RunningWorkout:
    # Ф2 Нед4 Вт 17.11 — 14km base moved to treadmill 1%: by time (watch distance unreliable indoors),
    # 10' @11.0 + 55' @~13.0 km/h ≈ 14km. Day after leg day; last two base runs were at the top of
    # the band and indoor HR runs higher -> cap 155 instead of 160, let HR set the speed.
    warmup = time_step(1, 10 * 60, StepType.WARMUP, "warmup", hr_target(120, 145))
    base = time_step(2, 55 * 60, StepType.INTERVAL, "interval", hr_target(145, 155))
    return RunningWorkout(
        workoutName="Phase2: Base 14km (treadmill)",
        estimatedDurationInSecs=65 * 60,
        description="Treadmill 1%: 10' @11.0 km/h + 55' @12.8-13.2 km/h, HR 145-155 "
        "(slow the belt if HR >155) ≈ 14km. Wear the HR strap (phase_2_special_prep_2.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, base])],
    )


def build_p2w4_thursday() -> RunningWorkout:
    # Ф2 Нед4 Чт 19.11 — treadmill 6%: 20' w @HR<=140 + 14x200m @19.5 km/h (~37s), HR<=179 (p: 2' easy) + 10' c
    # 12.11: 12 reps @6% with flat peaks 173-176 -> +2 reps, same speed and incline.
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 37, StepType.INTERVAL, "interval")
    recovery = time_step(2, 120, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=14, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase2: 14x200m hills @19.5 6% (treadmill)",
        estimatedDurationInSecs=20 * 60 + 14 * (37 + 120) + 10 * 60,
        description="Treadmill 6%: 20' warmup HR<=140 + 14x200m @19.5 km/h (~37s), HR<=179 "
        "(>179 ease off) with 2' easy + 10' cooldown + stretch. Wear the HR strap (phase_2_special_prep_2.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p2w4_saturday_treadmill() -> RunningWorkout:
    # Ф2 Нед4 Сб 21.11 — treadmill 1%: 8x1000m in 4:00 = 15.0 km/h (p500m jog 2:35 @11.6), time steps.
    # 14.11: 6 reps felt controlled (wrist HR only) -> +2 reps, same speed. Last hard session before
    # the lab test on Thu 26.11.
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 240, StepType.INTERVAL, "interval")
    recovery = time_step(2, 155, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=8, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase2: 8x1000m @15.0 (treadmill)",
        estimatedDurationInSecs=20 * 60 + 8 * (240 + 155) + 10 * 60,
        description="Treadmill 1%: 20' warmup @10.4 km/h HR<=140 + 8x 4:00 @15.0 km/h, HR cap ~176 "
        "/ 2:35 jog @11.6 km/h + 10' cooldown @10.4 + stretch. Wear the HR strap "
        "(phase_2_special_prep_2.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p2w4_sunday() -> RunningWorkout:
    # Ф2 Нед4 Вс 22.11 — long run 16km @HR<=142, day after 8x1000m and 4 days before the lab test:
    # no extension this time.
    step = distance_step(1, 16000, StepType.INTERVAL, "interval", hr_target(130, 142))
    return RunningWorkout(
        workoutName="Phase2: Long run 16km",
        estimatedDurationInSecs=5200,
        description="Long run 16km easy, HR <=142 (day after 8x1000m). No extension -- lab test "
        "Thu 26.11 (phase_2_special_prep_2.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_p2w4_sunday_bike() -> CyclingWorkout:
    # Ф2 Нед4 Вс 22.11 — SWAP: 16km long run -> easy trainer ride. Day after hard swim + 8x1000m,
    # 4 days before the lab test: aerobic volume without impact. Watts by feel, HR only as a cap.
    warmup = time_step(1, 10 * 60, StepType.WARMUP, "warmup", power_target(110, 130))
    ride = time_step(2, 65 * 60, StepType.INTERVAL, "interval", power_target(130, 160))
    cooldown = time_step(3, 5 * 60, StepType.COOLDOWN, "cooldown", power_target(100, 120))
    return CyclingWorkout(
        workoutName="Phase2: Bike easy 80' @130-160W",
        estimatedDurationInSecs=80 * 60,
        description="Trainer, replaces 16km long run. 10' @110-130W + 65' @130-160W, cadence 90-100, "
        "conversational, HR cap ~135 + 5' easy. Optional +10' easy. Legs heavy -> 110-130W, don't "
        "stop. No intervals (phase_2_special_prep_2.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=CYCLING_SPORT_TYPE, workoutSteps=[warmup, ride, cooldown])
        ],
    )


def build_p2w5_tuesday() -> RunningWorkout:
    # Ф2 Нед5 Вт 24.11 — day before the lab test (moved Thu 26 -> Wed 25.11): opener instead of
    # 8km + strides. 5km easy + 4x100m strides, same as the pre-race day before 03.10.
    easy = distance_step(1, 5000, StepType.INTERVAL, "interval", hr_target(120, 140))
    stride = distance_step(1, 100, StepType.INTERVAL, "interval")
    jog = distance_step(2, 150, StepType.RECOVERY, "recovery")
    strides = create_repeat_group(iterations=4, workout_steps=[stride, jog], step_order=2)
    return RunningWorkout(
        workoutName="Phase2: Pre-test 5km + strides",
        estimatedDurationInSecs=2100,
        description="Day before the lab test: 5km easy HR<=140 + 4x100m strides (fast & relaxed, "
        "full recovery) with 150m easy jog. Nothing harder (phase_2_special_prep_2.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[easy, strides])],
    )


def build_p2w5_saturday_treadmill() -> RunningWorkout:
    # Ф2 Нед5 Сб 28.11 — recovery week: treadmill 1%, 6x600m in 2:30 = 14.4 km/h (p jog 2:35 @11.6).
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 150, StepType.INTERVAL, "interval")
    recovery = time_step(2, 155, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=6, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase2: 6x600m @14.4 (treadmill)",
        estimatedDurationInSecs=20 * 60 + 6 * (150 + 155) + 10 * 60,
        description="Recovery week. Treadmill 1%: 20' warmup @10.4 km/h HR<=140 + 6x 2:30 @14.4 km/h "
        "/ 2:35 jog @11.6 km/h + 10' cooldown @10.4 + stretch. Controlled, not a test. Wear the HR strap "
        "(phase_2_special_prep_2.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p2w5_sunday() -> RunningWorkout:
    # Ф2 Нед5 Вс 29.11 — recovery week long run 14km easy @HR<=142.
    step = distance_step(1, 14000, StepType.INTERVAL, "interval", hr_target(130, 142))
    return RunningWorkout(
        workoutName="Phase2: Long run 14km easy",
        estimatedDurationInSecs=4400,
        description="Recovery week long run 14km, HR <=142 (phase_2_special_prep_2.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_p3w1_tuesday() -> RunningWorkout:
    # P3 wk1 Tue 01.12 -- base 12km -> 14km @HR140-150: Sun 29.11 long run and Fri 27.11 easy run
    # missed, so replace part of the lost easy volume (same fix as wk3 of P2).
    step = distance_step(1, 14000, StepType.INTERVAL, "interval", hr_target(140, 150))
    return RunningWorkout(
        workoutName="Phase3: Base 14km",
        estimatedDurationInSecs=4100,
        description="Base run 14km, HR 140-150 (12km + 2km for the missed Sun long run) "
        "(phase_3_special_prep_3.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_p3w1_thursday_treadmill() -> RunningWorkout:
    # P3 wk1 Thu 03.12 -- treadmill 1%: 16x200m @3:10/km = 18.9 km/h (~38s), p200m jog -> 1:30 easy
    # (time steps; the belt needs a few seconds to speed up / slow down). After the 1.5km pool session.
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 38, StepType.INTERVAL, "interval")
    recovery = time_step(2, 90, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=16, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase3: 16x200m @18.9 (treadmill)",
        estimatedDurationInSecs=20 * 60 + 16 * (38 + 90) + 10 * 60,
        description="After the pool. Treadmill 1%: 20' warmup @10.4 km/h HR<=140 + drills + 16x 0:38 "
        "@18.9 km/h (3:10/km) / 1:30 easy jog + 10' cooldown @10.4 + stretch. Fast and relaxed, not "
        "all-out. Wear the HR strap (phase_3_special_prep_3.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p3w1_friday() -> RunningWorkout:
    # P3 wk1 Fri 04.12 -- progression at the short/easy end of the plan (10km, last 3km to ~4:10,
    # not 4:00): it's the day before the first 2x5km threshold session.
    easy = distance_step(1, 7000, StepType.INTERVAL, "interval", hr_target(135, 150))
    build = distance_step(2, 3000, StepType.INTERVAL, "interval", pace_target(4 * 60 + 10, 4 * 60 + 25))
    return RunningWorkout(
        workoutName="Phase3: Progression 10km",
        estimatedDurationInSecs=2900,
        description="7km easy HR 135-150, then 3km building 4:25 -> 4:10/km, HR cap ~165. Day before "
        "2x5km -- finish feeling you could do more (phase_3_special_prep_3.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[easy, build])],
    )


def build_p3w1_saturday() -> RunningWorkout:
    # P3 wk1 Sat 05.12 -- outdoor 2x5km threshold. P3 runs by HR until the lab lactate curve arrives:
    # Z3 HR 163-168, ~4:15/km reference. Outdoors on purpose: no outdoor threshold run in P2, so this
    # is the first Z3 pace measurement for the checkpoint.
    warmup = distance_step(1, 2000, StepType.WARMUP, "warmup", hr_target(120, 145))
    work = distance_step(1, 5000, StepType.INTERVAL, "interval", hr_target(160, 168))
    recovery = distance_step(2, 1000, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=2, workout_steps=[work, recovery], step_order=2)
    cooldown = distance_step(3, 2000, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase3: 2x5km threshold",
        estimatedDurationInSecs=4200,
        description="Outdoor. 2km warmup + 2x5km @HR 163-168 (alert from 160 while HR settles; ~4:15/km reference; let HR set the pace, "
        "don't chase 4:15) / 1km jog + 2km cooldown + stretch. Wear the HR strap "
        "(phase_3_special_prep_3.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p3w1_sunday() -> RunningWorkout:
    # P3 wk1 Sun 06.12 -- long run 14km, day after 2x5km: lower end of the P3 band.
    step = distance_step(1, 14000, StepType.INTERVAL, "interval", hr_target(135, 145))
    return RunningWorkout(
        workoutName="Phase3: Long run 14km",
        estimatedDurationInSecs=4300,
        description="Long run 14km, HR 135-145 (day after 2x5km, keep it easy) (phase_3_special_prep_3.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_p3w2_tuesday() -> RunningWorkout:
    # P3 wk2 Tue 08.12 -- base 12km @HR140-150.
    step = distance_step(1, 12000, StepType.INTERVAL, "interval", hr_target(140, 150))
    return RunningWorkout(
        workoutName="Phase3: Base 12km",
        estimatedDurationInSecs=3600,
        description="Base run 12km, HR 140-150 (phase_3_special_prep_3.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


def build_p3w2_thursday_treadmill() -> RunningWorkout:
    # P3 wk2 Thu 10.12 -- treadmill 1% (flat speed, not hills): 14x300m @3:15/km = 18.5 km/h (~58s),
    # p200m jog -> 1:30 easy. After the 1.5km pool session.
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 58, StepType.INTERVAL, "interval")
    recovery = time_step(2, 90, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=14, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase3: 14x300m @18.5 (treadmill)",
        estimatedDurationInSecs=20 * 60 + 14 * (58 + 90) + 10 * 60,
        description="After the pool. Treadmill 1% (flat, not hills): 20' warmup @10.4 km/h HR<=140 + drills "
        "+ 14x 0:58 @18.5 km/h (3:15/km) / 1:30 easy jog + 10' cooldown @10.4 + stretch. Fast and relaxed; "
        "HR 178-180 -> finish that rep and stop. Wear the HR strap (phase_3_special_prep_3.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


# P3 wk2 Fri 11.12 progression, per km (fast_s, slow_s): 7km easy, then build to ~4:20.
# 04.12 went too fast in the easy part (4:28 @HR155 at km 4-5) before Sat threshold.
P3W2_FRIDAY_PACES = [
    (5 * 60 + 5, 5 * 60 + 20),
    (5 * 60, 5 * 60 + 15),
    (4 * 60 + 55, 5 * 60 + 10),
    (4 * 60 + 55, 5 * 60 + 10),
    (4 * 60 + 50, 5 * 60 + 5),
    (4 * 60 + 50, 5 * 60 + 5),
    (4 * 60 + 45, 5 * 60),
    (4 * 60 + 35, 4 * 60 + 45),
    (4 * 60 + 25, 4 * 60 + 35),
    (4 * 60 + 15, 4 * 60 + 25),
]


def build_p3w2_friday() -> RunningWorkout:
    steps = progression_steps(P3W2_FRIDAY_PACES)
    return RunningWorkout(
        workoutName="Phase3: Progression 10km (per km)",
        estimatedDurationInSecs=2950,
        description="Outdoor, 1km steps with a pace range each: km 1-7 easy 5:20 -> 4:45, km 8 4:45-4:35, "
        "km 9 4:35-4:25, km 10 4:25-4:15. HR cap 150 for km 1-7, 160 overall; at 155 by km 5 -> skip the "
        "build, finish easy. Day before 2x4km (phase_3_special_prep_3.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=steps)],
    )


def build_p3w2_saturday_treadmill() -> RunningWorkout:
    # P3 wk2 Sat 12.12 -- treadmill 1%: 2x4km by time. 05.12 2x5km @14.1: rep 1 settled at 163,
    # rep 2 ended at 170 -> start 14.1 again, rep 2 @14.3 only if rep 1 settles <=165.
    warmup = time_step(1, 20 * 60, StepType.WARMUP, "warmup", hr_target(120, 140))
    work = time_step(1, 17 * 60, StepType.INTERVAL, "interval", hr_target(160, 168))
    recovery = time_step(2, 4 * 60, StepType.RECOVERY, "recovery")
    repeats = create_repeat_group(iterations=2, workout_steps=[work, recovery], step_order=2)
    cooldown = time_step(3, 10 * 60, StepType.COOLDOWN, "cooldown")
    return RunningWorkout(
        workoutName="Phase3: 2x4km threshold (treadmill)",
        estimatedDurationInSecs=20 * 60 + 2 * (17 * 60 + 4 * 60) + 10 * 60,
        description="Treadmill 1%: 20' warmup @10.4 km/h + 2x 17' @14.1 km/h (rep 2 @14.3 if rep 1 settled "
        "<=165), HR 163-168 / 4' jog + 10' cooldown + stretch. By HR, not the plan's 4:05. Wear the HR strap "
        "(phase_3_special_prep_3.md)",
        workoutSegments=[
            WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[warmup, repeats, cooldown])
        ],
    )


def build_p3w2_sunday() -> RunningWorkout:
    # P3 wk2 Sun 13.12 -- long run 16km, day after 2x4km.
    step = distance_step(1, 16000, StepType.INTERVAL, "interval", hr_target(135, 145))
    return RunningWorkout(
        workoutName="Phase3: Long run 16km",
        estimatedDurationInSecs=5000,
        description="Long run 16km, HR 135-145, no push at the end (day after 2x4km) (phase_3_special_prep_3.md)",
        workoutSegments=[WorkoutSegment(segmentOrder=1, sportType=RUNNING_SPORT_TYPE, workoutSteps=[step])],
    )


WEEKS = {
    1: [
        ("2026-09-25", build_friday),
        ("2026-09-26", build_saturday),
        ("2026-09-27", build_sunday),
    ],
    2: [
        ("2026-09-29", build_w2_tuesday),
        ("2026-09-30", build_w2_thursday),
        ("2026-10-02", build_w2_friday),
        # Sat 03.10: 10k race replaces build_w2_saturday (10x500m)
        ("2026-10-04", build_w2_sunday),
    ],
    3: [
        ("2026-10-06", build_w3_tuesday),
        ("2026-10-08", build_w3_thursday),
        ("2026-10-09", build_w3_friday),
        ("2026-10-10", build_w3_saturday),
        ("2026-10-11", build_w3_sunday),
    ],
    4: [
        ("2026-10-13", build_w4_tuesday),
        ("2026-10-15", build_w4_thursday),
        ("2026-10-16", build_w3_friday),
        # Sat 17.10: couldn't run outside -> trainer bike replaces build_w4_saturday (12x600m)
        ("2026-10-17", build_w4_saturday_bike),
        ("2026-10-18", build_w3_sunday),
    ],
    # Recovery week, adjusted 19.10: wk4 was only ~35km run (Sat -> bike, Sun long run missed,
    # 2nd Sunday in a row), so Tue 10 -> 12km and Sun 12 -> 14km.
    5: [
        ("2026-10-20", build_w3_tuesday),
        ("2026-10-22", build_w5_thursday),
        ("2026-10-23", build_w3_friday),
        # Sat 24.10: treadmill -> build_w5_saturday_treadmill replaces build_w5_saturday
        # (updated in place, workout_id=1735318449)
        ("2026-10-24", build_w5_saturday_treadmill),
        ("2026-10-25", build_w3_sunday),
    ],
    # Phase 2 (phase_2_special_prep_2.md) -- week numbers continue from Phase 1.
    6: [
        # Tue 27.10 missed (heavy legs after leg day) -> base run moved to Wed
        ("2026-10-28", build_p2w1_tuesday),
        # Thu hills not possible -> hills Fri, recovery Thu; long run Sat so the 800s
        # (Sun) don't land the day after hills.
        ("2026-10-29", build_p2w1_friday),
        ("2026-10-30", build_p2w1_thursday),
        ("2026-10-31", build_p2w1_sunday),
        # Sun 01.11: 800s moved to treadmill, updated in place (workout_id 1743605986).
        ("2026-11-01", build_p2w1_saturday_treadmill),
    ],
    # P2 wk2: same as wk1 except Sat 10x800m (was 8) and Sun long run 18km.
    7: [
        ("2026-11-03", build_p2w1_tuesday),
        ("2026-11-05", build_p2w1_thursday),
        ("2026-11-06", build_p2w1_friday),
        # Sat 07.11: 800s moved to treadmill, updated in place (workout_id 1748318495).
        # Fri 06.11 easy 8km missed -- not made up.
        ("2026-11-07", build_p2w2_saturday_treadmill),
        # Sun 08.11: 14 -> 18km (optional 20), updated in place (workout_id 1748318505)
        ("2026-11-08", build_p2w2_sunday),
    ],
    # P2 wk3. Sun 08.11 long run + Mon 09.11 leg day missed: Tue 14km base -> 16km easy-steady.
    8: [
        ("2026-11-10", build_p2w3_tuesday),
        ("2026-11-12", build_p2w3_thursday),
        ("2026-11-13", build_p2w1_friday),
        ("2026-11-14", build_p2w3_saturday_treadmill),
        ("2026-11-15", build_p2w2_sunday),
    ],
    # P2 wk4. Tue 17.11 base run on the treadmill, pushed on its own (workout_id 1765766050);
    # Thu-Sun pushed separately on 17.11 -- don't rerun --week 9, it would upload Tuesday twice.
    9: [
        ("2026-11-17", build_p2w4_tuesday_treadmill),
        ("2026-11-19", build_p2w4_thursday),
        ("2026-11-20", build_p2w1_friday),
        ("2026-11-21", build_p2w4_saturday_treadmill),
        # Sun 22.11: long run swapped for an easy trainer ride (run workout 1765902297 unscheduled).
        ("2026-11-22", build_p2w4_sunday_bike),
    ],
    # P2 wk5, recovery + lab test, moved Thu 26 -> Wed 25.11: Tue becomes the pre-test opener,
    # Wed test (not a Garmin workout), Thu rest/swim.
    10: [
        ("2026-11-24", build_p2w5_tuesday),
        ("2026-11-27", build_p2w1_friday),
        ("2026-11-28", build_p2w5_saturday_treadmill),
        ("2026-11-29", build_p2w5_sunday),
    ],
    # P3 wk1 (phase_3_special_prep_3.md). Sun 29.11 long run + Fri 27.11 missed -> Tue 12 -> 14km.
    # Mon/Wed gym and the Thu pool session aren't Garmin workouts.
    11: [
        ("2026-12-01", build_p3w1_tuesday),
        ("2026-12-03", build_p3w1_thursday_treadmill),
        ("2026-12-04", build_p3w1_friday),
        ("2026-12-05", build_p3w1_saturday),
        ("2026-12-06", build_p3w1_sunday),
    ],
    # P3 wk2. Thu and Sat on the treadmill; Fri progression built per km (COACHING_RULES).
    12: [
        ("2026-12-08", build_p3w2_tuesday),
        ("2026-12-10", build_p3w2_thursday_treadmill),
        ("2026-12-11", build_p3w2_friday),
        ("2026-12-12", build_p3w2_saturday_treadmill),
        ("2026-12-13", build_p3w2_sunday),
    ],
}

# Week 1: workout_id of each workout already uploaded+scheduled by a prior run
# of this script (with Russian names) -- used by --update to rename them in
# place without touching their calendar schedule.
ALREADY_PUSHED_IDS = {
    "2026-09-25": 1709031635,
    "2026-09-26": 1709031645,
    "2026-09-27": 1709031649,
}


def _login() -> Garmin:
    # Resume from the cached token only (scripts/bootstrap_auth.py already ran) --
    # no email/password prompt needed, mirrors garmin_sync.auth.login_from_env.
    def _no_mfa() -> str:
        raise RuntimeError("Cached session needs MFA again -- rerun scripts/bootstrap_auth.py")

    garmin = Garmin(prompt_mfa=_no_mfa)
    garmin.login(tokenstore=str(DEFAULT_TOKENSTORE))
    return garmin


def main() -> None:
    dry_run = "--dry-run" in sys.argv
    update = "--update" in sys.argv
    week = int(sys.argv[sys.argv.index("--week") + 1]) if "--week" in sys.argv else 1
    WORKOUTS = WEEKS[week]

    if dry_run:
        for date_str, builder in WORKOUTS:
            workout = builder()
            print(f"=== {date_str}: {workout.workoutName} ===")
            print(workout.to_dict())
            print()
        return

    garmin = _login()

    if update:
        for date_str, builder in WORKOUTS:
            workout_id = ALREADY_PUSHED_IDS[date_str]
            workout = builder()
            garmin.update_workout(workout_id, workout.to_dict())
            print(f"UPDATED  {date_str}  {workout.workoutName}  (workout_id={workout_id})")
        return

    for date_str, builder in WORKOUTS:
        workout = builder()
        upload = garmin.upload_cycling_workout if isinstance(workout, CyclingWorkout) else garmin.upload_running_workout
        uploaded = upload(workout)
        workout_id = uploaded.get("workoutId")
        if not workout_id:
            print(f"FAILED to upload {workout.workoutName}: {uploaded}")
            continue
        garmin.schedule_workout(workout_id, date_str)
        print(f"OK  {date_str}  {workout.workoutName}  (workout_id={workout_id})")


if __name__ == "__main__":
    main()
