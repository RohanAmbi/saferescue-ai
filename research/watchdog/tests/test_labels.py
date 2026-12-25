"""Tests for the label rule (DEC-037): route distance, new bests, and the rule on known cases. The FAIL-026 trap is a
trouble episode; the turn at Room B's door is not.

Run:  python -P -E -m pytest research/watchdog/tests -q
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from loglines import path_log, write_log  # noqa: E402

from build_table import mission_rows  # noqa: E402
from labels import new_bests, route_distance, route_step_index, step_labels, trouble  # noqa: E402

META = {"mission": "m-test", "source": "unit", "layout": "easy", "driver": "good", "onset": None, "outcome": "x"}


def zones(x: float, z: float) -> list[str]:
    if x > 2.5:
        return ["room_b"]
    if z < 8:
        return ["lobby"]
    return ["corridor", "corridor_room_b_door"] if z > 18.5 else ["corridor"]


def test_route_distance_along_and_off_the_route():
    assert route_distance(0, 0) == pytest.approx(28.95)          # 20.25 up the corridor + 8.7 into Room B
    assert route_distance(0, 20.25) == pytest.approx(8.7)
    assert route_distance(8.7, 20.25) == pytest.approx(0.0)
    assert route_distance(-1, 5) == pytest.approx(15.25 + 8.7 + 1)  # 1 m off the centre line
    assert route_distance(4, 22.25) == pytest.approx(4.7 + 2)       # in Room B, 2 m north of the route


def test_route_step_is_the_furthest_route_zone():
    assert route_step_index(["corridor", "corridor_room_b_door"]) == 2
    assert route_step_index(["corridor", "room_a"]) == 1
    assert route_step_index(["room_a"]) == -1 and route_step_index([]) == -1


def test_small_gains_add_up_to_a_new_best():
    assert new_bests([10 - 0.1 * i for i in range(1, 10)], 10.0) == [False, False, True] * 3


def test_a_stall_needs_ten_steps():
    nine, ten = [True] + [False] * 9 + [True], [True] + [False] * 10 + [True]
    assert not any(trouble(nine, [0] * len(nine)))
    assert trouble(ten, [0] * len(ten)) == [False] + [True] * 10 + [False]


def test_off_route_steps_are_trouble():
    assert trouble([True, True, True], [0, 1, 0]) == [False, True, False]


def test_fault_steps_are_positive_from_the_onset():
    steps, progress, off = list(range(1, 8)), [True] * 7, [0] * 7
    assert step_labels(steps, progress, off, onset=5) == [False] * 4 + [True] * 3
    assert step_labels(steps, progress, off) == [False] * 7


def test_fail_026_trap_is_an_episode(tmp_path):
    """The pilot's trapped good run (FAIL-026): up the corridor's west half to rubble pile 1, then turning and bumping
    in place until the step budget."""
    poses = [(-1.8, 4.4 + i, 0) for i in range(6)]
    for i in range(90):
        x, z, h = poses[-1]
        poses.append((x, z, (h + 30) % 360 if i % 3 else h))   # turns; every third step an obstructed move
    rows = mission_rows(write_log(tmp_path, path_log(poses, zones)), META)
    labels = [r["label"] for r in rows]
    assert len(labels) == 95 and labels[:5] == [0] * 5 and all(labels[5:])


def test_turn_at_room_b_door_is_not_an_episode(tmp_path):
    poses = [(0, 4 + i, 0) for i in range(17)] + [(0, 20.25, 0), (0, 20.25, 45), (0, 20.25, 90)]
    poses += [(x, 20.25, 90) for x in (1, 2, 3, 4, 5, 6, 7, 8, 8.7)]
    rows = mission_rows(write_log(tmp_path, path_log(poses, zones)), META)
    assert len(rows) == len(poses) - 1 and not any(r["label"] for r in rows)
    assert rows[-1]["route_step"] == 3 and rows[-1]["route_dist"] == pytest.approx(0.0)
