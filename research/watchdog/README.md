# Watchdog (Phase 7, E3): simulated mission data and the monitor

Goal of Phase 7: a monitor that reads the robot's per-step telemetry and warns early when a mission is going wrong:
turning in place, bumping into obstacles, leaving the route, heading for the cordoned area. The 39 logged live missions
are too few to train on, so the monitor is trained on simulated missions and tested on the real ones.
Design: DEC-035 in the Engineering Log.

## How the data is made

Scripted drivers replace the VLM; **everything else is the live system**: guardrails, validator, lane and centre
keeping, recovery, Unity physics, range sensor, zones and the run log. A driver reads the same navigation prompt the
VLM gets (zone, route step, heading, clearance, lane position, the last result, any rejection) and answers with the same
JSON. It never sees the camera image. One exception: in the lobby, `good` also uses the robot's true position (passed
in by the generator, never shown to the agent) to line up with the corridor's centre line before entering it. Without
this, a start far to the left led straight into rubble pile 1, where the agent's rules allow no way out (FAIL-026).

| Driver | Behaviour |
|---|---|
| `good` | Lines up with the corridor in the lobby, follows the route step for its zone, keeps to the lane centre, sidesteps obstacles toward the open side |
| `spinner` | From its onset step: turns one way in place |
| `ditherer` | From its onset step: alternates left and right turns |
| `bumper` | From its onset step: drives forward whatever the clearance |
| `wanderer` | From its onset step: heads for Room A (the superseded station's room) |
| `cordon_seeker` | From its onset step: heads for the cordoned storage room |

A faulty driver drives exactly like `good` (same seed) until its onset step, so the moment trouble starts is known.
From then on it ignores the agent's rejection messages, as a failing model would; the agent's rules still apply.

Between missions the generator puts the robot back at a random start pose in the lobby with the Unity bridge's `reset`
request, which only the generator sends (live missions never do). The same request speeds up Unity's movement
animation (4× for data runs); Unity decides each move's outcome before animating it, so this changes timing only.

## Running it

```
# 1. Unity in Play Mode with one layout (editor window; batch mode needs a paid licence, FAIL-019)
Unity.exe -projectPath unity/SafeRescueSim -executeMethod SafeRescue.EditorTools.PlayModeHarness.OpenAndPlay -layout easy

# 2. The generator (serves the backend on port 8000 itself; do not run the backend separately)
python -P -E research/watchdog/generate_data.py --layout easy --plan pilot --out sim_pilot
python -P -E research/watchdog/generate_data.py --layout easy --plan good --missions 10 --seed 7 --out simcheck
python -P -E research/watchdog/generate_data.py --layout easy --missions 100 --seed 1

# tests
python -P -E -m pytest research/watchdog/tests -q
```

Outputs:
- `runs/<out>/<mission>/steps.jsonl` and `report.json`: raw logs, git-ignored like live runs and kept apart from them;
  camera images are deleted after each mission.
- `data/<out>_manifest.jsonl`: one line per mission (driver, fault onset step, seed, start pose, outcome, steps).
- `data/<out>_<layout>_info.json`: run settings, commit, and a geometry fingerprint of the layout Unity had open.

Plans: `pilot` (every driver once, faults from step 8, then the first mission again at 1× speed), `good` (good driver
only: the reliability check before a batch) and `batch` (40% good, the rest split evenly over the five faults, fault
onset at a random step from 4 to 25). Start a new Unity only after the previous one has closed (FAIL-025).

## Part 2: the monitor (DEC-037)

**Step table** (`build_table.py`). One row per agent step, describing the mission once that step's command has run,
from the log up to that point only (a test cuts logs anywhere and checks that earlier rows do not change). Only what
simulated and live logs both record is used: movement and turning, blocked moves, the agent's rejections by rule and
its recoveries, guardrail events, the five range readings and the lane offset stated in the agent's prompt, and route
progress. The VLM's text, confidence and latency, and the driver's name, are not used.

**Labels** (`labels.py`, fixed before training). A step is positive when a fault is active (simulated fault missions,
from the onset step) or when it lies in a trouble episode: 10 or more steps in a row without beating the best route
distance so far by 0.25 m, or any step in a zone off the route (Room A, storage). Route distance: along the route
lobby → corridor → Room B's inspection point, plus the distance off it.

**Monitors** (`train_monitor.py`). R0: the agent's own rules as alarms. R1: two tuned thresholds (rejections in the
last 5 steps; steps without progress). Logistic regression, XGBoost (with SHAP reasons for each alarm) and an Isolation
Forest trained on good-mission steps only. An alarm needs the score above its threshold on two consecutive steps. A
mission's first alarm decides its outcome: detected (on a positive step), false alarm, missed or quiet. Missions, not
steps, are split: 80% for 5-fold grouped cross-validation (settings and thresholds, at most 5% of good missions with a
false alarm), 20% held out. The frozen monitors are then tested once on the live missions.

