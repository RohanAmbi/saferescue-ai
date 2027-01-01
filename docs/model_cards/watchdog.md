# Model card: watchdog (behaviour monitor, logistic regression)

**Records:** DEC-035, DEC-037, DEC-039 (data, labels, monitors); DEC-041 (in the agent), DEC-042 (reminder); EVAL-067
(training), EVAL-070 (live test), EVAL-071 to EVAL-074 and EVAL-079 (in the agent, live); FAIL-027, FAIL-032 (limits).

## Model
- Median imputation with a missing-value indicator, then standard scaling, then logistic regression (C = 1.0, balanced
  classes, max_iter 5000): round 2 of Phase 7 (EVAL-067).
- File: `backend/saferescue/watchdog_model.json` (4,656 bytes; SHA-256 `2fd8a857…9ccfee1`), exported from the frozen
  model and equal to it to 2.2e-16 (EVAL-071). The backend scores it with numpy only; no pickle is loaded (DEC-041).
- Input: 40 features per step, built from the mission's own log: movement, turning, blocking, the agent's rejections
  and recoveries, clearance, route progress. No VLM text and no camera image (DEC-037).
- Output: a score from 0 to 1. An alarm comes when the score is above the threshold (0.8846) on two steps in a row,
  with its three largest reasons (weight × value) in plain words (DEC-041).
- Trained with scikit-learn 1.6.1 and numpy 2.2.5 on the laptop's CPU, 25-12-2026 (EVAL-067).

## Intended use
- An advisory alarm for the operator. In "ask" mode the robot holds at an alarm until the operator chooses Continue
  or Stop; in "log" mode alarms are only shown (DEC-041). A reminder comes if the score stays above the threshold for
  10 more steps (DEC-042).
- It never changes the agent's decisions; the operator decides. Off by default in the API; the console starts it at
  "ask".
- Out of scope: stopping the robot by itself (rejected, DEC-042).

## Training data
- 300 simulated missions in which scripted drivers take the VLM's place in the unchanged agent: 3 layouts, each with
  40 good missions and 12 of each of five faults (spinning, turning back and forth, bumping, going to the wrong room,
  heading for the cordon), faults starting at steps 4–25. The good driver is corrected by the agent about as often as
  the real VLM (DEC-035, DEC-039).
- 19,756 steps, 13,061 positive (EVAL-067). Labels, fixed before any training: a fault is active, or 10 or more steps
  without a new best route distance, or the robot is off the route (DEC-037).
- Split by mission, 240 / 60; 5-fold grouped cross-validation chose C and the threshold, allowing at most 5% of good
  missions to raise a false alarm (DEC-037).

## Evaluation
| Test | Result | Record |
|---|---|---|
| Held-out simulated missions (60; 36 troubled) | 97.2% detected; 0% false alarms on good missions; median delay 4 steps; step ROC-AUC 0.9954 | EVAL-067 |
| One-time live test (12 new missions; 7 troubled, 5 clean) | 6 of 7 detected; a false alarm in 1 of 5 clean missions; step ROC-AUC 0.967 | EVAL-070 |
| Live demonstration | true alarms at steps 6 and 14 of a mission going the wrong way; none in a clean mission | EVAL-072 |
| Live run, 28-12-2026 | alarms and reminders where predicted (4 of 4, 2 of 2); Stop ended the mission at once | EVAL-079 |

Round 2's monitor chosen in advance was XGBoost, and it failed its bar (FAIL-032). Logistic regression was chosen after
that test, as "an engineering choice for an advisory alarm, not a research claim" (DEC-041).

## Limitations
- It was chosen on the same live missions that measured it, so its live numbers are optimistic (DEC-041).
- Expect a false alarm in about 1 in 5 good missions, mostly while the real VLM pauses in place, which the practice
  driver rarely does (exploratory; EVAL-070). FAIL-032 is open and accepted; the round-3 fix is deferred (DEC-040).
- Trained on scripted drivers; round 1 did not carry over to the real VLM (FAIL-027).
- Labels come from a rule, and there were only 5 clean live missions, so one mission moves the false-alarm rate by 20
  points (EVAL-070).
- It sees telemetry only, so its reasons are not causes; one prompt version, three layouts, one destination (DEC-041).
- An operator who sees false alarms may learn to ignore them (DEC-041).

## Safety notes
- The owner accepted false alarms because a person decides on each one (DEC-041). The label rule, mission lists and
  file hashes were committed before each one-time test (EVAL-061, EVAL-070).

## Reproduce
From `research/watchdog/README.md`: `generate_data.py … --realistic --straight-start` (EVAL-066), `build_table.py`,
`train_monitor.py sim --table … --out-dir research/watchdog/results/round2` (EVAL-067), and `export_monitor.py` for the
JSON file. Tests: `python -P -E -m pytest research/watchdog/tests -q`.
