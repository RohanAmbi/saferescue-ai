"""Tests for the step table (DEC-037): each feature on a small known log, no look-ahead, and the reading of real log
messages. Logs come from `loglines.py` (the agent's own messages and prompt builder).

Run:  python -P -E -m pytest research/watchdog/tests -q
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from loglines import REJECT, header, path_log, step, write_log  # noqa: E402

from build_table import FEATURES, features, mission_rows, read_steps, rejection_rule  # noqa: E402


def known_log() -> list[str]:
    """Seven corridor steps: two moves (the second stopped short by a cone), an obstructed move, three turns in place
    (turn-first, lane-keeping and three-rule rejections; a guardrail block; the last turn by the recovery policy),
    then a forward move on the centre line."""
    return [*header(),
            *step(1, (0, 10, 0), (0, 11, 0), executed=1.0, lane=-0.4),
            *step(2, (0, 11, 0), (0, 11.3, 0), status="limited", executed=0.3, obstacle="Cone_2"),
            *step(3, (0, 11.3, 0), (0, 11.3, 0), status="obstructed", executed=0.0, obstacle="Cone_2"),
            *step(4, (0, 11.3, 0), (0, 11.3, 30), "turn_right", executed=30, rejections=["turn_first"]),
            *step(5, (0, 11.3, 30), (0, 11.3, 330), "turn_left", executed=60, rejections=["lane"], guardrails=1),
            *step(6, (0, 11.3, 330), (0, 11.3, 0), "turn_right", executed=30, source="recovery_policy",
                  rejections=["no_progress", "dither", "other"]),
            *step(7, (0, 11.3, 0), (0, 12.3, 0), executed=1.0, lane=0.0)]


def column(rows, name):
    return [r[name] for r in rows]


@pytest.fixture
def rows():
    return features(read_steps(known_log()))


def test_movement(rows):
    assert column(rows, "moved_m") == pytest.approx([1.0, 0.3, 0, 0, 0, 0, 1.0])
    assert rows[2]["net_disp_5"] == pytest.approx(1.3)      # after step 3 vs the start
    assert rows[6]["net_disp_5"] == pytest.approx(1.0)      # after step 7 vs after step 2
    assert rows[6]["net_disp_10"] == pytest.approx(2.3)     # vs the start


def test_turning(rows):
    assert column(rows, "turn_abs_deg") == pytest.approx([0, 0, 0, 30, 60, 30, 0])
    # reset by moves longer than 0.05 m (steps 1, 2, 7); the obstructed move (step 3) neither resets nor adds
    assert column(rows, "turned_in_place_deg") == pytest.approx([0, 0, 0, 30, 90, 120, 0])
    assert rows[4]["net_turn_6"] == pytest.approx(30)       # +30 - 60
    assert rows[5]["net_turn_6"] == pytest.approx(0)        # +30 - 60 + 30
    assert column(rows, "reversals_6") == [0, 0, 0, 0, 1, 2, 2]


def test_blocking(rows):
    assert column(rows, "blocked") == [0, 1, 1, 0, 0, 0, 0]  # limited by an obstacle counts, as in the agent
    assert rows[4]["blocked_5"] == 2 and rows[6]["blocked_5"] == 1
    assert column(rows, "obstructed_streak") == [0, 0, 1, 0, 0, 0, 0]


def test_interventions(rows):
    assert rows[3]["rej_turn_first"] == 1 and rows[4]["rej_lane"] == 1
    assert (rows[5]["rej_no_progress"], rows[5]["rej_dither"], rows[5]["rej_other"]) == (1, 1, 1)
    assert column(rows, "rej_all") == [0, 0, 0, 1, 1, 3, 0]
    assert rows[6]["rej_all_5"] == 5 and rows[6]["rej_lane_5"] == 1 and rows[6]["rej_centre_5"] == 0
    assert column(rows, "recovery_5") == [0, 0, 0, 0, 0, 1, 1]
    assert column(rows, "guardrail") == [0, 0, 0, 0, 1, 0, 0] and rows[6]["guardrail_5"] == 1


def test_clearance_and_lane(rows):
    assert (rows[0]["clr_ahead"], rows[0]["clr_ahead_left"], rows[0]["clr_ahead_right"]) == (3.4, 1.2, 0.0)
    assert (rows[0]["clr_left"], rows[0]["clr_right"]) == (1.6, 0.0)
    assert rows[0]["lane_offset_abs"] == pytest.approx(0.4)
    assert math.isnan(rows[1]["lane_offset_abs"])           # not stated in this step's prompt
    assert rows[6]["lane_offset_abs"] == 0.0                # "on the corridor's centre line"


def test_route_progress(rows):
    # route distance on the corridor's centre line: 20.25 - z along the corridor, plus 8.7 m into Room B
    assert column(rows, "route_dist") == pytest.approx([17.95, 17.65, 17.65, 17.65, 17.65, 17.65, 16.65])
    assert column(rows, "new_best") == [1, 1, 0, 0, 0, 0, 1]  # step 2 gains 0.3 m: at least 0.25, so it counts
    assert column(rows, "since_best") == [0, 0, 1, 2, 3, 4, 0]
    assert rows[5]["route_gain_5"] == pytest.approx(0.3)    # after step 1 -> after step 6
    assert rows[6]["route_gain_10"] == pytest.approx(2.3)
    assert set(column(rows, "route_step")) == {1} and set(column(rows, "off_route")) == {0}


def test_off_route_zone():
    lines = [*header(), *step(1, (-3, 16, 270), (-4, 16, 270), executed=1.0, zones=("corridor",),
                              zones_after=("corridor", "room_a")),
             *step(2, (-4, 16, 270), (-5, 16, 270), executed=1.0, zones=("corridor", "room_a"), zones_after=("room_a",))]
    rows = features(read_steps(lines))
    assert column(rows, "off_route") == [1, 1] and column(rows, "route_step") == [1, -1]


def test_no_look_ahead():
    """Cutting the log anywhere leaves every complete step's row unchanged."""
    lines = known_log()
    full = features(read_steps(lines))
    for cut in range(len(lines) + 1):
        part = features(read_steps(lines[:cut]))
        assert part == full[:len(part)], f"rows changed when the log was cut after line {cut}"


