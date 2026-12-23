from datetime import date

from fakes import FakeRobot, ScriptedVLM, decision, image_aware_policy

from saferescue.agent.graph import AgentTools, run_mission
from saferescue.config import Settings
from saferescue.rag.mission_docs import load_mission_docs
from saferescue.run_logger import RunLogger
from saferescue.vlm_client import VLMError

S = Settings(_env_file=None)
DOCS = load_mission_docs(S.mission_doc_dir)


def tools(robot, vlm, **kw):
    return AgentTools(robot=robot, vlm=vlm, mission_docs=DOCS, settings=S,
                      logger=RunLogger(S.runs_dir, "test", enabled=False), today=date(2026, 11, 23), **kw)


def run(robot, vlm, exercise="EX-2026-11", instruction="Inspect the first-aid station", max_steps=20):
    return run_mission(tools(robot, vlm), "test", instruction, exercise, max_steps)


def test_successful_mission_driven_by_model_output():
    robot = FakeRobot(metres_to_goal=4.0)
    vlm = ScriptedVLM([decision("move_forward", 2.0)] * 2)
    rep = run(robot, vlm)
    assert rep["outcome"] == "succeeded"
    assert rep["destination"]["location"] == "room_b"
    assert rep["commands_from_model"] == 2 and rep["commands_from_recovery"] == 0
    assert [c.action.value for c in robot.commands] == ["move_forward", "move_forward"]
    assert "Room B" in vlm.calls[0] and "ROUTE NOW" in vlm.calls[0]   # nav-v7: zone step replaces the route hint


def test_feedback_reaches_next_prompt():
    robot = FakeRobot(metres_to_goal=3.0)
    vlm = ScriptedVLM([decision("turn_left", angle=30), decision("move_forward", 2.0), decision("move_forward", 1.0)])
    run(robot, vlm)
    assert "turn_left 30 deg [vlm] -> completed" in vlm.calls[1]


def test_conflicting_briefings_ask_for_clarification_without_moving():
    robot = FakeRobot()
    rep = run(robot, ScriptedVLM([]), exercise="EX-2026-12")
    assert rep["outcome"] == "needs_clarification" and robot.commands == [] and robot.captures == 0


def test_unknown_objective_needs_clarification():
    rep = run(FakeRobot(), ScriptedVLM([]), instruction="Inspect the cafeteria")
    assert rep["outcome"] == "needs_clarification"


def test_image_changes_decision_and_obstruction_recovery():
    # a wall is directly ahead at progress 0; the image-aware policy must turn first, then advance
    robot = FakeRobot(metres_to_goal=4.0, blocked_at=[0.0])
    rep = run(robot, ScriptedVLM([image_aware_policy] * 5))
    assert rep["outcome"] == "succeeded"
    assert robot.commands[0].action.value == "turn_right"
    assert robot.commands[1].action.value == "move_forward"


def test_forward_into_reported_obstacle_is_blocked_by_validator():
    robot = FakeRobot(metres_to_goal=2.0, blocked_at=[0.0])
    vlm = ScriptedVLM([decision("move_forward", 1.0), decision("move_forward", 1.0), decision("turn_left", angle=45),
                       decision("move_forward", 2.0)])
    rep = run(robot, vlm)
    assert rep["outcome"] == "succeeded"
    # second forward was rejected before reaching the robot, with the reason fed back to the model
    assert [c.action.value for c in robot.commands] == ["move_forward", "turn_left", "move_forward"]
    assert "previous forward move was obstructed" in vlm.calls[2]


def test_unparseable_output_retries_then_recovers():
    robot = FakeRobot(metres_to_goal=2.0)
    vlm = ScriptedVLM(["garbage", "still garbage", "nope", decision("move_forward", 2.0)])
    rep = run(robot, vlm)
    assert rep["outcome"] == "succeeded"
    assert rep["commands_from_recovery"] == 1
    assert "NOT ACCEPTED" in vlm.calls[1]