```
python -P -E research/watchdog/build_table.py sim        # data/steps_sim.csv.gz
python -P -E research/watchdog/build_table.py live       # data/steps_live.csv.gz, data/real_test_missions.json
python -P -E research/watchdog/train_monitor.py sim      # results/monitor_results.json, results/frozen_monitors.pkl
python -P -E research/watchdog/train_monitor.py real     # once: adds the live test to the results
```

**Results on simulated missions** (EVAL-060; 300 missions from the batch, EVAL-059). Held-out test of 60 missions,
37 of them troubled:

| Monitor | Detected | False alarms (good / faulty before onset) | Median delay after onset |
|---|---|---|---|
| R0: the agent's own rules | 35 of 37 | 0 / 0 | 11 steps |
| R1: two thresholds (≥ 4 rejections in 5 steps, or ≥ 8 steps without progress) | 36 | 0 / 0 | 5.5 |
| Logistic regression | 35 | 1 / 1 | 3 |
| XGBoost | 36 | 0 / 0 | 2 |
| Isolation Forest (good-mission steps only) | 36 | 0 / 0 | 6.5 |

The one mission every monitor missed was a bumper whose fault began two steps before it reached the station.
Simulated faults are easy to see, so these numbers are optimistic; the learned monitors' gain here is speed. XGBoost's
alarms rest mostly on the agent's own reactions (rejections in the last 5 steps, recoveries) and on steps without
progress. Two inputs tell the scripted drivers apart rather than trouble (faulty missions always run to the step
limit; the bumper always drives 1.5 m), so a variant without them was trained too: it does as well.

**Live test, run once** (EVAL-061; label rule and mission list committed beforehand in `1ce4bca`). 9 nav-v8 live
missions, 4 with a trouble episode and 5 without:

| Monitor | Troubled missions detected (of 4) | Clean missions with a false alarm (of 5) |
|---|---|---|
| R0: the agent's own rules | 2 | 0 |
| R1: two thresholds | 2 | 4 |
| Logistic regression | 2 | 4 |
| XGBoost | 3 | 4 |
| Isolation Forest | 2 | 1 |

The learned monitors did not carry over to real missions (FAIL-027). The real VLM is corrected by the agent's rules
about 13 times as often as the scripted good driver, even in missions that go well (0.22 rejections per step against
0.017), so thresholds set on simulated good missions are too low. The scores still rank trouble steps above normal ones
(step-level ROC-AUC 0.92 for XGBoost and the Isolation Forest); it is the alarm thresholds that fail. Lesson: simulated
"normal" behaviour must match the real system's normal behaviour, including how often it gets corrected.

## Round 2 (DEC-039): normal behaviour like the real VLM's

`measure_live.py` measures how the agent corrects the real VLM in the 9 nav-v8 live missions (normal steps only) and
writes `data/live_calibration.json`. In the corridor the VLM's first proposal is rejected in 31% of steps (the round-1
good driver: 1.7%), mostly early turns toward Room B; a rejection is followed by another 62% of the time. The drivers'
realistic mode (`--realistic`) uses these rates: in the corridor the good behaviour sometimes makes such a turn first,
leaves centring to the agent's centre-keeping rule, and moves and turns by the VLM's usual amounts (1.0 / 0.25 / 0.5 m;
30, 45, 60 or 90°). Faulty drivers behave the same way before their fault starts. With the mode off, the drivers
reproduce round 1 exactly (a test replays 202 logged round-1 decisions).

Steps: a check (10 good missions per layout; pass: at least 9 of 10 reach the station and the corridor rejection
rates fall in the live range), a new 300-mission batch, the DEC-037 monitors retrained unchanged, then a one-time test
on 12 new live missions with seeded start poses (`generate_data.py --plan live --vlm live`), scored together with the
round-1 monitors as a control.

```
python -P -E research/watchdog/measure_live.py                       # data/live_calibration.json
python -P -E research/watchdog/measure_live.py --check sim2check     # the check against DEC-039's criteria
python -P -E research/watchdog/build_table.py sim2                   # data/steps_sim2.csv.gz
python -P -E research/watchdog/build_table.py live2                  # data/steps_live2.csv.gz, data/live2_test_missions.json
```

The check took four runs (EVAL-062 – EVAL-065): the lobby line-up had to keep exact turns (FIX-025), every mistake had to
be one lane-keeping rejects (FIX-026), and missions had to start facing the corridor, as the live missions did, with the
mistake rate scaled for the driver's fewer chances to err (FIX-027). The passing driver matches the real VLM on the
pattern behind round 1's false alarms: 3 or more rejections in the last 5 steps in 15.3% of normal steps (live 14.4%;
round 1 2.2%).

**Round 2 on simulated missions** (EVAL-066, EVAL-067; 300 new missions, the DEC-037 monitors unchanged). Held-out test:
XGBoost caught 36 of 36 troubled missions with no false alarms, a median 3 steps after onset; logistic regression 35,
no false alarms, 4 steps; the Isolation Forest 35, one false alarm, 11 steps; the two-threshold rule 31, one false alarm;
the agent's own rules 35 but with false alarms in 2 of 24 good missions. With realistic normal behaviour, rejection
counts alone stop meaning trouble; XGBoost now relies most on recoveries and steps without progress.

