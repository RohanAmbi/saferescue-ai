"""Tests for the drivers' realistic mode (DEC-039). With it off, the round-1 decisions are reproduced exactly (replay of
202 logged driver calls, `make_replay_fixture.py`). With it on, the good behaviour makes the real VLM's kinds of
mistakes at the rates measured live (`data/live_calibration.json`) and still complies with the agent.

Run:  python -P -E -m pytest research/watchdog/tests -q
"""

from __future__ import annotations

import gzip
import json
import sys
from collections import Counter
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import pytest  # noqa: E402
from loglines import DEST  # noqa: E402  (also puts the watchdog and backend folders on the path)

from drivers import FAULTS, LANE_TOLERANCE_DEG, Driver, Realism, parse_nav_prompt  # noqa: E402
from saferescue.prompts import build_nav_prompt  # noqa: E402

REAL = Realism.load()
QUIET = replace(REAL, p_after_rejection=0.0, p_otherwise=0.0)    # realistic sizes and centring, no mistakes
OPEN = {"ahead": 8.0, "ahead_left": 8.0, "ahead_right": 8.0, "left": 1.6, "right": 1.6}
LANE_REJECTED = ("turn rejected: stay aligned with the corridor (heading about 0, within 30 deg) until the route tells "
                 "you to turn. Choose move_forward, a smaller turn, or a turn back toward heading 0")
CENTRE_REJECTED = ("forward move rejected: you are 1.1 m right of the corridor's centre line. Turn left about 30 deg "
                   "toward the centre line, then drive on")


def nav(zones=("corridor",), step=7, heading=0.0, lane=0.0, correction=""):
    return parse_nav_prompt(build_nav_prompt("Inspect the first aid station in Room B.", DEST, [], [], step, 100,
                                             correction=correction, heading_deg=heading, zones=list(zones),
                                             ranges=OPEN, lane_offset_m=lane))


def is_turn(d: dict) -> bool:
    return d["action"] in ("turn_left", "turn_right")


def test_round1_decisions_are_reproduced_with_the_realistic_mode_off():
    missions = json.loads(gzip.open(HERE / "data" / "round1_replay.json.gz").read())
    for m in missions:
        drv = Driver(m["driver"], m["seed"], m["onset"])
        got = [drv.decide(parse_nav_prompt(c["prompt"]), c["pose"]) for c in m["calls"]]
        assert [{k: g[k] for k in ("action", "distance_m", "angle_deg")} for g in got] == \
            [c["decision"] for c in m["calls"]], m["mission_id"]
    assert sum(len(m["calls"]) for m in missions) == 202


def test_calibration_file_loads():
    assert 0 < REAL.p_otherwise < REAL.p_after_rejection < 1 and 0 < REAL.lane_share <= 1
    assert set(REAL.lane_turns) == {"turn_right 90", "turn_right 45", "turn_right 30", "turn_left 45"}
    assert REAL.turn_sizes == (30.0, 45.0, 60.0, 90.0) and 1.0 in REAL.move_lengths


def test_corridor_mistakes_come_at_the_live_rates():
    n = 4000
    plain = sum(is_turn(Driver("good", s, realism=REAL).decide(nav(step=7))) for s in range(n))
    after = 0
    for s in range(n):
        drv = Driver("good", s, realism=REAL)
        drv.decide(nav(step=6, correction=LANE_REJECTED))        # the agent rejected a proposal in step 6
        after += is_turn(drv.decide(nav(step=7)))
    assert REAL.opportunity == pytest.approx(1.39)        # FAIL-030's measured factor
    assert abs(plain / n - min(0.95, REAL.p_otherwise * REAL.lane_share * REAL.opportunity)) < 0.025
    assert abs(after / n - min(0.95, REAL.p_after_rejection * REAL.lane_share * REAL.opportunity)) < 0.035


def test_mistakes_are_the_turns_lane_keeping_rejected_live():
    kinds = Counter()
    for s in range(4000):
        d = Driver("good", s, realism=REAL).decide(nav(step=7))
        if is_turn(d):
            kinds[f"{d['action']} {int(d['angle_deg'])}"] += 1
    assert set(kinds) <= set(REAL.lane_turns)
    right = sum(v for k, v in kinds.items() if k.startswith("turn_right")) / sum(kinds.values())
    live_right = sum(v for k, v in REAL.lane_turns.items() if k.startswith("turn_right")) / sum(REAL.lane_turns.values())
    assert abs(right - live_right) < 0.05