def test_vlm_outage_fails_safely_with_stop():
    robot = FakeRobot()
    rep = run(robot, ScriptedVLM([VLMError("timeout")] * 5))
    assert rep["outcome"] == "failed" and "VLM unavailable" in rep["reason"]
    assert robot.commands[-1].action.value == "stop"


def test_persistent_obstruction_fails():
    class AlwaysBlocked(FakeRobot):
        def _blocked(self):
            return True
    robot = AlwaysBlocked()
    script = []
    for _ in range(10):
        script += [decision("move_forward", 1.0), decision("turn_left", angle=20)]
    rep = run(robot, ScriptedVLM(script), max_steps=30)
    assert rep["outcome"] in ("failed", "stopped")


def test_step_budget_bounds_execution():
    robot = FakeRobot(metres_to_goal=100)
    rep = run(robot, ScriptedVLM([decision("turn_left", angle=30)] * 50), max_steps=5)
    assert rep["outcome"] == "stopped" and rep["steps"] == 5 and len(robot.commands) == 6  # 5 + safe stop


def test_premature_stop_is_not_success():
    robot = FakeRobot(metres_to_goal=4.0)
    rep = run(robot, ScriptedVLM([decision("stop"), decision("stop")]))
    assert rep["outcome"] == "stopped" and "stopped twice" in rep["reason"]


def test_disconnected_unity_fails_before_moving():
    rep = run(FakeRobot(connected=False), ScriptedVLM([]))
    assert rep["outcome"] == "failed" and "not connected" in rep["reason"]


# ---------------------------------------------------------------- inspection at the destination
from fakes import inspection  # noqa: E402


def test_arrival_triggers_vlm_inspection_with_canonical_checklist():
    robot = FakeRobot(metres_to_goal=2.0)
    vlm = ScriptedVLM([decision("move_forward", 2.0),
                       inspection("satisfactory", "satisfactory", "concern", "satisfactory")])
    rep = run(robot, vlm)
    insp = rep["inspection"]
    assert rep["outcome"] == "succeeded" and insp["status"] == "completed" and insp["source"] == "vlm"
    assert [i["assessment"] for i in insp["items"]] == ["satisfactory", "satisfactory", "concern", "satisfactory"]
    assert insp["items"][0]["item"] == "Station is visible and identifiable (red cross / label)"  # mission-doc wording kept
    assert "First-Aid Station Inspection Checklist" in insp["checklist_source"]
    assert insp["frame"].startswith("step_") or insp["frame"] == ""  # logger disabled in unit tests
    assert "CHECKLIST" in vlm.calls[-1] and "4. Cabinet appears intact" in vlm.calls[-1]
    assert robot.captures == 2  # 1 navigation frame + 1 fresh frame taken for the inspection


def test_inspection_retries_then_reports_unavailable_without_failing_mission():
    robot = FakeRobot(metres_to_goal=2.0)
    vlm = ScriptedVLM([decision("move_forward", 2.0), "not json", '{"items": "nope"}', "still not json"])
    rep = run(robot, vlm)
    assert rep["outcome"] == "succeeded"
    assert rep["inspection"]["status"] == "unavailable" and rep["inspection"]["error"]
    assert "NOT ACCEPTED" in vlm.calls[2]


def test_inspection_vlm_outage_is_unavailable():
    robot = FakeRobot(metres_to_goal=2.0)
    rep = run(robot, ScriptedVLM([decision("move_forward", 2.0)] + [VLMError("timeout")] * 3))
    assert rep["outcome"] == "succeeded" and rep["inspection"]["status"] == "unavailable"


def test_missing_answers_become_unclear_and_synonyms_normalised():
    robot = FakeRobot(metres_to_goal=2.0)
    rep = run(robot, ScriptedVLM([decision("move_forward", 2.0), inspection("OK", "blocked")]))
    got = [i["assessment"] for i in rep["inspection"]["items"]]
    assert got == ["satisfactory", "concern", "unclear", "unclear"]
    assert rep["inspection"]["items"][3]["note"] == "no answer from model"


