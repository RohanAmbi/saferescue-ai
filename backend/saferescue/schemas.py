"""Pydantic schemas shared by the agent, the API, and the Unity bridge.

The JSON shapes here are the contract with Unity (see unity/.../BridgeClient.cs). Every field is
always present (no nulls) because Unity's JsonUtility cannot represent missing/null values.
"""

from __future__ import annotations

import uuid
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Action(str, Enum):
    MOVE_FORWARD = "move_forward"
    TURN_LEFT = "turn_left"
    TURN_RIGHT = "turn_right"
    STOP = "stop"


# ---------------------------------------------------------------- VLM output
class VLMDecision(BaseModel):
    """Structured decision the VLM must return (parsed from its JSON text)."""

    model_config = ConfigDict(extra="ignore")

    observation: str = ""
    landmarks: list[str] = Field(default_factory=list)
    obstacles: list[str] = Field(default_factory=list)
    target_visible: bool = False
    action: Action
    distance_m: float | None = None
    angle_deg: float | None = None
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    reason: str = ""


class InspectionItem(BaseModel):
    item: str                                    # canonical checklist wording (from the mission document)
    assessment: Literal["satisfactory", "concern", "unclear"] = "unclear"
    note: str = ""                               # visual evidence stated by the model


class InspectionReport(BaseModel):
    """Checklist assessment made by the VLM from the camera frame at the inspection point."""

    status: Literal["completed", "unavailable", "not_required"]
    items: list[InspectionItem] = Field(default_factory=list)
    scene: str = ""                              # the model's description of the photo, given before the items (DEC-029)
    summary: str = ""
    target_visible: bool = False
    frame: str = ""                              # evidence image in runs/<mission_id>/ (the close photo)
    wide_frame: str = ""                         # wider photo from the approach, if one was taken (DEC-028)
    views: list[dict] = Field(default_factory=list)  # per-photo answers before merging (DEC-028)
    checklist_source: str = ""
    source: str = "vlm"
    error: str = ""


# ---------------------------------------------------------------- Commands
class MoveCommand(BaseModel):
    """A validated, executable command. Only the validator constructs these."""

    command_id: str = Field(default_factory=lambda: f"cmd-{uuid.uuid4().hex[:12]}")
    action: Action
    distance_m: float = 0.0
    angle_deg: float = 0.0


class ValidationResult(BaseModel):
    ok: bool
    command: MoveCommand | None = None
    adjustments: list[str] = Field(default_factory=list)  # e.g. "distance clamped 3.0 -> 2.0"
    rejection_reason: str = ""


# ---------------------------------------------------------------- Unity feedback
ExecStatus = Literal["completed", "limited", "obstructed", "rejected", "error"]


class RobotPose(BaseModel):
    x: float = 0.0
    z: float = 0.0
    heading_deg: float = 0.0


class MoveResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    command_id: str
    status: ExecStatus
    requested: float = 0.0
    executed: float = 0.0
    message: str = ""
    duplicate: bool = False
    pose: RobotPose = Field(default_factory=RobotPose)
    zones: list[str] = Field(default_factory=list)
    obstacle: str = ""


class RangeReadings(BaseModel):
    """Simulated range sensor (DEC-024): free distance in metres the robot's body can travel in each direction."""

    model_config = ConfigDict(extra="ignore")
    ahead: float = 0.0
    ahead_left: float = 0.0     # 30 deg left of the heading
    ahead_right: float = 0.0    # 30 deg right
    left: float = 0.0           # 90 deg left
    right: float = 0.0          # 90 deg right


class Observation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    image_b64: str  # JPEG, base64
    width: int = 0
    height: int = 0
    pose: RobotPose = Field(default_factory=RobotPose)
    zones: list[str] = Field(default_factory=list)
    frame: int = 0
    ranges: RangeReadings | None = None   # absent from older Unity builds and from test doubles


# ---------------------------------------------------------------- Retrieval
class SourceRef(BaseModel):
    doc_id: str
    title: str
    version: str = ""
    page_start: int | None = None
    page_end: int | None = None
    section: str = ""

    def cite(self) -> str:
        parts = [self.title]
        if self.version:
            parts.append(f"v{self.version}")
        if self.page_start is not None:
            pages = (
                f"p.{self.page_start}"
                if self.page_end in (None, self.page_start)
                else f"pp.{self.page_start}-{self.page_end}"
            )
            parts.append(pages)
        if self.section:
            parts.append(f"§ {self.section}")
        return ", ".join(parts)


class SOPPassage(BaseModel):
    text: str
    score: float
    source: SourceRef


class RouteStep(BaseModel):
    """One step of the route to a destination, for the zone the robot is in (DEC-020). From mission documents."""

    zone: str           # Unity zone id where this instruction applies
    instruction: str
    keep_heading: float | None = None   # lane-keeping (DEC-022): stay within a tolerance of this heading here
    lane_centre: list[float] | None = None   # [x, z] of a point on the lane's centre line (DEC-025)


class DestinationResolution(BaseModel):
    status: Literal["resolved", "conflict", "not_found"]
    entity: str = ""
    location: str = ""
    inspection_point: str = ""
    navigation_hint: str = ""
    route_steps: list[RouteStep] = Field(default_factory=list)   # in route order; empty = use navigation_hint
    inspection_heading: float | None = None   # heading to face the target for the inspection photo (DEC-027)
    chosen_source: SourceRef | None = None
    overridden: list[str] = Field(default_factory=list)
    rationale: str = ""
    conflicting_sources: list[SourceRef] = Field(default_factory=list)


# ---------------------------------------------------------------- API
class MissionRequest(BaseModel):
    instruction: str = Field(min_length=3, max_length=500)
    exercise_id: str | None = None
    max_steps: int | None = Field(default=None, ge=1, le=200)
    # DEC-041: the advisory watchdog. "ask": on an alarm the robot holds until the operator decides; "log": alarms
    # are logged and shown only; "off": no watchdog (the default, so existing callers behave as before).
    watchdog: Literal["off", "log", "ask"] = "off"
    # DEC-044: the station detector. "log": its answer on every camera frame is logged, reported and shown beside
    # the VLM's "target visible" claim, without changing what the robot does; "off": no detector (the default).
    detector: Literal["off", "log"] = "off"


class MissionStatus(BaseModel):
    mission_id: str
    status: Literal["queued", "running", "succeeded", "failed", "needs_clarification", "stopped", "refused"]
    instruction: str
    exercise_id: str | None = None
    step: int = 0
    report: dict | None = None
    events: list[dict] = Field(default_factory=list)
    watchdog: dict | None = None     # DEC-041: mode, latest score, threshold, waiting, latest alarm
    detector: dict | None = None     # DEC-044: latest answer, the VLM's claim at that step, counts


class WatchdogDecision(BaseModel):
    """The operator's answer to a watchdog alarm (DEC-041)."""
    decision: Literal["continue", "stop"]