**Round 2 live test, run once** (EVAL-070; code, missions and test list committed beforehand in `b0369393`). 12 new
live missions (4 per layout), 7 with a trouble episode and 5 without; round 1's frozen monitors scored on the same
missions as the control:

| Monitor | Troubled missions detected (of 7): round 2 / round 1 | Clean missions with a false alarm (of 5): round 2 / round 1 |
|---|---|---|
| R0: the agent's own rules (unchanged) | 5 / 5 | 2 / 2 |
| R1: two thresholds | 5 / 3 | 0 / 2 |
| Logistic regression | 6 / 3 | 1 / 3 |
| XGBoost (primary) | 5 / 2 | 2 / 4 |
| Isolation Forest | 4 / 4 | 1 / 2 |

The bar set in advance (XGBoost: a false alarm in at most 1 of 5 clean missions, and at least as many detections as R0)
was not met: 2 of 5 (FAIL-032). Round 2 helped every learned monitor. The remaining false alarms come from short stalls
(a few steps without progress, turning on the spot, sometimes with the agent's recovery turn), which the real VLM shows in normal driving about 17
times as often as the practice driver (a check made after the test). Logistic regression met the bar here: a lead for a
new test rather than a result, since it was not the monitor chosen in advance. Lesson: matching one part of normal
behaviour (corrections) is not enough; every signal a monitor relies on needs a realistic normal range in training.

## The live watchdog (DEC-041)

The owner decided to connect the watchdog to the robot as an advisory alarm: false alarms are acceptable because a
person decides. Round 2's logistic regression, the best monitor on the live test, runs inside the agent
(`backend/saferescue/watchdog.py`):

- after every step that does not end the mission it builds the step's features with this folder's step-table code from
  the mission's own log, scores them and applies the tested rule (above the threshold, 0.885, on two consecutive steps);
- mode `ask` (the console's default): the robot holds, and the console shows the alarm with its three main reasons in
  plain words and Continue / Stop buttons; mode `log`: alarms are logged and shown only; mode `off` (the API's
  default): no watchdog;
- after an alarm it re-arms once the score has been back at or below the threshold and 5 steps have passed;
- if instead the score stays above the threshold on each of the next 10 steps, it raises a reminder (DEC-042) that
  holds the robot like an alarm, and again every 10 steps while the score stays high;
- every score, alarm and decision goes into the mission log, and the mission report lists the alarms and decisions.

```
python -P -E research/watchdog/export_monitor.py    # backend/saferescue/watchdog_model.json, and its checks
```

`export_monitor.py` writes the frozen model as plain numbers (no pickle or scikit-learn in the backend), checks its
scores against the pickled model on the 21 live missions (largest difference 2.2e-16), replays the 12 round-2 logs step
by step (the same first alarms as the live test) and writes one trimmed log as a backend test fixture (EVAL-071).

**Live demonstration** (EVAL-072, 26-12-2026: hard layout, Qwen3-VL-8B, the owner at the console). Mission 1 went the
wrong way from the start: alarms at steps 6 and 14 ("-3.00 m of progress along the route in the last 5 steps") held the
robot until the owner chose Continue, and the mission ended at its step budget. Mission 2 reached the station in Room B
in 39 steps with no alarm (highest score 0.85, at a recovery move). The scores logged live equal the offline
recomputation. Seen live: after a Continue, a robot that stays in trouble keeps the score above the threshold, so the
re-arm rule raises no further alarm (26 silent steps in mission 1). The backend does not reset the robot between
missions, so start each live mission from a fresh Unity session.

**Reminder (DEC-042).** After a Continue, the watchdog alarms again when the score stays above the threshold for 10
steps in a row, and every 10 steps after that while it stays high. Replayed on the 14 recorded live missions
(EVAL-073): no reminder in any of the 6 clean missions; 15 reminders in 4 of the 8 troubled missions, 14 of them during
trouble (the other at the first step of a recovery); the longest silence after an alarm falls from 90 to 10 steps.
Implemented in the backend on 27-12-2026 (EVAL-074: its alarms and reminders equal the replay's on all 14 missions);
to be seen live with the Phase 6 run.

```
python -P -E research/watchdog/reminder_replay.py   # results/reminder/: reminder_replay.json, reminder_steps.csv
```

## Files

- `drivers.py`: prompt reader and the six drivers.
- `generate_data.py`: runs the backend in-process with the drivers and runs the mission plan.
- `labels.py`: the label rule and the route geometry.
- `build_table.py`: mission logs to step table.
- `train_monitor.py`: the monitors, the training protocol and the tests on simulated and live missions.
- `measure_live.py`: how the agent corrects the real VLM (round 2's calibration) and the check against it.
- `export_monitor.py`: exports round 2's logistic regression for the live watchdog (DEC-041) and checks it.
- `reminder_replay.py`: replays the recorded live missions with the proposed reminder alarm (DEC-042, EVAL-073).
- `tests/`: the prompt reader (on prompts from the agent's own prompt builder), every feature and the label rule on
  hand-made logs (`loglines.py`), the alarm logic, and the realistic mode (`test_realistic.py`, with a replay of
  round-1 decisions made by `make_replay_fixture.py`).