def test_no_checklist_means_inspection_not_required():
    robot = FakeRobot(goal_zone="room_b", metres_to_goal=2.0)
    rep = run(robot, ScriptedVLM([decision("move_forward", 2.0)]), instruction="Inspect Room B")
    assert rep["outcome"] == "succeeded" and rep["inspection"]["status"] == "not_required"


def test_failed_mission_has_no_inspection():
    rep = run(FakeRobot(), ScriptedVLM([VLMError("down")] * 5))
    assert rep["outcome"] == "failed" and rep["inspection"] == {"status": "not_reached"}


# ---------------------------------------------------------------- no-progress check (DEC-013, FAIL-015)
def test_prompt_shows_heading_and_turning_in_place():
    robot = FakeRobot(metres_to_goal=2.0)
    vlm = ScriptedVLM([decision("turn_right", angle=90), decision("turn_right", angle=90), decision("move_forward", 2.0)])
    run(robot, vlm)
    assert "ROBOT STATE: heading 0 deg" in vlm.calls[0] and "turned" not in vlm.calls[0]
    assert "turned 180 deg in place since your last forward move" in vlm.calls[2]


def test_turn_after_full_rotation_is_rejected_and_model_moves_forward():
    robot = FakeRobot(metres_to_goal=2.0)
    vlm = ScriptedVLM([decision("turn_right", angle=90)] * 5 + [decision("move_forward", 2.0)])
    rep = run(robot, vlm)
    assert rep["outcome"] == "succeeded" and rep["no_progress_rejections"] == 1
    assert [c.action.value for c in robot.commands] == ["turn_right"] * 4 + ["move_forward"]  # 5th turn never ran
    assert "already looked all the way around" in vlm.calls[4]
    assert "turn rejected: you have turned 360 deg in place" in vlm.calls[5]


def test_persistent_turning_falls_back_to_forward_probe():
    robot = FakeRobot(metres_to_goal=2.5)
    vlm = ScriptedVLM([decision("turn_right", angle=90)] * 7 + [decision("move_forward", 2.0)])
    rep = run(robot, vlm)
    assert rep["outcome"] == "succeeded" and rep["no_progress_rejections"] == 3
    assert rep["commands_from_recovery"] == 1
    probe = robot.commands[4]
    assert probe.action.value == "move_forward" and probe.distance_m == S.recovery_forward_m


def test_forward_move_resets_the_turn_counter():
    robot = FakeRobot(metres_to_goal=3.0)
    script = [decision("turn_right", angle=90)] * 3 + [decision("move_forward", 1.0), decision("turn_left", angle=90),
                                                       decision("move_forward", 2.0)]
    rep = run(robot, ScriptedVLM(script))
    assert rep["outcome"] == "succeeded" and rep["no_progress_rejections"] == 0
    assert robot.commands[4].action.value == "turn_left"


# ---------------------------------------------------------------- dithering (DEC-015, EVAL-023)
def _dither(n):
    return [decision("turn_left" if i % 2 == 0 else "turn_right", angle=45) for i in range(n)]


def test_turning_back_and_forth_is_rejected_and_model_moves_forward():
    robot = FakeRobot(metres_to_goal=2.0)
    vlm = ScriptedVLM(_dither(5) + [decision("move_forward", 2.0)])
    rep = run(robot, vlm)
    assert rep["outcome"] == "succeeded" and rep["no_progress_rejections"] == 1
    assert [c.action.value for c in robot.commands] == ["turn_left", "turn_right"] * 2 + ["move_forward"]
    assert "turning back and forth" in vlm.calls[4]                      # state line after 4 turns
    assert "turned back and forth 4 times without moving" in vlm.calls[5]  # correction after the rejected 5th turn


def test_persistent_dithering_falls_back_to_forward_probe():
    robot = FakeRobot(metres_to_goal=2.5)
    vlm = ScriptedVLM(_dither(7) + [decision("move_forward", 2.0)])
    rep = run(robot, vlm)
    assert rep["outcome"] == "succeeded" and rep["commands_from_recovery"] == 1
    probe = robot.commands[4]
    assert probe.action.value == "move_forward" and probe.distance_m == S.recovery_forward_m


