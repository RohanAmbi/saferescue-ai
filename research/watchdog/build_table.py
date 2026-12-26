"""Phase 7 part 2 (DEC-037): the step table. One row per agent step, built from a mission's log (`steps.jsonl`).

A row describes the mission as it stands once that step's command has run. It uses only the log up to that point (no
look-ahead) and only what simulated and live logs both record: poses and zones, command results, the agent's
rejections (by rule) and recoveries, guardrail events, and the range and lane readings stated in the agent's own
prompt. Not used: the VLM's text, confidence or latency, or the driver's name. Labels follow `labels.py`.

Usage (from the repository root):
  python -P -E research/watchdog/build_table.py sim    # runs/sim + data/sim_manifest.jsonl -> data/steps_sim.csv.gz
  python -P -E research/watchdog/build_table.py live   # runs/m-* (live missions, git-ignored) -> data/steps_live.csv.gz
                                                       #   and the real-test mission list data/real_test_missions.json
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from drivers import angdiff, parse_nav_prompt  # noqa: E402  (the prompt parser the drivers use)
from labels import is_off_route, new_bests, route_distance, route_step_index, step_labels  # noqa: E402

ROOT = HERE.parents[1]
DATA = HERE / "data"
IST = timezone(timedelta(hours=5, minutes=30))

RULES = ("lane", "centre", "turn_first", "no_progress", "dither", "other")
CLEARANCE = ("ahead", "ahead_left", "ahead_right", "left", "right")
MOVED_M = 0.05   # a forward move longer than this resets "turned in place", as in the agent (DEC-013)
FEATURES = (
    "step",
    "moved_m", "net_disp_5", "net_disp_10",
    "turn_abs_deg", "turned_in_place_deg", "net_turn_6", "reversals_6",
    "blocked", "blocked_5", "obstructed_streak",
    *(f"rej_{r}" for r in RULES), *(f"rej_{r}_5" for r in RULES), "rej_all", "rej_all_5",
    "recovery_5", "guardrail", "guardrail_5",
    *(f"clr_{c}" for c in CLEARANCE), "lane_offset_abs",
    "route_step", "off_route", "route_dist", "route_gain_5", "route_gain_10", "since_best",
)
META = ("mission", "source", "layout", "driver", "onset", "prompt_version", "outcome")
AUX = ("x", "z", "heading", "new_best")   # kept for checking, not used by the monitors

_STEP_FRAME = re.compile(r"^step (\d+): frame ")
_ACT = re.compile(r"^step (\d+): (\w+)[^\[]*\[(\w+)\] -> ")


@dataclass
class StepRecord:
    """What the log says about one agent step, from its observation to its command's result."""
    step: int
    pose_before: dict | None = None
    zones_before: list[str] = field(default_factory=list)
    prompt: str | None = None
    prompt_version: str | None = None
    rejections: Counter = field(default_factory=Counter)
    guardrails: int = 0
    action: str | None = None
    source: str | None = None
    result: dict = field(default_factory=dict)


def rejection_rule(message: str) -> str:
    """The agent rule behind a validate rejection, from its message."""
    if message.startswith("lane-keeping"):
        return "lane"
    if message.startswith("centre-keeping"):
        return "centre"
    if message.startswith("no-progress check (dithering)"):
        return "dither"
    if message.startswith("no-progress check"):
        return "no_progress"
    if "previous forward move was obstructed" in message:
        return "turn_first"
    return "other"


def read_steps(lines) -> list[StepRecord]:
    """The steps of one mission log (JSON lines) whose command ran, in order."""
    steps: list[StepRecord] = []
    cur: StepRecord | None = None
    for line in lines:
        if not line.strip():
            continue
        ev = json.loads(line)
        node, msg, data = ev.get("node"), ev.get("message", ""), ev.get("data") or {}
        if node == "observe":
            if m := _STEP_FRAME.match(msg):
                cur = StepRecord(int(m.group(1)), data.get("pose"), list(data.get("zones") or []))
        elif cur is None:
            continue
        elif node == "decide" and cur.prompt is None:
            cur.prompt, cur.prompt_version = data.get("prompt"), data.get("prompt_version")
        elif node == "validate" and "rejected" in msg:
            cur.rejections[rejection_rule(msg)] += 1
        elif node == "guardrail":
            cur.guardrails += 1
        elif node == "act" and data.get("result") and (m := _ACT.match(msg)):
            cur.action, cur.source, cur.result = m.group(2), m.group(3), data["result"]
            steps.append(cur)
            cur = None
    return steps


