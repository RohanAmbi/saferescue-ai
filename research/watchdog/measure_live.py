"""Phase 7 round 2 (DEC-039): how the agent corrects the real VLM, measured from the live logs; the same measures for a
simulated run, against DEC-039's pass criteria for the check before the batch.

  python -P -E research/watchdog/measure_live.py                    # nav-v8 live missions -> data/live_calibration.json
  python -P -E research/watchdog/measure_live.py --check sim2check  # runs/sim2check (good missions) against the criteria

Only normal steps count (outside trouble episodes, DEC-037's label rule): how the agent corrects a mission that goes
well. Corrections happen only in the corridor, where lane and centre keeping apply.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from build_table import mission_rows, rejection_rule  # noqa: E402

ROOT, DATA = HERE.parents[1], HERE / "data"
CALIBRATION = DATA / "live_calibration.json"
IST = timezone(timedelta(hours=5, minutes=30))
TURN_SIZES = (30, 45, 60, 90)
CRITERIA = {   # DEC-039, set before the check run
    "success_per_layout": 9,           # of 10
    "rejections_per_step": (0.25, 0.45),
    "first_rejected_share": (0.22, 0.40),
    "lane_share_min": 0.60,
    "second_rejected_max": 0.15,
}
_STEP = re.compile(r"^step (\d+): frame ")
_ACT = re.compile(r"^step \d+: (\w+)[^\[]*\[(\w+)\]")


def step_records(log: Path) -> list[dict]:
    """Per agent step: zones at the observation, the proposals with the rule that rejected each (None if accepted),
    and what was executed."""
    out, cur, proposal = [], None, None
    for line in log.read_text(encoding="utf-8").splitlines():
        ev = json.loads(line)
        node, msg, d = ev["node"], ev["message"], ev.get("data") or {}
        if node == "observe" and (m := _STEP.match(msg)):
            cur = {"step": int(m.group(1)), "zones": d.get("zones") or [], "proposals": [], "act": None}
        elif cur is None:
            continue
        elif node == "decide":
            dec = d.get("decision") or {}
            proposal = (dec.get("action"), dec.get("angle_deg"), dec.get("distance_m"))
        elif node == "validate":
            cur["proposals"].append((proposal, rejection_rule(msg) if "rejected" in msg else None))
        elif node == "act" and d.get("result") and (m := _ACT.match(msg)):
            cur["act"] = (m.group(1), m.group(2))
            out.append(cur)
            cur = None
    return out


def in_corridor(zones: list[str]) -> bool:
    """The corridor route step: in the corridor, not yet in the zone at Room B's door."""
    return "corridor" in zones and "corridor_room_b_door" not in zones


def normal_steps(log: Path) -> list[dict]:
    labels = {r["step"]: r["label"] for r in mission_rows(log, {"mission": log.parent.name, "onset": None})}
    return [s for s in step_records(log) if not labels.get(s["step"], 1)]


def measure(logs: list[Path]) -> dict:
    corridor, lane_turns, lengths, turns = [], Counter(), Counter(), Counter()
    after = {True: [0, 0], False: [0, 0]}       # previous corridor step had a rejection -> [with rejection, steps]
    for log in logs:
        prev = None
        for s in normal_steps(log):
            rejected = [p for p in s["proposals"] if p[1]]
            accepted = [p for p in s["proposals"] if not p[1]]
            if accepted and s["act"] and s["act"][1] == "vlm":
                (action, angle, distance), _ = accepted[-1]
                if action == "move_forward" and distance is not None:
                    lengths[float(distance)] += 1
                elif action in ("turn_left", "turn_right") and angle is not None:
                    turns[int(round(angle))] += 1
            if in_corridor(s["zones"]):
                corridor.append(s)
                lane_turns.update(f"{p[0][0]} {int(round(p[0][1] or 0))}" for p in rejected if p[1] == "lane")
                if prev is not None and prev[0] == s["step"] - 1:
                    box = after[prev[1]]
                    box[0] += bool(rejected)
                    box[1] += 1
                prev = (s["step"], bool(rejected))
            else:
                prev = None
    n = len(corridor)
    rejections = Counter(p[1] for s in corridor for p in s["proposals"] if p[1])
    first = [s for s in corridor if s["proposals"] and s["proposals"][0][1]]
    second = [s for s in first if len(s["proposals"]) > 1 and s["proposals"][1][1]]
    total = sum(rejections.values())
    return {"missions": len(logs), "corridor_steps": n,
            "rejections_per_step": round(total / n, 4) if n else None,
            "first_rejected_share": round(len(first) / n, 4) if n else None,
            "rejections_by_rule": dict(rejections),
            "lane_share": round(rejections["lane"] / total, 4) if total else None,
            "first_rejection_lane_share": round(sum(s["proposals"][0][1] == "lane" for s in first) / len(first), 4)
            if first else None,
            "p_rejection_after_rejection": [after[True][0], after[True][1]],
            "p_rejection_otherwise": [after[False][0], after[False][1]],
            "second_rejected": [len(second), len(first)],
            "lane_rejected_turns": dict(lane_turns.most_common()),
            "move_lengths": {str(k): v for k, v in sorted(lengths.items(), key=lambda kv: -kv[1])},
            "turn_sizes": {str(k): v for k, v in sorted(turns.items())}}


