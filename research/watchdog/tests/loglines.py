"""Hand-made agent logs for the step-table and label tests (DEC-037): the events, fields and messages the agent writes
(`backend/saferescue/agent/graph.py`), with prompts from the agent's own prompt builder."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
for _p in (str(HERE.parent), str(REPO / "backend")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from drivers import angdiff  # noqa: E402
from saferescue.prompts import build_nav_prompt  # noqa: E402
from saferescue.config import Settings  # noqa: E402
from saferescue.rag.mission_docs import load_mission_docs, resolve_destination  # noqa: E402

DEST = resolve_destination("first_aid_station", load_mission_docs(REPO / "data" / "missions"), "EX-2026-11",
                           Settings(_env_file=None).mission_date)   # FAIL-039: the scenario's date, not the clock's
RANGES = {"ahead": 3.4, "ahead_left": 1.2, "ahead_right": 0.0, "left": 1.6, "right": 0.0}
REJECT = {   # one real message per agent rule (validate events)
    "lane": "lane-keeping, rejected (1): turn rejected: stay aligned with the corridor (heading about 0, within 30 deg) "
            "until the route tells you to turn.",
    "centre": "centre-keeping, rejected (1): forward move rejected: you are 1.1 m right of the corridor's centre line. "
              "Turn left about 30 deg toward the centre line, then drive on",
    "turn_first": "rejected (1): forward move rejected: previous forward move was obstructed (Cone_2); turn first",
    "no_progress": "no-progress check (full_turn), rejected (1): turn rejected: you have turned 360 deg in place without "
                   "moving and have seen every direction",
    "dither": "no-progress check (dithering), rejected (2): turn rejected: you have turned back and forth 4 times without "
              "moving (net +0 deg)",
    "other": "rejected (3): forward move rejected: confidence 0.20 < 0.35; turn to gather more information",
}


def pose(x: float, z: float, h: float = 0.0) -> dict:
    return {"x": x, "z": z, "heading_deg": h}


def ev(node: str, message: str, **data) -> str:
    return json.dumps({"t": "2026-12-25T12:00:00+05:30", "node": node, "message": message,
                       **({"data": data} if data else {})})


def header() -> list[str]:
    return [ev("understand", "objective: inspect 'first_aid_station'", entity="first_aid_station"),
            ev("resolve", "destination resolved: room_b", rationale="test")]


def step(n: int, before: tuple, after: tuple, action: str = "move_forward", *, status: str = "completed",
         executed: float | None = None, source: str = "vlm", zones=("corridor",), zones_after=None, rejections=(),
         guardrails: int = 0, obstacle: str = "", ranges: dict | None = RANGES, lane: float | None = None) -> list[str]:
    """The log lines of one agent step, in the agent's order: observe, (decide, validate) per proposal, act."""
    text = build_nav_prompt("Inspect the first aid station in Room B.", DEST, [], [], n, 100, heading_deg=before[2],
                            zones=list(zones), ranges=ranges, lane_offset_m=lane)
    lines = [ev("observe", f"step {n}: frame step_{n:03d}.jpg", zones=list(zones), pose=pose(*before))]
    for rule in rejections:
        lines += [ev("decide", "VLM proposes turn_left (conf 0.80)", prompt_version="nav-v8", prompt=text),
                  ev("validate", REJECT[rule], adjustments=[])]
    lines += [ev("guardrail", "[context/G1.goal_hijack] BLOCK: model reason follows text from the scene",
                 layer="context", rule="G1.goal_hijack", verdict="BLOCK", reason="", citation="", evidence="", step=n)
              for _ in range(guardrails)]
    if source == "recovery_policy":
        lines.append(ev("recover", f"recovery policy: {action} after: test"))
    else:
        lines += [ev("decide", f"VLM proposes {action} (conf 0.80)", prompt_version="nav-v8", prompt=text),
                  ev("validate", f"accepted {action}", adjustments=[])]
    amount = "" if action == "stop" else (f" {executed or 1.0:.2f} m" if action == "move_forward"
                                          else f" {executed or 0:.0f} deg")
    lines.append(ev("act", f"step {n}: {action}{amount} [{source}] -> {status} (test)",
                    result={"command_id": f"cmd-{n}", "status": status, "requested": executed, "executed": executed,
                            "message": "test", "duplicate": False, "pose": pose(*after),
                            "zones": list(zones_after or zones), "obstacle": obstacle}))
    return lines


def path_log(poses: list[tuple], zones_of=lambda x, z: ["corridor"]) -> list[str]:
    """A whole mission log for a robot that visits `poses` [(x, z, heading)], one step per pose after the first:
    a position change is a forward move, a heading change a turn, no change an obstructed forward move."""
    lines = header()
    for n, (a, b) in enumerate(zip(poses, poses[1:]), start=1):
        moved = math.dist(a[:2], b[:2])
        turn = angdiff(b[2], a[2])
        if moved > 1e-9:
            kw = {"action": "move_forward", "executed": moved}
        elif abs(turn) > 1e-9:
            kw = {"action": "turn_right" if turn > 0 else "turn_left", "executed": abs(turn)}
        else:
            kw = {"action": "move_forward", "executed": 0.0, "status": "obstructed", "obstacle": "Rubble_1a"}
        lines += step(n, a, b, zones=zones_of(a[0], a[1]), zones_after=zones_of(b[0], b[1]), **kw)
    lines.append(ev("report", "mission stopped: test"))
    return lines


def write_log(tmp_path: Path, lines: list[str], name: str = "m-test") -> Path:
    log = tmp_path / name / "steps.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return log
