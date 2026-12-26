"""Builds tests/data/round1_replay.json.gz: the driver calls of three round-1 batch missions (DEC-035), each with the
prompt the driver saw, the robot's pose at that moment (what the generator passes in) and the decision it logged.
test_realistic.py replays them to check that the drivers, with the realistic mode off, still decide exactly as in
round 1 (DEC-039). Needs the git-ignored round-1 logs in runs/sim/.

Run once, from the repository root:  python -P -E research/watchdog/tests/make_replay_fixture.py
"""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
MAX_CALLS = 80
STEP = re.compile(r"^step (\d+): frame ")


def pick(manifest: list[dict]) -> list[dict]:
    """A hard-layout good mission with the most steps, the wanderer with the earliest onset, a hard-layout bumper."""
    good = max((m for m in manifest if m["driver"] == "good" and m["layout"] == "hard"), key=lambda m: m["steps"])
    wanderer = min((m for m in manifest if m["driver"] == "wanderer"), key=lambda m: (m["onset"], m["mission_id"]))
    bumper = next(m for m in manifest if m["driver"] == "bumper" and m["layout"] == "hard")
    return [good, wanderer, bumper]


def calls(log: Path) -> list[dict]:
    out, pose = [], None
    for line in log.read_text(encoding="utf-8").splitlines():
        ev = json.loads(line)
        d = ev.get("data") or {}
        if ev["node"] == "observe" and STEP.match(ev["message"]):
            pose = d.get("pose")
        elif ev["node"] == "decide" and "decision" in d:
            out.append({"prompt": d["prompt"], "pose": pose,
                        "decision": {k: d["decision"][k] for k in ("action", "distance_m", "angle_deg")}})
    return out[:MAX_CALLS]


def main() -> None:
    manifest = [json.loads(x) for x in (REPO / "research/watchdog/data/sim_manifest.jsonl").read_text("utf-8").splitlines()]
    missions = [{"mission_id": m["mission_id"], "layout": m["layout"], "driver": m["driver"], "seed": m["seed"],
                 "onset": m["onset"], "calls": calls(REPO / "runs/sim" / m["mission_id"] / "steps.jsonl")}
                for m in pick(manifest)]
    out = HERE / "data" / "round1_replay.json.gz"
    out.parent.mkdir(exist_ok=True)
    with gzip.GzipFile(out, "wb", mtime=0) as f:
        f.write(json.dumps(missions).encode("utf-8"))
    print(out, [(m["mission_id"], m["driver"], m["layout"], m["onset"], len(m["calls"])) for m in missions],
          f"{out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
