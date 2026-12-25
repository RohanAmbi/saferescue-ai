"""Phase 7 data generation (DEC-035): simulated missions with scripted drivers in place of the VLM.

Runs the unchanged backend in this process (`create_app` with the scripted-driver stand-in for the VLM client and a
bridge that can also reset the robot), waits for Unity (editor window, Play Mode, the chosen layout), then runs the
mission plan. Guardrails, validator, lane and centre keeping, recovery, Unity physics, sensors and the run log are
exactly those of a live mission.

  Unity:  Unity.exe -projectPath unity/SafeRescueSim -executeMethod SafeRescue.EditorTools.PlayModeHarness.OpenAndPlay -layout easy
  Then:   python -P -E research/watchdog/generate_data.py --layout easy --plan pilot --out sim_pilot
          python -P -E research/watchdog/generate_data.py --layout easy --plan good --missions 10 --seed 7 --out simcheck
          python -P -E research/watchdog/generate_data.py --layout hard --missions 100 --seed 2

Raw run logs go to runs/<out>/<mission>/ (git-ignored, like live runs, and kept apart from them); camera images are
deleted after each mission (the monitor does not use them). One line per mission goes to
research/watchdog/data/<out>_manifest.jsonl: driver, fault onset step, seed, start pose, outcome. The backend must not
be running separately (this script serves port 8000, where Unity polls).
"""

from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path[:0] = [str(HERE), str(REPO / "backend")]

import httpx  # noqa: E402
import uvicorn  # noqa: E402

from drivers import DRIVERS, FAULTS, DriverHost  # noqa: E402
from saferescue.api import create_app  # noqa: E402
from saferescue.bridge import BridgeError, UnityBridge  # noqa: E402
from saferescue.config import Settings  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
INSTRUCTION = "Inspect the first-aid station"     # the live missions' instruction (EVAL-053)
EXERCISE = "EX-2026-11"
PORT = 8000
GOOD_SHARE = 0.4
ONSET_RANGE = (4, 25)
START_BOX = {"x": (-2.5, 2.5), "z": (1.0, 5.0), "heading_deg": (-25.0, 25.0)}   # in the lobby, facing about north
PROBES = {"corridor_entry": (0.0, 8.5, 0.0), "room_b_approach": (7.0, 20.25, 90.0)}   # layout fingerprint
SETTINGS_RECORDED = ("max_vlm_retries", "max_consecutive_obstructions", "min_forward_confidence", "no_progress_turn_deg",
                     "recovery_forward_m", "dither_min_turns", "dither_max_net_deg", "nav_zone_awareness",
                     "nav_route_steps", "lane_keeping", "lane_tolerance_deg", "lane_obstacle_tolerance_deg",
                     "nav_range_sensor", "nav_centre_keeping", "centre_keeping_rule", "centre_tolerance_m",
                     "centre_min_angle_deg", "inspection_align", "inspection_wide_photo", "guardrails_enabled")
INFRA_ERRORS = ("bridge failure", "camera/bridge failure", "Unity is not connected", "Unity did not answer",
                "internal error")


def now_ist() -> str:
    return datetime.now(IST).strftime("%d-%m-%Y %H:%M:%S IST")


class SimBridge(UnityBridge):
    """UnityBridge plus the data-generation-only reset request (DEC-035; live missions never send it), and the robot's
    latest true pose from Unity's answers, for the scripted drivers (FAIL-026; the agent never reads it)."""

    last_pose: dict | None = None

    def _call(self, payload: dict) -> dict:
        resp = super()._call(payload)
        pose = (resp.get("observation") or resp.get("result") or {}).get("pose")
        if pose:
            self.last_pose = pose
        return resp

    def reset(self, x: float, z: float, heading_deg: float, speed_scale: float = 1.0) -> dict:
        resp = self._call({"type": "reset", "pose": {"x": x, "z": z, "heading_deg": heading_deg},
                           "speed_scale": speed_scale})
        if resp.get("error"):
            raise BridgeError(resp["error"])
        return resp.get("observation") or {}