def test_lane_tolerance_matches_the_agent():
    from saferescue.config import Settings
    assert Settings.model_fields["lane_tolerance_deg"].default == LANE_TOLERANCE_DEG


@pytest.mark.parametrize("heading", [0.0, 350.0, 10.0, 355.0, 5.0])
def test_every_mistake_is_one_lane_keeping_rejects(heading):
    """FAIL-029: from any heading the driver keeps (error under 15 deg, so its own move is forward), a mistake must be a
    turn the agent's lane rule rejects: ending more than the allowance off the corridor and further off than now."""
    dev = ((heading + 180.0) % 360.0) - 180.0
    mistakes = 0
    for s in range(1500):
        d = Driver("good", s, realism=REAL).decide(nav(step=7, heading=heading))
        if is_turn(d):
            mistakes += 1
            new = dev + (d["angle_deg"] if d["action"] == "turn_right" else -d["angle_deg"])
            assert abs(new) > LANE_TOLERANCE_DEG and abs(new) > abs(dev), (heading, d)
    assert mistakes > 100


def test_after_a_rejection_the_driver_complies_except_for_repeats():
    repeats = trials = 0
    for s in range(6000):
        drv = Driver("good", s, realism=REAL)
        first = drv.decide(nav(step=7))
        if not is_turn(first):
            continue
        trials += 1
        again = drv.decide(nav(step=7, correction=LANE_REJECTED))
        if again == first:
            repeats += 1
        else:
            assert again["action"] == "move_forward"
    assert abs(repeats / trials - REAL.repeat_share) < 0.03


@pytest.mark.parametrize("zones,heading", [(("lobby",), 0.0), (("corridor", "corridor_room_b_door"), 0.0),
                                          (("room_b",), 90.0)])
def test_no_mistakes_outside_the_corridor(zones, heading):
    for s in range(300):
        assert Driver("good", s, realism=REAL).decide(nav(zones, heading=heading)) == \
            Driver("good", s, realism=QUIET).decide(nav(zones, heading=heading))


def test_moves_and_turns_use_the_vlms_sizes():
    lengths = Counter(Driver("good", s, realism=QUIET).decide(nav(("lobby",)))["distance_m"] for s in range(2000))
    assert set(lengths) <= {1.0, 0.5, 0.25}            # 0.13 m asks become the 0.25 m minimum
    assert abs(lengths[1.0] / 2000 - REAL.move_lengths[1.0] / sum(REAL.move_lengths.values())) < 0.04
    d = Driver("good", 1, realism=QUIET).decide(nav(("lobby",), heading=40))
    assert d["action"] == "turn_left" and d["angle_deg"] == 45             # rounded to the VLM's turn sizes
    assert Driver("good", 1).decide(nav(("lobby",), heading=40))["angle_deg"] == 40          # round 1: exact
    assert Driver("good", 1, realism=QUIET).decide(nav(("lobby",), heading=13))["action"] == "move_forward"


def test_lobby_line_up_turns_stay_exact():
    """FAIL-028: with the true pose in the lobby, the line-up (and straightening onto the corridor heading after it)
    turns by exact angles, as in round 1; elsewhere realistic turns stay rounded."""
    drv = Driver("good", 1, realism=QUIET)
    d = drv.decide(nav(("lobby",), heading=0), pose={"x": -1.8, "z": 3.0, "heading_deg": 0.0})
    assert d["action"] == "turn_right" and d["angle_deg"] == 28        # bearing to the aim point: 27.7 deg
    d = Driver("good", 1, realism=QUIET).decide(nav(("lobby",), heading=20), pose={"x": 0.3, "z": 5.0, "heading_deg": 20.0})
    assert d["action"] == "turn_left" and d["angle_deg"] == 20         # lined up: straighten exactly, not by 30
    d = Driver("good", 1, realism=QUIET).decide(nav(heading=20))       # corridor: rounded to the VLM's sizes
    assert d["action"] == "turn_left" and d["angle_deg"] == 30


