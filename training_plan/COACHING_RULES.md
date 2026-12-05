# Coaching rules

Standing rules for analysing workouts and writing/adjusting the plan and
Garmin workouts. Agreed with Dima over past sessions; they override
generic training advice. Goal, HR zones, checkpoints and the progress log
live in [Half_Marathon_Training_Plan_May2027.md](Half_Marathon_Training_Plan_May2027.md).

## Progress tracking (VO2max 55 → 58)

- On every new batch of workouts: compare pace within the same HR bands
  (Z3 163-168, Z2 140-145, Z1 130-137), fill the progress-log row, and
  report the delta to baseline and to the next checkpoint's target.
- Baseline is 1-10.09.2026 (TCX in `past_workouts/2026-09`, local only).
- VO2max per Garmin: 55 confirmed 25-27.09.2026, 56 since 20.10.2026, **57 since 24.11.2026** (precise 56.9).
- New Polar chest strap since 29.09.2026; the old Garmin HRM 200 gave
  doubtful data. For HR-based comparisons rely on data from 29.09 onward.
- Session without the strap (wrist HR): don't use its HR or Garmin TE for
  comparisons — wrist HR lags on intervals and can lock onto cadence
  (07.11.2026: "peaks" 172-178 ≈ cadence 175-181). Judge by reps/speed + RPE.
- Strap spikes above ~190 (12.11 210, 19.11 218, 21.11 205) are
  artifacts — often a lock onto cadence (HR ≈ 180-184 = cadence). Exclude
  them; use the rep's peak before the spike.
- Keep HRmax at 188 in the plan unless Dima asks (old strap showed 190).
- Lab test 25.11.2026: VO2max **53.8** (lab) is the reference for lab retests; never
  compare it with Garmin's number. Lab HR comes from the lab's sensors and is valid
  (LT2 HR 173; LT1 flagged invalid by the doctor). Wrist HR on the watch peaked ~8 bpm
  lower (171 vs 179). Set final thresholds from the lactate-vs-speed curve.
- Don't use Garmin's race predictor (10k 31:40 on 28.09.26 is unrealistic).
- Races: Riga 5k 19.09.2026 — use the **chip time 18:02** (3:36/km), not
  the watch GPS (18:48 / 5.03 km).