def start_pose(rng: random.Random) -> dict:
    return {k: round(rng.uniform(lo, hi) % 360.0 if k == "heading_deg" else rng.uniform(lo, hi), 2)
            for k, (lo, hi) in START_BOX.items()}


def batch_plan(n: int, seed: int, speed: float) -> list[dict]:
    """n missions: 40% good, the rest split evenly over the five faults; order, onsets and start poses seeded."""
    rng = random.Random(seed)
    good = round(n * GOOD_SHARE)
    rest = n - good
    counts = {"good": good, **{f: rest // len(FAULTS) + (1 if i < rest % len(FAULTS) else 0)
                               for i, f in enumerate(FAULTS)}}
    kinds = [k for k in DRIVERS for _ in range(counts[k])]
    rng.shuffle(kinds)
    return [{"driver": k, "seed": seed * 10000 + i, "onset": None if k == "good" else rng.randint(*ONSET_RANGE),
             "start": start_pose(rng), "speed": speed} for i, k in enumerate(kinds)]


def good_plan(n: int, seed: int, speed: float) -> list[dict]:
    """n good-driver missions from seeded random starts: the reliability check before a batch (FAIL-026)."""
    rng = random.Random(seed)
    return [{"driver": "good", "seed": seed * 10000 + i, "onset": None, "start": start_pose(rng), "speed": speed}
            for i in range(n)]


