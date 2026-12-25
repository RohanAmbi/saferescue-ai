"""Tests for the alarm logic of the monitors (DEC-037): the two-step alarm rule, mission outcomes and delays, and the
threshold choice under the 5% false-alarm limit for good missions.

Run:  python -P -E -m pytest research/watchdog/tests -q
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from train_monitor import Missions, choose_threshold  # noqa: E402


def table(missions: dict[str, tuple[str, list[int]]]) -> Missions:
    """{mission: (driver, per-step labels)} -> Missions."""
    rows = [{"mission": m, "step": i + 1, "label": y, "driver": d, "layout": "easy"}
            for m, (d, labels) in missions.items() for i, y in enumerate(labels)]
    return Missions(pd.DataFrame(rows))


def test_an_alarm_needs_two_consecutive_steps():
    t = table({"m1": ("spinner", [0, 0, 0, 1, 1])})
    assert t.first_alarms(np.array([0, 1, 0, 1, 1], bool)).tolist() == [4]
    assert t.first_alarms(np.array([0, 1, 0, 1, 0], bool)).tolist() == [-1]
    assert t.first_alarms(np.array([0, 1, 0, 1, 0], bool), two_step=False).tolist() == [1]


def test_no_alarm_carries_over_between_missions():
    t = table({"m1": ("good", [0, 0, 0]), "m2": ("good", [0, 0, 0])})
    assert t.first_alarms(np.array([0, 0, 1, 1, 0, 0], bool)).tolist() == [-1, -1]


def test_outcomes_and_delay_from_the_first_alarm():
    t = table({"a": ("spinner", [0, 0, 1, 1, 1, 1]),   # onset at step 3
               "b": ("good", [0, 0, 0, 0]),
               "c": ("ditherer", [0, 0, 1, 1]),
               "d": ("good", [0, 0, 0])})
    over = np.array([0, 0, 0, 1, 1, 1] + [0, 1, 1, 0] + [0, 0, 0, 0] + [0, 0, 0], bool)
    out, delay = t.outcomes(t.first_alarms(over))
    assert out.tolist() == ["detected", "false_alarm", "missed", "quiet"]
    assert delay[0] == 2 and np.isnan(delay[1:]).all()        # alarm at step 5, onset at step 3
    s = t.summary(t.first_alarms(over))
    assert s["detection_rate"] == 0.5 and s["false_alarm_good"] == 0.5 and s["false_alarm_clean"] == 0.5


def test_alarm_inside_a_good_missions_trouble_episode_is_a_detection():
    t = table({"g": ("good", [0, 0, 1, 1, 1, 0])})
    out, delay = t.outcomes(t.first_alarms(np.array([0, 0, 0, 1, 1, 0], bool)))
    assert out.tolist() == ["detected"] and delay.tolist() == [2]


def test_threshold_keeps_good_false_alarms_within_five_percent():
    # 20 good missions: one scores 0.95 (allowed: 1/20 = 5%), one 0.9, the rest 0.1; 10 fault missions score 0.92
    # after onset. Only thresholds in [0.9, 0.92) detect every fault within the limit.
    rows = []
    for i in range(20):
        peak = 0.95 if i == 0 else (0.9 if i == 1 else 0.1)
        rows += [{"mission": f"g{i:02d}", "step": k + 1, "label": 0, "driver": "good", "layout": "easy", "score": s}
                 for k, s in enumerate([0.1, peak, peak, 0.1])]
    for i in range(10):
        rows += [{"mission": f"f{i:02d}", "step": k + 1, "label": y, "driver": "spinner", "layout": "easy", "score": s}
                 for k, (y, s) in enumerate(zip([0, 1, 1, 1], [0.1, 0.92, 0.92, 0.92]))]
    t = Missions(pd.DataFrame(rows))      # sorts rows by mission and step: scores travel with their rows
    th, summary = choose_threshold(t, t.df["score"].to_numpy(), two_step=True)
    assert summary["false_alarm_good"] <= 0.05
    assert summary["detection_rate"] == 1.0 and 0.9 <= th < 0.92