def ratio(pair) -> float:
    return pair[0] / pair[1] if pair[1] else 0.0


def calibrate() -> dict:
    lists = json.loads((DATA / "real_test_missions.json").read_text(encoding="utf-8"))
    logs = [ROOT / "runs" / m / "steps.jsonl" for m in lists["main"]]
    stats = measure(logs)
    params = {"p_mistake_after_rejection": round(ratio(stats["p_rejection_after_rejection"]), 4),
              "p_mistake_otherwise": round(ratio(stats["p_rejection_otherwise"]), 4),
              "lane_share": stats["first_rejection_lane_share"],
              "lane_turns": stats["lane_rejected_turns"],
              "repeat_share": round(ratio(stats["second_rejected"]), 4),
              "move_lengths": stats["move_lengths"],
              "turn_sizes": list(TURN_SIZES)}
    return {"created": datetime.now(IST).strftime("%d-%m-%Y %H:%M:%S IST"), "design": "DEC-039",
            "source": "nav-v8 live missions (data/real_test_missions.json, main), normal steps",
            "missions": lists["main"], "measured": stats, "parameters": params}


def check(name: str) -> bool:
    manifest = [json.loads(x) for x in (DATA / f"{name}_manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    good = [m for m in manifest if m["driver"] == "good"]
    ok = True
    for layout in sorted({m["layout"] for m in good}):
        ms = [m for m in good if m["layout"] == layout]
        wins = sum(m["outcome"] == "succeeded" for m in ms)
        passed = wins >= CRITERIA["success_per_layout"] * len(ms) / 10
        ok &= passed
        print(f"{layout:7s} reached the station {wins}/{len(ms)}  {'pass' if passed else 'FAIL'}")
    stats = measure([ROOT / "runs" / name / m["mission_id"] / "steps.jsonl" for m in good])
    live = json.loads(CALIBRATION.read_text(encoding="utf-8"))["measured"]
    lo, hi = CRITERIA["rejections_per_step"]
    tests = [("rejections per corridor step", stats["rejections_per_step"], live["rejections_per_step"],
              lo <= stats["rejections_per_step"] <= hi),
             ("first proposal rejected", stats["first_rejected_share"], live["first_rejected_share"],
              CRITERIA["first_rejected_share"][0] <= stats["first_rejected_share"] <= CRITERIA["first_rejected_share"][1]),
             ("lane-keeping share of rejections", stats["lane_share"], live["lane_share"],
              (stats["lane_share"] or 0) >= CRITERIA["lane_share_min"]),
             ("second proposal rejected", round(ratio(stats["second_rejected"]), 4),
              round(ratio(live["second_rejected"]), 4), ratio(stats["second_rejected"]) <= CRITERIA["second_rejected_max"])]
    for label, got, target, passed in tests:
        ok &= passed
        print(f"{label:34s} {got}  (live {target})  {'pass' if passed else 'FAIL'}")
    print("simulated:", json.dumps({k: stats[k] for k in ("corridor_steps", "rejections_by_rule",
                                                          "p_rejection_after_rejection", "p_rejection_otherwise",
                                                          "move_lengths", "turn_sizes")}))
    print("CHECK", "PASSED" if ok else "FAILED")
    return ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", metavar="RUN", help="measure runs/<RUN> (good missions) against DEC-039's criteria")
    args = ap.parse_args(argv)
    if args.check:
        return 0 if check(args.check) else 1
    result = calibrate()
    CALIBRATION.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result["parameters"], indent=2))
    print(f"-> {CALIBRATION} (sha256 {hashlib.sha256(CALIBRATION.read_bytes()).hexdigest()[:16]})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