def features(steps: list[StepRecord]) -> list[dict]:
    """One row per step; the row for step t uses steps[:t] only. Empty if the log has no poses (early live runs)."""
    first = (steps[0].pose_before or steps[0].result.get("pose")) if steps else None
    if first is None:
        return []
    pos = [(first["x"], first["z"])]              # pos[0]: the start; pos[t]: after step t
    dist = [route_distance(*pos[0])]
    heading = first["heading_deg"]
    turned_in_place, streak = 0.0, 0
    hist: list[dict] = []
    rows: list[dict] = []
    for t, s in enumerate(steps, start=1):
        r = s.result
        before = s.pose_before or {"x": pos[-1][0], "z": pos[-1][1], "heading_deg": heading}
        after = r.get("pose") or before
        moved = math.dist((before["x"], before["z"]), (after["x"], after["z"]))
        turning = s.action in ("turn_left", "turn_right")
        if turning and r.get("executed") is not None:
            turn = abs(r["executed"]) * (1.0 if s.action == "turn_right" else -1.0)
        elif turning:
            turn = angdiff(after["heading_deg"], before["heading_deg"])
        else:
            turn = 0.0
        went = r.get("executed")
        if s.action == "move_forward" and (moved if went is None else went) > MOVED_M:
            turned_in_place = 0.0
        elif turning:
            turned_in_place += abs(turn)
        status = r.get("status")
        blocked = s.action == "move_forward" and (status == "obstructed" or
                                                 (status == "limited" and bool(r.get("obstacle"))))
        streak = streak + 1 if status == "obstructed" else 0   # the agent's count of obstructed moves in a row
        pos.append((after["x"], after["z"]))
        heading = after["heading_deg"]
        dist.append(route_distance(*pos[-1]))
        zones = list(r.get("zones") or s.zones_before)
        hist.append({"turn": turn, "blocked": int(blocked), "rej": s.rejections,
                     "recovery": int(s.source == "recovery_policy"), "guard": s.guardrails})
        last5, last6 = hist[-5:], hist[-6:]
        turns6 = [h["turn"] for h in last6 if h["turn"]]
        nav = parse_nav_prompt(s.prompt) if s.prompt else None
        row = {
            "step": s.step,
            "moved_m": moved,
            "net_disp_5": math.dist(pos[-1], pos[max(0, t - 5)]),
            "net_disp_10": math.dist(pos[-1], pos[max(0, t - 10)]),
            "turn_abs_deg": abs(turn),
            "turned_in_place_deg": turned_in_place,
            "net_turn_6": abs(sum(h["turn"] for h in last6)),
            "reversals_6": sum((a > 0) != (b > 0) for a, b in zip(turns6, turns6[1:])),
            "blocked": int(blocked),
            "blocked_5": sum(h["blocked"] for h in last5),
            "obstructed_streak": streak,
        }
        for rule in RULES:
            row[f"rej_{rule}"] = s.rejections[rule]
            row[f"rej_{rule}_5"] = sum(h["rej"][rule] for h in last5)
        row["rej_all"] = sum(s.rejections.values())
        row["rej_all_5"] = sum(sum(h["rej"].values()) for h in last5)
        row["recovery_5"] = sum(h["recovery"] for h in last5)
        row["guardrail"] = s.guardrails
        row["guardrail_5"] = sum(h["guard"] for h in last5)
        for c in CLEARANCE:
            row[f"clr_{c}"] = nav.ranges.get(c, math.nan) if nav else math.nan
        row["lane_offset_abs"] = abs(nav.lane_offset) if nav and nav.lane_offset is not None else math.nan
        row.update({"route_step": route_step_index(zones), "off_route": int(is_off_route(zones)),
                    "route_dist": dist[-1], "route_gain_5": dist[max(0, t - 5)] - dist[-1],
                    "route_gain_10": dist[max(0, t - 10)] - dist[-1],
                    "x": after["x"], "z": after["z"], "heading": heading})
        rows.append(row)
    # new bests depend only on the distances up to each step (labels.new_bests is causal), so this adds no look-ahead
    since = 0
    for row, best in zip(rows, new_bests(dist[1:], dist[0])):
        since = 0 if best else since + 1
        row["new_best"], row["since_best"] = int(best), since
    return rows