- At a checkpoint, if Z3 isn't on target, shift later-phase paces by
  +5-8 s/km rather than forcing them (see the plan's checkpoint rules).

## Progression runs (outdoor)

- Build them in Garmin as **1 km steps, each with its own pace range**
  (`progression_steps()` in `scripts/push_week_runs.py`), not one long
  step with a single target. HR caps go in the description.
- On the treadmill they stay time steps in km/h (see below).

## Treadmill

### No pace comparison

Never compare treadmill (`treadmill_running`) paces with outdoor runs, the
baseline, or the progress log — unless Dima explicitly says so for that
run. Indoors (21-22°C, no airflow) HR is higher at the same pace and
treadmill/watch pace is inaccurate (e.g. 23.09.2026 treadmill 5:31/km @
HR 138 vs 25.09 outdoor 5:11/km @ 136). Treadmill HR-based sessions are
fine to judge by HR; just leave pace out ("treadmill, not compared").

### Intervals (500 / 800 / 1000 m)

- 1% incline, speeds in **km/h**, all steps **by time** — watch distance
  on the treadmill is unreliable and Dima thinks in treadmill km/h.
- Warm-up 20' and cool-down 10' @ 10.4 km/h; jog recovery 2:35 @ 11.6 km/h.
- Garmin workouts: time steps, km/h in the step description.
- Dima raises speed mid-session himself when it feels controlled.
- History:
  - 24.10.2026 8×500 @ 14.3 (HR peaks 157→171)
  - 01.11.2026 8×800 (3:08): rep 1 @ 15.2, 2-3 @ 15.3, 4-8 @ 15.4;
    peaks 166→173
  - 07.11.2026 10×800 (3:08): rep 1 @ 15.3, 2-10 @ 15.4; felt hard.
    Wrist HR only (no strap) — HR not usable
  - 14.11.2026 6×1000 (4:00) @ 15.0, controlled on all reps, felt easy
    afterwards. Wrist HR only (no strap) — HR not usable
  - 21.11.2026 8×1000 (4:00) @ 15.0, after a hard morning swim: rep avg
    HR 160→175, peaks 165→174 on reps 1-6; walked part of jog 6; reps 7-8
    strap artifact (cadence lock), real peaks ~176-178
  - 28.11.2026 6×600 (2:30) @ 14.4, recovery week: rep avg HR 147→156,
    peaks 155-160 — easy; warm-up started at 9.6 km/h to keep HR low
- Next 800s: stay at 15.4 until 10 reps feel controlled; progress reps
  or speed, not both.
- Next 1000s (P3, after the lab test): repeat 8×4:00 @ 15.0 on fresh
  legs (no hard swim the same day); if all 8 stay under the 176 cap,
  then 15.2-15.3.

### Threshold (long reps)

- 1% incline, km/h, reps by time; judge by HR 163-168 only.
- History:
  - 05.12.2026 2×5 km (2×21:13) @ 14.1 km/h, 4' jog, 3rd hard day in a
    row: rep 1 HR 154→166 (in band from ~8'), rep 2 162→170, max 174
- Next (2×4 km): 14.1 km/h if the days before are easy; if rep 1 settles
  ≤165, 14.3. Don't raise speed while rep 2 ends above 168.

### Hills (200 m reps)

- 5% incline, speed in **km/h**, rep by time (200 m @ 19 km/h ≈ 38 s).
- Warm-up / cool-down by time and HR (~20' @ 10-10.4 km/h), not distance.
- Dima picks the rep count by overall load — more than the plan's 8-10 is
  intentional. **Cap: 16 reps.**
- Progress by speed (19 → 19.5 km/h) or incline (5 → 6%), not reps.
- Jog recovery (7-7.9 km/h) noticeably raises overall load vs walking
  recovery (7 km/h long stride) — account for it when comparing sessions.
- History:
  - 24.09.2026 14 reps; 30.09 16 reps, 18.4 → 19 km/h
  - 08.10 16 @ 19, jog recovery, peaks 174-178 (last 180), hard
  - 15.10 14 @ 19.5, peaks 176-181
  - 22.10 10 @ 19.5, walk recovery, peaks 175-180 — 19.5 mastered
  - 05.11 12 @ 19.5: reps 1-8 @ 5%, 9-12 @ 6% (self-raised), peaks
    170-176; 6% didn't raise HR
  - 12.11 12 @ 19.5 @ 6% (all reps), peaks 173-176 flat. One 210 spike
    after rep 10 when stepping off the belt = strap artifact
  - 19.11 12 @ 6% (plan 14), peaks 172-177 flat; one 218 spike after
    rep 9 = strap artifact
  - 03.12 (other gym's treadmill) 15 @ 19 → 18.9 @ 5%, 1:30 walk recovery
    @ 7 → 6.5; peaks 172-176 → 177-181 from rep 9; rep 16 skipped at
    HR >180. Short recovery drives the drift — keep 2' for hills
- Next: 14 @ 19.5 @ 6%, then 19.5 → 20 km/h or 6 → 7%.

## Bike

On the bike Dima is limited by **leg strength, not cardio** — he's a
runner; e.g. 26.09.2026 8×3:00 @ 212-227 W felt hard at only HR 133-152.

- Don't extrapolate FTP from HR. Realistic FTP ~205-215 W (20' @ 200 W in
  May 2026); Garmin has 178 W (set manually, Dec 2025).
- Set watts by RPE and actual power; use HR only as an upper cap.
- To raise cardio load without overloading legs, raise cadence (95-105).
