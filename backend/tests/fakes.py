"""Test doubles: a scripted fake robot and a scripted fake VLM.

These exist only for automated tests of the agent's control logic. Real runs use the Unity bridge
and the Qwen2.5-VL service; the run log records which one produced every command.
"""

from __future__ import annotations

import base64
import json

from saferescue.schemas import MoveCommand, MoveResult, Observation, RobotPose
from saferescue.vlm_client import VLMError, VLMResponse


class FakeRobot:
    """1-D route model: the target zone is reached after `forwards_to_goal` forward metres.

    `blocked_at` lists progress values (metres) where a wall sits directly ahead until the robot turns.
    """

    def __init__(self, goal_zone="ip_first_aid_b", metres_to_goal=4.0, blocked_at=(), connected=True):
        self.goal_zone = goal_zone
        self.metres_to_goal = metres_to_goal
        self.blocked_at = set(blocked_at)
        self.progress = 0.0
        self.turned_since_block = False
        self.connected = connected
        self.commands: list[MoveCommand] = []
        self.captures = 0

    def zones(self) -> list[str]:
        z = ["lobby"] if self.progress < 1 else ["corridor"]
        if self.progress >= self.metres_to_goal:
            z = ["room_b", self.goal_zone]
        return z

    def is_connected(self) -> bool:
        return self.connected

    def capture(self) -> Observation:
        self.captures += 1
        marker = json.dumps({"progress": self.progress, "blocked": self._blocked()}).encode()
        return Observation(image_b64=base64.b64encode(marker).decode(), width=640, height=480,
                           pose=RobotPose(z=self.progress), zones=self.zones(), frame=self.captures)

    def _blocked(self) -> bool:
        return any(abs(self.progress - b) < 1e-6 for b in self.blocked_at) and not self.turned_since_block

    def move(self, cmd: MoveCommand) -> MoveResult:
        self.commands.append(cmd)
        if cmd.action.value == "move_forward":
            if self._blocked():
                return MoveResult(command_id=cmd.command_id, status="obstructed", requested=cmd.distance_m,
                                  message="blocked by Wall", obstacle="Wall", zones=self.zones())
            self.progress += cmd.distance_m
            self.turned_since_block = False
            return MoveResult(command_id=cmd.command_id, status="completed", requested=cmd.distance_m,
                              executed=cmd.distance_m, zones=self.zones(), pose=RobotPose(z=self.progress))
        if cmd.action.value in ("turn_left", "turn_right"):
            self.turned_since_block = True
        return MoveResult(command_id=cmd.command_id, status="completed", requested=cmd.angle_deg,
                          executed=cmd.angle_deg, zones=self.zones(), pose=RobotPose(z=self.progress))


class ScriptedVLM:
    """Returns queued raw texts in order; callable entries receive (prompt, image_b64)."""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[str] = []
        self.systems: list[str] = []      # the system prompt of each call (DEC-046)
        self.max_tokens: list[int | None] = []

    def infer(self, system: str, prompt: str, image_b64: str, max_new_tokens: int | None = None) -> VLMResponse:
        self.calls.append(prompt)
        self.systems.append(system)
        self.max_tokens.append(max_new_tokens)
        if not self.script:
            raise VLMError("script exhausted")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        text = item(prompt, image_b64) if callable(item) else item
        return VLMResponse(text=text, latency_s=0.01, model="scripted")


def decision(action, distance=None, angle=None, conf=0.8, **kw) -> str:
    return json.dumps({"observation": "test scene", "action": action, "distance_m": distance,
                       "angle_deg": angle, "confidence": conf, "reason": "test", **kw})


def image_aware_policy(prompt: str, image_b64: str) -> str:
    """Decision depends on the image content: turns when the frame says the path is blocked."""
    state = json.loads(base64.b64decode(image_b64))
    if state["blocked"]:
        return decision("turn_right", angle=45)
    return decision("move_forward", distance=2.0)


def inspection(*assessments, target_visible=True, summary="Station visible.", scene="A floor and the station.") -> str:
    return json.dumps({"scene": scene, "target_visible": target_visible, "summary": summary,
                       "items": [{"item": f"item {i}", "assessment": a, "note": f"evidence {i}"}
                                 for i, a in enumerate(assessments, 1)]})
