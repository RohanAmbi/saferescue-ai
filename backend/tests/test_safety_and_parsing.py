import pytest

from saferescue.config import Settings
from saferescue.safety import SafetyContext, validate_decision
from saferescue.schemas import Action, MoveResult, VLMDecision
from saferescue.vlm_client import VLMError, parse_decision

S = Settings(_env_file=None)


def d(**kw):
    return VLMDecision.model_validate({"confidence": 0.9, **kw})


def test_forward_distance_clamped():
    vr = validate_decision(d(action="move_forward", distance_m=5), SafetyContext(), S)
    assert vr.ok and vr.command.distance_m == S.max_distance_m
    assert any("clamped" in a for a in vr.adjustments)


def test_forward_missing_distance_uses_default():
    vr = validate_decision(d(action="move_forward"), SafetyContext(), S)
    assert vr.ok and vr.command.distance_m == S.default_distance_m


def test_turn_angle_clamped_and_abs():
    vr = validate_decision(d(action="turn_left", angle_deg=-170), SafetyContext(), S)
    assert vr.ok and vr.command.angle_deg == S.max_angle_deg and vr.command.action == Action.TURN_LEFT


def test_low_confidence_forward_rejected_but_turn_allowed():
    assert not validate_decision(d(action="move_forward", distance_m=1, confidence=0.1), SafetyContext(), S).ok
    assert validate_decision(d(action="turn_right", angle_deg=30, confidence=0.1), SafetyContext(), S).ok


def test_forward_after_obstruction_rejected():
    ctx = SafetyContext(last_action=Action.MOVE_FORWARD,
                        last_result=MoveResult(command_id="c", status="obstructed", obstacle="Wall_North"))
    vr = validate_decision(d(action="move_forward", distance_m=1), ctx, S)
    assert not vr.ok and "Wall_North" in vr.rejection_reason


def test_obstruction_rule_on_by_default_and_switchable_for_the_ablation(monkeypatch):
    """DEC-045: the turn-first rule can be switched off (only for the ablation); off, the forward move is allowed."""
    ctx = SafetyContext(last_action=Action.MOVE_FORWARD,
                        last_result=MoveResult(command_id="c", status="obstructed", obstacle="Wall_North"))
    assert S.obstruction_rule
    vr = validate_decision(d(action="move_forward", distance_m=1), ctx, Settings(_env_file=None, obstruction_rule=False))
    assert vr.ok and vr.command.distance_m == 1
    monkeypatch.setenv("SAFERESCUE_OBSTRUCTION_RULE", "false")   # how the ablation's runner switches it
    assert not Settings(_env_file=None).obstruction_rule


def test_commands_get_unique_ids():
    a = validate_decision(d(action="stop"), SafetyContext(), S).command
    b = validate_decision(d(action="stop"), SafetyContext(), S).command
    assert a.command_id != b.command_id


@pytest.mark.parametrize("text", [
    '{"action": "move_forward", "distance_m": 1.0, "confidence": 0.7}',
    'Sure!\n```json\n{"action": "turn_left", "angle_deg": 30,}\n```',
    "{'action': 'Turn Right', 'angle_deg': 45}",
    'I see a corridor. {"observation": "x", "action": "stop", "confidence": 0.9} done',
])
def test_parse_tolerates_common_formats(text):
    assert isinstance(parse_decision(text), VLMDecision)


@pytest.mark.parametrize("text", ["no json here", '{"action": "fly"}', '{"action": "stop", "confidence": 3}'])
def test_parse_rejects_invalid(text):
    with pytest.raises(VLMError):
        parse_decision(text)


from saferescue.vlm_client import parse_inspection  # noqa: E402

CHECK = ["visible", "route", "debris", "cabinet"]


def test_parse_inspection_aligns_by_position_and_keeps_canonical_text():
    text = '```json\n{"target_visible": true, "items": [{"item": "Is it visible?", "assessment": "Satisfactory", "note": "red cross"}, {"item": "x", "assessment": "concern", "note": "rubble"}], "summary": "ok",}\n```'
    r = parse_inspection(text, CHECK)
    assert [i.item for i in r.items] == CHECK
    assert [i.assessment for i in r.items] == ["satisfactory", "concern", "unclear", "unclear"]
    assert r.target_visible and r.summary == "ok"


@pytest.mark.parametrize("text", ['{"summary": "no items"}', '{"items": []}', '{"items": ["a", "b"]}', "[1, 2]"])
def test_parse_inspection_rejects_unusable_output(text):
    with pytest.raises(VLMError):
        parse_inspection(text, CHECK)