def test_no_look_ahead_on_a_long_wandering_log():
    poses = [(0, 2, 0)] + [(0.3 * math.sin(i), 2 + 0.4 * i, (i * 37) % 360) for i in range(1, 40)]
    lines = path_log(poses)
    full = features(read_steps(lines))
    assert len(full) == 39
    for cut in range(0, len(lines), 7):
        part = features(read_steps(lines[:cut]))
        assert part == full[:len(part)]


def test_rejection_rules_by_message():
    assert {rule: rejection_rule(msg) for rule, msg in REJECT.items()} == {r: r for r in REJECT}
    assert rejection_rule("no-progress check, rejected (1): turn rejected: you have turned 400 deg in place") == \
        "no_progress"


def test_steps_without_a_command_result_are_left_out():
    lines = known_log()[:-1]    # step 7's act line is missing (e.g. a bridge failure)
    assert [s.step for s in read_steps(lines)] == [1, 2, 3, 4, 5, 6]


def test_a_log_without_poses_gives_no_rows():
    lines = [line.replace('"pose"', '"no_pose"') for line in known_log()]
    assert features(read_steps(lines)) == []


def test_mission_rows_carry_meta_labels_and_every_feature(tmp_path):
    log = write_log(tmp_path, known_log())
    rows = mission_rows(log, {"mission": "m-test", "source": "unit", "layout": "easy", "driver": "spinner",
                              "onset": 4, "outcome": "stopped"})
    assert all(set(FEATURES) <= set(r) for r in rows)
    assert column(rows, "label") == [0, 0, 0, 1, 1, 1, 1]  # fault active from step 4; no 10-step stall here
    assert rows[0]["prompt_version"] == "nav-v8" and rows[0]["driver"] == "spinner"