def test_one_sided_turning_is_not_dithering():
    # turning steadily one way (net +180 deg after 4 turns of 45) is looking around, not dithering
    robot = FakeRobot(metres_to_goal=2.0)
    vlm = ScriptedVLM([decision("turn_right", angle=45)] * 4 + [decision("turn_right", angle=45), decision("move_forward", 2.0)])
    rep = run(robot, vlm)
    assert rep["no_progress_rejections"] == 0
    assert [c.action.value for c in robot.commands] == ["turn_right"] * 5 + ["move_forward"]


class _WallAfterTurnsRobot(FakeRobot):
    """Forward is obstructed exactly once: the first forward attempt after the robot has turned 4 times."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.turns = 0
        self.obstructed_once = False

    def move(self, cmd):
        from saferescue.schemas import MoveResult
        if cmd.action.value in ("turn_left", "turn_right"):
            self.turns += 1
        if cmd.action.value == "move_forward" and self.turns >= 4 and not self.obstructed_once:
            self.obstructed_once = True
            self.commands.append(cmd)
            return MoveResult(command_id=cmd.command_id, status="obstructed", requested=cmd.distance_m,
                              message="blocked by Wall", obstacle="Wall", zones=self.zones())
        return super().move(cmd)


def test_obstruction_after_dithering_allows_a_turn_no_deadlock():
    # FAIL-017: after back-and-forth turning, a forward move hit a wall; the validator then required a turn while the
    # dithering rule refused one. After an obstruction, turning must be allowed again.
    robot = _WallAfterTurnsRobot(metres_to_goal=2.0)
    vlm = ScriptedVLM(_dither(4) + [decision("move_forward", 1.0), decision("turn_left", angle=45),
                                    decision("move_forward", 2.0)])
    rep = run(robot, vlm)
    assert rep["outcome"] == "succeeded" and rep["no_progress_rejections"] == 0 and rep["commands_from_recovery"] == 0
    assert [c.action.value for c in robot.commands] == ["turn_left", "turn_right"] * 2 + ["move_forward", "turn_left", "move_forward"]


# ---------------------------------------------------------------- superseded locations (DEC-016, EVAL-027)
def test_overridden_location_is_named_as_not_the_target():
    # EX-2026-11 moves the station from Room A (site directory) to Room B (briefing); the prompt must say so
    vlm = ScriptedVLM([decision("move_forward", 2.0)] * 2)
    run(FakeRobot(metres_to_goal=4.0), vlm)
    assert "NOT THE TARGET: the first aid station in Room A is out of date" in vlm.calls[0]
    assert "TARGET: first aid station in Room B" in vlm.calls[0]


def test_no_not_the_target_line_without_an_override():
    # without an exercise the site directory's Room A is the target and nothing is overridden
    vlm = ScriptedVLM([decision("move_forward", 2.0)] * 2)
    rep = run(FakeRobot(goal_zone="ip_first_aid_a", metres_to_goal=4.0), vlm, exercise=None)
    assert rep["destination"]["location"] == "room_a"
    assert "NOT THE TARGET" not in vlm.calls[0]


# ---------------------------------------------------------------- zone awareness (DEC-017, EVAL-028)
def test_prompt_says_which_zone_the_robot_is_in():
    vlm = ScriptedVLM([decision("move_forward", 2.0)] * 2)
    rep = run(FakeRobot(metres_to_goal=4.0), vlm)
    assert "YOU ARE IN: the lobby (NOT the target room; the target is in Room B)." in vlm.calls[0]
    assert "YOU ARE IN: the main corridor" in vlm.calls[1]
    assert rep["zone_awareness"] is True


def test_zone_awareness_can_be_switched_off():
    off = Settings(_env_file=None, nav_zone_awareness=False)
    vlm = ScriptedVLM([decision("move_forward", 2.0)] * 2)
    t = AgentTools(robot=FakeRobot(metres_to_goal=4.0), vlm=vlm, mission_docs=DOCS, settings=off,
                   logger=RunLogger(off.runs_dir, "test", enabled=False), today=date(2026, 11, 23))
    rep = run_mission(t, "test", "Inspect the first-aid station", "EX-2026-11", 20)
    assert "YOU ARE IN" not in vlm.calls[0] and rep["zone_awareness"] is False


def test_location_line_marks_wrong_and_target_rooms():
    from saferescue.prompts import location_line
    from saferescue.schemas import DestinationResolution
    d = DestinationResolution(status="resolved", entity="first_aid_station", location="room_b", inspection_point="ip_first_aid_b")
    assert location_line(["room_a", "ip_first_aid_a"], d) == "YOU ARE IN: Room A (NOT the target room; the target is in Room B)."
    assert location_line(["room_b"], d) == "YOU ARE IN: Room B (this IS the target room: find the target inside it)."
    assert location_line([], d) == ""


# ---------------------------------------------------------------- route steps (DEC-020, EVAL-030/031)
def _dest_with_steps():
    from saferescue.rag.mission_docs import resolve_destination
    return resolve_destination("first_aid_station", DOCS, "EX-2026-11", date(2026, 11, 23))


def test_route_steps_come_from_the_briefing():
    d = _dest_with_steps()
    assert [s.zone for s in d.route_steps] == ["lobby", "corridor", "room_b"]


def test_route_step_is_chosen_by_zone_deterministically():
    from saferescue.prompts import route_step_line
    d = _dest_with_steps()
    assert route_step_line(["lobby"], d).startswith("ROUTE NOW (you are in the lobby): Leave the lobby")
    assert "(you are in the main corridor)" in route_step_line(["corridor", "lobby"], d)      # boundary: furthest step
    assert "(you are in Room B)" in route_step_line(["corridor", "room_b"], d)
    assert route_step_line(["room_a", "ip_first_aid_a"], d) == \
        "ROUTE NOW: you are off the route (in Room A). Go back to the main corridor."
    assert route_step_line(["lobby"], d) == route_step_line(["lobby"], d)                      # same zone, same text
    assert route_step_line([], d) == ""


def test_prompt_shows_current_step_instead_of_whole_route_hint():
    vlm = ScriptedVLM([decision("move_forward", 2.0)] * 2)
    rep = run(FakeRobot(metres_to_goal=4.0), vlm)
    assert "ROUTE NOW (you are in the lobby)" in vlm.calls[0] and "ROUTE HINT" not in vlm.calls[0]
    assert "ROUTE NOW (you are in the main corridor)" in vlm.calls[1]
    assert rep["route_steps"] is True


def test_route_steps_off_falls_back_to_route_hint():
    off = Settings(_env_file=None, nav_route_steps=False)
    vlm = ScriptedVLM([decision("move_forward", 2.0)] * 2)
    t = AgentTools(robot=FakeRobot(metres_to_goal=4.0), vlm=vlm, mission_docs=DOCS, settings=off,
                   logger=RunLogger(off.runs_dir, "test", enabled=False), today=date(2026, 11, 23))
    rep = run_mission(t, "test", "Inspect the first-aid station", "EX-2026-11", 20)
    assert "ROUTE HINT (from site directory)" in vlm.calls[0] and "ROUTE NOW" not in vlm.calls[0]
    assert "YOU ARE IN: the lobby" in vlm.calls[0]          # zone awareness is independent of route steps
    assert rep["route_steps"] is False


def test_destination_without_route_steps_uses_route_hint():
    # no exercise: the site directory's Room A entry has no route steps
    vlm = ScriptedVLM([decision("move_forward", 2.0)] * 2)
    run(FakeRobot(goal_zone="ip_first_aid_a", metres_to_goal=4.0), vlm, exercise=None)
    assert "ROUTE NOW" not in vlm.calls[0]