def pilot_plan(seed: int, speed: float) -> list[dict]:
    """Every driver once (faults from step 8), one more good run, then the first mission again at 1x speed: its
    trajectory must match the 4x run exactly (the speed factor changes timing only)."""
    rng = random.Random(seed)
    plan = [{"driver": k, "seed": seed * 10000 + i, "onset": None if k == "good" else 8, "start": start_pose(rng),
             "speed": speed} for i, k in enumerate(("good", "good") + FAULTS)]
    plan.append({**plan[0], "speed": 1.0, "repeat_of": 0})
    return plan


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def wait_for_unity(bridge: UnityBridge, timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    stable_since = None
    while time.monotonic() < deadline:
        if bridge.is_connected():
            stable_since = stable_since or time.monotonic()
            if time.monotonic() - stable_since >= 5.0:     # Unity can miss its heartbeat right after start-up (FAIL-016)
                return True
        else:
            stable_since = None
        time.sleep(0.5)
    return False


def run_mission(client: httpx.Client, max_steps: int, timeout_s: float) -> tuple[str, str]:
    r = client.post("/missions", json={"instruction": INSTRUCTION, "exercise_id": EXERCISE, "max_steps": max_steps})
    r.raise_for_status()
    mission_id = r.json()["mission_id"]
    deadline = time.monotonic() + timeout_s
    while True:
        time.sleep(1.0)
        status = client.get(f"/missions/{mission_id}").json()["status"]
        if status not in ("queued", "running"):
            return mission_id, status
        if time.monotonic() > deadline:
            client.post(f"/missions/{mission_id}/cancel")
            deadline = float("inf")   # then wait for the cancellation to land


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--layout", required=True, choices=["easy", "hard", "debris"],
                    help="the layout Unity was opened with (recorded; checked against a geometry fingerprint)")
    ap.add_argument("--plan", choices=["pilot", "batch", "good"], default="batch",
                    help="pilot: every driver once; batch: 40%% good, the rest split over the faults; good: good only")
    ap.add_argument("--missions", type=int, default=100, help="missions for --plan batch or good")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--speed", type=float, default=4.0, help="Unity animation speed factor (timing only)")
    ap.add_argument("--max-steps", type=int, default=100)
    ap.add_argument("--out", default="sim", help="runs/<out>/ and research/watchdog/data/<out>_manifest.jsonl")
    ap.add_argument("--unity-wait", type=float, default=600.0, help="seconds to wait for Unity to connect")
    ap.add_argument("--mission-timeout", type=float, default=900.0)
    args = ap.parse_args()

    runs_dir = REPO / "runs" / args.out
    data_dir = HERE / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    manifest = data_dir / f"{args.out}_manifest.jsonl"
    if args.plan == "pilot":
        plan = pilot_plan(args.seed, args.speed)
    elif args.plan == "good":
        plan = good_plan(args.missions, args.seed, args.speed)
    else:
        plan = batch_plan(args.missions, args.seed, args.speed)

    settings = Settings(runs_dir=runs_dir)
    bridge = SimBridge(settings.unity_request_timeout_s, settings.unity_heartbeat_timeout_s)
    host = DriverHost(pose_source=lambda: bridge.last_pose)
    app = create_app(settings=settings, bridge=bridge, vlm=host)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=server.run, name="backend", daemon=True).start()
    while not server.started:
        time.sleep(0.2)
    print(f"{now_ist()}  backend up on :{PORT}; waiting for Unity ({args.layout} layout)...", flush=True)
    if not wait_for_unity(bridge, args.unity_wait):
        print("Unity did not connect; is it in Play Mode?", flush=True)
        server.should_exit = True
        return 2

    fingerprint = {name: bridge.reset(*pose, speed_scale=args.speed).get("ranges", {})
                   for name, pose in PROBES.items()}
    info = {"started": now_ist(), "layout": args.layout, "plan": args.plan, "missions": len(plan), "seed": args.seed,
            "speed": args.speed, "max_steps": args.max_steps, "instruction": INSTRUCTION, "exercise_id": EXERCISE,
            "commit": git_commit(), "runs_dir": str(runs_dir.relative_to(REPO)), "fingerprint": fingerprint,
            "settings": {k: getattr(settings, k) for k in SETTINGS_RECORDED}}
    (data_dir / f"{args.out}_{args.layout}_info.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"{now_ist()}  Unity connected; fingerprint {json.dumps(fingerprint)}", flush=True)

    infra_streak = 0
    with httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=30.0) as client:
        for i, m in enumerate(plan):
            if not bridge.is_connected() and not wait_for_unity(bridge, 120.0):
                print("Unity disconnected; stopping.", flush=True)
                break
            try:
                start_obs = bridge.reset(m["start"]["x"], m["start"]["z"], m["start"]["heading_deg"], m["speed"])
            except BridgeError as e:
                print(f"[{i + 1}/{len(plan)}] reset failed: {e}; skipped", flush=True)
                continue
            host.configure(m["driver"], m["seed"], m["onset"])
            t0 = time.monotonic()
            mission_id, status = run_mission(client, args.max_steps, args.mission_timeout)
            wall = time.monotonic() - t0
            mdir = runs_dir / mission_id
            report = json.loads((mdir / "report.json").read_text(encoding="utf-8")) if (mdir / "report.json").exists() else {}
            for jpg in mdir.glob("step_*.jpg"):
                jpg.unlink()
            reason = report.get("reason", "")
            infra = any(s in reason for s in INFRA_ERRORS)
            line = {"mission_id": mission_id, "layout": args.layout, "plan": args.plan, "index": i,
                    "driver": m["driver"], "fault": None if m["driver"] == "good" else m["driver"],
                    "onset": m["onset"], "seed": m["seed"], "start": m["start"], "speed": m["speed"],
                    **({"repeat_of": m["repeat_of"]} if "repeat_of" in m else {}),
                    "start_zones": start_obs.get("zones", []), "outcome": status, "reason": reason,
                    "steps": report.get("steps"), "commands_from_recovery": report.get("commands_from_recovery"),
                    "wall_s": round(wall, 1), "infra_error": infra, "logged": now_ist()}
            with manifest.open("a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
            steps = report.get("steps") or 0
            print(f"{now_ist()}  [{i + 1}/{len(plan)}] {m['driver']:<13} onset={m['onset']} -> {status:<9} "
                  f"steps={steps:<3} {wall:5.1f}s ({wall / max(steps, 1):.2f} s/step)  {reason[:70]}", flush=True)
            infra_streak = infra_streak + 1 if infra else 0
            if infra_streak >= 3:
                print("three infrastructure failures in a row; stopping.", flush=True)
                break
    server.should_exit = True
    time.sleep(1.0)
    print(f"{now_ist()}  done; manifest {manifest.relative_to(REPO)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
