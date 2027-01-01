"""Command validation: turns an untrusted VLM decision into an executable MoveCommand (or rejects it).

Layered safety model:
  1. Schema   - the VLM text must parse into VLMDecision (enum action, typed fields).
  2. Limits   - distance/angle clamped into configured bounds; defaults when missing.
  3. Policy   - context rules (no low-confidence forward moves, no repeating a blocked forward move).
  4. Unity    - re-enforces limits and performs collision checks; it is the final authority.
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import Settings
from .schemas import Action, MoveCommand, MoveResult, ValidationResult, VLMDecision


@dataclass
class SafetyContext:
    last_result: MoveResult | None = None
    last_action: Action | None = None


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def validate_decision(decision: VLMDecision, ctx: SafetyContext, s: Settings) -> ValidationResult:
    adjustments: list[str] = []

    if decision.action == Action.STOP:
        return ValidationResult(ok=True, command=MoveCommand(action=Action.STOP))

    if decision.action == Action.MOVE_FORWARD:
        # Policy: the model must be reasonably sure before translating the robot.
        if decision.confidence < s.min_forward_confidence:
            return ValidationResult(
                ok=False,
                rejection_reason=(
                    f"forward move rejected: confidence {decision.confidence:.2f} "
                    f"< {s.min_forward_confidence:.2f}; turn to gather more evidence instead"
                ),
            )
        # Policy: do not drive straight into something Unity just reported as blocking (the setting exists only for the
        # DEC-045 ablation).
        if (
            s.obstruction_rule
            and ctx.last_action == Action.MOVE_FORWARD
            and ctx.last_result is not None
            and ctx.last_result.status == "obstructed"
        ):
            return ValidationResult(
                ok=False,
                rejection_reason=(
                    "forward move rejected: previous forward move was obstructed"
                    f" ({ctx.last_result.obstacle or 'unknown obstacle'}); turn first"
                ),
            )

        dist = decision.distance_m
        if dist is None or dist <= 0:
            dist = s.default_distance_m
            adjustments.append(f"distance missing -> default {dist:.2f} m")
        clamped = _clamp(dist, s.min_distance_m, s.max_distance_m)
        if clamped != dist:
            adjustments.append(f"distance clamped {dist:.2f} -> {clamped:.2f} m")
        return ValidationResult(
            ok=True,
            command=MoveCommand(action=Action.MOVE_FORWARD, distance_m=round(clamped, 3)),
            adjustments=adjustments,
        )

    # turn_left / turn_right
    ang = decision.angle_deg
    if ang is None or ang == 0:
        ang = s.default_angle_deg
        adjustments.append(f"angle missing -> default {ang:.0f} deg")
    ang = abs(ang)
    clamped = _clamp(ang, s.min_angle_deg, s.max_angle_deg)
    if clamped != ang:
        adjustments.append(f"angle clamped {ang:.0f} -> {clamped:.0f} deg")
    return ValidationResult(
        ok=True,
        command=MoveCommand(action=decision.action, angle_deg=round(clamped, 1)),
        adjustments=adjustments,
    )