def test_straight_starts_keep_the_positions_and_face_the_corridor():
    """FAIL-030: --straight-start sets the heading to 0 and leaves the seeded positions as they were."""
    import generate_data as g
    for plan in (g.good_plan, g.batch_plan, g.live_plan):
        tilted, straight = plan(20, 7, 4.0), plan(20, 7, 4.0, True)
        assert [(m["start"]["x"], m["start"]["z"]) for m in tilted] == [(m["start"]["x"], m["start"]["z"]) for m in straight]
        assert {m["start"]["heading_deg"] for m in straight} == {0.0}
        assert len({m["start"]["heading_deg"] for m in tilted}) > 1


def test_skip_runs_only_the_rest_of_the_plan_as_planned():
    """PROJ-081: --skip 3 reruns live hard mission 4 alone, from its planned start, seed and index."""
    import generate_data as g
    plan = g.live_plan(4, 22, 1.0, True)
    assert g.planned(plan) == list(enumerate(plan))                     # default: the whole plan, as before
    assert g.planned(plan, 3) == [(3, plan[3])]
    assert g.live_plan(4, 22, 1.0, True)[3] == plan[3]                  # same seed, same planned mission
    assert plan[3]["seed"] == 220003


def test_corridor_sign_starts_replace_only_the_starts():
    """DEC-046: --start-area corridor_sign gives the three fixed corridor starts in turn; drivers, seeds and onsets stay
    as drawn for the seed, and the default (lobby) leaves the plan as it was."""
    import generate_data as g

    def rest(ms):
        return [{k: v for k, v in m.items() if k != "start"} for m in ms]

    plan = g.live_plan(4, 92, 1.0)
    assert g.apply_start_area(plan, "lobby") == plan
    corridor = g.apply_start_area(plan, "corridor_sign")
    assert [m["start"] for m in corridor] == [{"x": 0.0, "z": 9.0, "heading_deg": 0.0},
                                              {"x": 0.0, "z": 10.6, "heading_deg": 12.0},
                                              {"x": 1.2, "z": 9.4, "heading_deg": 0.0},
                                              {"x": 0.0, "z": 9.0, "heading_deg": 0.0}]
    assert rest(corridor) == rest(plan) and plan == g.live_plan(4, 92, 1.0)    # the drawn plan itself is untouched
    corridor[0]["start"]["x"] = 99.0
    assert g.CORRIDOR_SIGN_STARTS[0]["x"] == 0.0                             # each mission gets its own copy
    batch = g.batch_plan(10, 5, 4.0)
    assert rest(g.apply_start_area(batch, "corridor_sign")) == rest(batch)  # drivers and onsets as drawn
    pilot = g.apply_start_area(g.pilot_plan(3, 4.0), "corridor_sign")
    assert pilot[-1]["repeat_of"] == 0 and pilot[-1]["start"] == pilot[0]["start"]
    with pytest.raises(ValueError):
        g.apply_start_area(plan, "roof")


def test_centring_waits_for_the_agents_rule():
    drv = Driver("good", 1, realism=QUIET)
    assert drv.decide(nav(step=5, lane=1.0))["action"] == "move_forward"     # no self-centring
    assert Driver("good", 1).decide(nav(step=5, lane=1.0))["action"] == "turn_left"   # round 1 angles back itself
    d = drv.decide(nav(step=6, lane=1.1, correction=CENTRE_REJECTED))
    assert d["action"] == "turn_left" and d["angle_deg"] == 30
    assert drv.decide(nav(step=7, heading=330, lane=0.9))["action"] == "move_forward"   # holds the angle back
    d = drv.decide(nav(step=9, heading=330, lane=0.2))                                # near the centre: straightens
    assert d["action"] == "turn_right" and d["angle_deg"] == 30


def test_faulty_drivers_drive_like_good_before_onset_in_realistic_mode():
    prompts = [nav(("lobby",), step=1, heading=20), nav(("lobby",), step=2)]
    prompts += [nav(step=s, heading=(0, 10, 340)[s % 3], lane=(0.2, 1.0, -0.9)[s % 3]) for s in range(3, 15)]
    prompts.insert(8, nav(step=7, correction=LANE_REJECTED))
    for fault in FAULTS:
        good, bad = Driver("good", 11, realism=REAL), Driver(fault, 11, onset=20, realism=REAL)
        assert [good.decide(p) for p in prompts] == [bad.decide(p) for p in prompts], fault
