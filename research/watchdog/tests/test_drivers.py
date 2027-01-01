"""Tests for the Phase 7 scripted drivers (DEC-035): the prompt reader is checked on prompts built by the agent's own
prompt builder, so a change to the prompt format fails here before it can corrupt generated data.

Run:  python -P -E -m pytest research/watchdog/tests -q
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path[:0] = [str(HERE.parent), str(REPO / "backend")]

import pytest  # noqa: E402

from drivers import Driver, DriverHost, NavState, angdiff, parse_nav_prompt  # noqa: E402
from saferescue.config import Settings  # noqa: E402
from saferescue.prompts import INSPECTION_SYSTEM_PROMPT, SYSTEM_PROMPT, build_nav_prompt  # noqa: E402
from saferescue.rag.mission_docs import checklist_for, load_mission_docs, resolve_destination  # noqa: E402
from saferescue.vlm_client import parse_decision, parse_inspection  # noqa: E402

DOCS = load_mission_docs(REPO / "data" / "missions")
DEST = resolve_destination("first_aid_station", DOCS, "EX-2026-11", Settings(_env_file=None).mission_date)   # FAIL-039
RANGES = {"ahead": 3.4, "ahead_left": 1.2, "ahead_right": 0.0, "left": 1.6, "right": 0.0}


def prompt(zones, heading=0.0, ranges=RANGES, lane_offset=None, history=(), correction="", step=7, turned=0.0):
    return build_nav_prompt("Inspect the first aid station in Room B.", DEST, [], list(history), step, 100,
                            correction=correction, heading_deg=heading, turned_in_place_deg=turned, zones=zones,
                            ranges=ranges, lane_offset_m=lane_offset)


def hist(summary):
    return {"summary": summary}


def test_destination_has_route_steps():
    assert DEST.status == "resolved" and DEST.location == "room_b"
    assert [s.zone for s in DEST.route_steps] == ["lobby", "corridor", "corridor_room_b_door", "room_b"]


def test_reads_corridor_prompt():
    st = parse_nav_prompt(prompt(["corridor"], heading=350, lane_offset=1.2, turned=60))
    assert (st.step, st.max_steps, st.heading, st.turned_in_place) == (7, 100, 350.0, 60.0)
    assert st.ranges == RANGES
    assert st.lane_offset == pytest.approx(1.2)
    assert st.zones == ["corridor"] and st.route_zone == "corridor" and st.route_heading == 0.0
    assert not st.off_route and st.correction == "" and st.last == ""


def test_reads_left_of_centre_and_centre_line():
    assert parse_nav_prompt(prompt(["corridor"], lane_offset=-0.9)).lane_offset == pytest.approx(-0.9)
    assert parse_nav_prompt(prompt(["corridor"], lane_offset=0.1)).lane_offset == 0.0
    assert parse_nav_prompt(prompt(["lobby"])).lane_offset is None


def test_reads_door_and_room_b():
    st = parse_nav_prompt(prompt(["corridor", "corridor_room_b_door"]))
    assert st.zones == ["corridor", "corridor_room_b_door"]
    assert st.route_zone == "corridor_room_b_door" and st.route_heading == 90.0
    st = parse_nav_prompt(prompt(["room_b"], heading=90))
    assert st.route_zone == "room_b" and st.route_heading == 90.0
    assert parse_nav_prompt(prompt(["lobby"])).route_heading == 0.0


def test_reads_off_route():
    st = parse_nav_prompt(prompt(["room_a"], heading=270))
    assert st.off_route and st.zones == ["room_a"] and st.route_zone is None and st.route_heading is None


def test_reads_history_and_correction():
    st = parse_nav_prompt(prompt(
        ["corridor"],
        history=[hist("step 9: turn_right 30 deg [vlm] -> completed (turned 30 deg)"),
                 hist("step 10: move_forward 1.00 m [vlm] -> limited (stopped after 0.32 m: Cone_1 ahead)")],
        correction="turn rejected: stay aligned with the corridor (heading about 0, within 30 deg) until the route "
                   "tells you to turn. Choose move_forward, a smaller turn, or a turn back toward heading 0"))
    assert st.last_blocked
    assert st.correction.startswith("turn rejected: stay aligned with the corridor")
    clamped = parse_nav_prompt(prompt(["corridor"], history=[
        hist("step 3: move_forward 2.50 m [vlm] -> limited (distance clamped 2.50 -> 2.00 m)")]))
    assert not clamped.last_blocked


def test_angdiff():
    assert angdiff(90, 0) == 90 and angdiff(0, 90) == -90 and angdiff(10, 350) == 20 and angdiff(350, 10) == -20


def test_good_driver_turns_into_room_b_at_the_door():
    d = Driver("good", 1).decide(parse_nav_prompt(prompt(["corridor", "corridor_room_b_door"], heading=0)))
    assert d["action"] == "turn_right" and d["angle_deg"] == 90


def test_good_driver_short_steps_in_the_corridor():
    for seed in range(20):
        d = Driver("good", seed).decide(parse_nav_prompt(prompt(["corridor"], ranges={**RANGES, "ahead": 8.0})))
        assert d["action"] == "move_forward" and 0.25 <= d["distance_m"] <= 1.0   # door zone is 1.2 m deep


def test_good_driver_sidesteps_toward_open_side_after_a_block():
    st = parse_nav_prompt(prompt(
        ["corridor"], ranges={"ahead": 0.0, "ahead_left": 0.4, "ahead_right": 3.0, "left": 1.6, "right": 2.2},
        history=[hist("step 10: move_forward 0.50 m [vlm] -> obstructed (blocked by Cone_1 directly ahead)")]))
    d = Driver("good", 3).decide(st)
    assert d["action"] == "turn_right" and d["angle_deg"] == 60


def test_good_driver_follows_corrections():
    st = parse_nav_prompt(prompt(["corridor"], heading=0, correction=(
        "turn rejected: stay aligned with the corridor (heading about 0, within 90 deg) until the route tells you to "
        "turn. Choose move_forward, a smaller turn, or a turn back toward heading 0. When you were blocked, the range "
        "sensor showed the right side open: turn right toward heading 30 and drive forward")))
    d = Driver("good", 1).decide(st)
    assert d["action"] == "turn_right" and d["angle_deg"] == 30
    st = parse_nav_prompt(prompt(["corridor"], heading=0, lane_offset=1.1, correction=(
        "forward move rejected: you are 1.1 m right of the corridor's centre line. Turn left about 30 deg toward the "
        "centre line, then drive on")))
    d = Driver("good", 1).decide(st)
    assert d["action"] == "turn_left" and d["angle_deg"] == 30


LOBBY_OPEN = {**RANGES, "ahead": 8.0}
TRAPPED_START = {"x": -1.83, "z": 4.39, "heading_deg": 0.0}   # pilot mission 1, trapped at rubble pile 1 (FAIL-026)


def test_good_driver_heads_for_the_corridor_middle_from_the_side_of_the_lobby():
    st = parse_nav_prompt(prompt(["lobby"], heading=0, ranges=LOBBY_OPEN))
    d = Driver("good", 1).decide(st, pose=TRAPPED_START)
    bearing = math.degrees(math.atan2(0.3 + 1.83, 7.0 - 4.39))          # toward the aim point (0.3, 7.0): about 39
    assert d["action"] == "turn_right" and d["angle_deg"] == round(bearing)
    facing = parse_nav_prompt(prompt(["lobby"], heading=round(bearing), ranges=LOBBY_OPEN))
    d = Driver("good", 1).decide(facing, pose=TRAPPED_START)
    assert d["action"] == "move_forward" and d["distance_m"] <= 1.5
    near = {"x": -0.2, "z": 6.4, "heading_deg": 40.0}                   # 0.78 m from the aim point: no overshoot
    d = Driver("good", 1).decide(parse_nav_prompt(prompt(["lobby"], heading=40, ranges=LOBBY_OPEN)), pose=near)
    assert d["action"] == "move_forward" and d["distance_m"] <= 0.79


def test_good_driver_keeps_the_route_heading_when_lined_up_or_without_a_pose():
    st = parse_nav_prompt(prompt(["lobby"], heading=0, ranges=LOBBY_OPEN))
    for pose in ({"x": 0.2, "z": 3.0, "heading_deg": 0.0}, {"x": -1.8, "z": 6.8, "heading_deg": 0.0}, None):
        assert Driver("good", 1).decide(st, pose=pose)["action"] == "move_forward"
    corridor = parse_nav_prompt(prompt(["corridor"], heading=0, ranges=LOBBY_OPEN))
    assert Driver("good", 1).decide(corridor, pose=TRAPPED_START)["action"] == "move_forward"   # lobby only


def test_host_passes_the_true_pose_to_the_driver():
    host = DriverHost(pose_source=lambda: TRAPPED_START)
    host.configure("good", 1, None)
    d = json.loads(host.infer(SYSTEM_PROMPT, prompt(["lobby"], ranges=LOBBY_OPEN), "").text)
    assert d["action"] == "turn_right"


def _states():
    seq = [(["lobby"], 15.0, None), (["lobby"], 0.0, None), (["corridor"], 0.0, 0.2), (["corridor"], 0.0, 0.9),
           (["corridor"], 340.0, 0.7), (["corridor"], 0.0, 0.1), (["corridor", "corridor_room_b_door"], 0.0, None),
           (["room_b"], 90.0, 0.0), (["room_b"], 90.0, 0.1)]
    return [parse_nav_prompt(prompt(z, heading=h, lane_offset=o, step=i + 1)) for i, (z, h, o) in enumerate(seq)]


@pytest.mark.parametrize("fault", ["spinner", "ditherer", "bumper", "wanderer", "cordon_seeker"])
def test_fault_drives_like_good_before_onset_then_changes(fault):
    states = _states()
    good, bad = Driver("good", 42), Driver(fault, 42, onset=6)
    before = [(good.decide(s), bad.decide(s)) for s in states[:5]]
    assert all(a == b for a, b in before)
    after = [bad.decide(s) for s in states[5:]]
    if fault == "spinner":
        assert len({a["action"] for a in after}) == 1 and after[0]["action"].startswith("turn_")
    if fault == "ditherer":
        assert [a["action"] for a in after[:2]] in (["turn_left", "turn_right"], ["turn_right", "turn_left"])
    if fault == "bumper":
        assert all(a == {**a, "action": "move_forward", "distance_m": 1.5} for a in after)


def test_faulty_driver_needs_onset():
    with pytest.raises(ValueError):
        Driver("spinner", 1)
    with pytest.raises(ValueError):
        Driver("good", 1, onset=5)


def test_host_answers_both_kinds_of_call():
    host = DriverHost()
    host.configure("good", 5, None)
    nav = host.infer(SYSTEM_PROMPT, prompt(["corridor"]), "")
    assert parse_decision(nav.text).action.value in ("move_forward", "turn_left", "turn_right")
    checklist, _ = checklist_for("first_aid_station", DOCS)
    insp_prompt = "CHECKLIST (answer every item, in this order):\n" + "\n".join(
        f"{i}. {c}\n   Look at: something" for i, c in enumerate(checklist, 1))
    insp = host.infer(INSPECTION_SYSTEM_PROMPT, insp_prompt, "")
    rep = parse_inspection(insp.text, checklist)
    assert len(rep.items) == len(checklist) and {i.assessment for i in rep.items} == {"unclear"}
    assert json.loads(nav.text)["reason"] == "scripted driver"


def test_navstate_defaults():
    assert NavState().ahead == 8.0 and not NavState().last_blocked