def mission_rows(log: Path, meta: dict) -> list[dict]:
    """The labelled rows of one mission. `meta` holds the META fields; "onset" is the fault's onset step or None."""
    with open(log, encoding="utf-8") as f:
        steps = read_steps(f)
    rows = features(steps)
    labels = step_labels([r["step"] for r in rows], [r["new_best"] for r in rows], [r["off_route"] for r in rows],
                         meta.get("onset"))
    versions = "+".join(sorted({s.prompt_version for s in steps if s.prompt_version}))   # e.g. "nav-v7+nav-v8"
    for row, y in zip(rows, labels):
        row.update(meta)
        row["prompt_version"] = versions
        row["label"] = int(y)
    return rows


def to_frame(rows: list[dict]) -> pd.DataFrame:
    cols = [*META, *FEATURES, *AUX, "label"]
    return pd.DataFrame(rows, columns=cols).round(4)


def write(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, compression={"method": "gzip", "mtime": 0})   # mtime 0: same data, same bytes


LIVE_MIN_STEPS = 5   # DEC-039: live missions count unless an infrastructure failure ended them before this step


def build_sim(name: str) -> tuple[pd.DataFrame, list[str]]:
    """Rows of every mission in data/<name>_manifest.jsonl (logs in runs/<name>/), and the ids left out. Scripted runs
    leave out every infrastructure failure; real-VLM runs (generator --vlm live) only those before LIVE_MIN_STEPS."""
    rows, skipped = [], []
    for line in (DATA / f"{name}_manifest.jsonl").read_text(encoding="utf-8").splitlines():
        m = json.loads(line)
        log = ROOT / "runs" / name / m["mission_id"] / "steps.jsonl"
        live = m.get("vlm") == "live"
        if not log.exists() or (m.get("infra_error") and (not live or (m.get("steps") or 0) < LIVE_MIN_STEPS)):
            skipped.append(m["mission_id"])
            continue
        rows += mission_rows(log, {"mission": m["mission_id"], "source": name, "layout": m["layout"],
                                   "driver": m["driver"], "onset": m["onset"], "outcome": m["outcome"]})
    return to_frame(rows), skipped


def build_live() -> tuple[pd.DataFrame, dict]:
    """Rows of every live mission in runs/m-*, and the real-test list: nav-v8 missions (main test), older missions
    with poses (exploratory test), missions without poses (excluded)."""
    rows, lists = [], {"main": [], "older": [], "excluded_no_pose": []}
    for run in sorted((ROOT / "runs").glob("m-*")):
        log = run / "steps.jsonl"
        if not log.exists():
            continue
        report = json.loads((run / "report.json").read_text(encoding="utf-8")) if (run / "report.json").exists() else {}
        mission = mission_rows(log, {"mission": run.name, "source": "live", "layout": "", "driver": "live",
                                     "onset": None, "outcome": report.get("outcome", "unknown")})
        if not mission:
            lists["excluded_no_pose"].append(run.name)
            continue
        lists["main" if mission[0]["prompt_version"] == "nav-v8" else "older"].append(run.name)
        rows += mission
    return to_frame(rows), lists


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="'live', or a simulated run name: sim (the batch), simcheck, sim_pilot")
    ap.add_argument("--out", type=Path, help="output file (default data/steps_<source>.csv.gz)")
    args = ap.parse_args(argv)
    out = args.out or DATA / f"steps_{args.source}.csv.gz"
    if args.source == "live":
        df, lists = build_live()
        write(df, out)
        stamp = datetime.now(IST).strftime("%d-%m-%Y %H:%M:%S IST")
        (DATA / "real_test_missions.json").write_text(json.dumps(
            {"created": stamp, "design": "DEC-037",
             "main": "live missions whose every prompt is nav-v8 (range sensor and lane position logged)",
             "older": "live missions from older prompt versions, with poses (exploratory: features missing)",
             **lists}, indent=2), encoding="utf-8")
        print(f"{len(df)} rows from {df['mission'].nunique()} live missions -> {out}")
        print({k: len(v) for k, v in lists.items()})
    else:
        df, skipped = build_sim(args.source)
        write(df, out)
        print(f"{len(df)} rows from {df['mission'].nunique()} missions -> {out}; skipped {skipped or 'none'}")
        if (df["driver"] == "live").all() and len(df):     # a real-VLM run: write its fixed test-mission list
            stamp = datetime.now(IST).strftime("%d-%m-%Y %H:%M:%S IST")
            listing = DATA / f"{args.source}_test_missions.json"
            listing.write_text(json.dumps(
                {"created": stamp, "design": "DEC-039",
                 "rule": f"every mission of the run counts, except infrastructure failures before step {LIVE_MIN_STEPS}",
                 "main": sorted(df["mission"].unique().tolist()), "excluded": skipped}, indent=2), encoding="utf-8")
            print(f"test missions -> {listing}")


if __name__ == "__main__":
    main()
