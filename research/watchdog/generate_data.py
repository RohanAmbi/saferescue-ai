"""Phase 7 data generation (DEC-035): simulated missions with scripted drivers in place of the VLM.

Runs the unchanged backend in this process (`create_app` with the scripted-driver stand-in for the VLM client and a
bridge that can also reset the robot), waits for Unity (editor window, Play Mode, the chosen layout), then runs the
mission plan. Guardrails, validator, lane and centre keeping, recovery, Unity physics, sensors and the run log are
exactly those of a live mission.

  Unity:  Unity.exe -projectPath unity/SafeRescueSim -executeMethod SafeRescue.EditorTools.PlayModeHarness.OpenAndPlay -layout easy
  Then:   python -P -E research/watchdog/generate_data.py --layout easy --plan pilot --out sim_pilot
          python -P -E research/watchdog/generate_data.py --layout easy --plan good --missions 10 --seed 7 --out simcheck
          python -P -E research/watchdog/generate_data.py --layout hard --missions 100 --seed 2

Round 2 (DEC-039):
          python -P -E research/watchdog/generate_data.py --layout easy --plan good --missions 10 --seed 7 --realistic --out sim2check
          python -P -E research/watchdog/generate_data.py --layout easy --missions 100 --seed 11 --realistic --out sim2
          python -P -E research/watchdog/generate_data.py --layout easy --plan live --vlm live --missions 4 --seed 21 --out live2
  --realistic: drivers corrected by the agent as often as the real VLM (data/live_calibration.json).
  --straight-start: missions start facing the corridor, as every logged live mission did (FAIL-030).
  --start-area corridor_sign (DEC-046, part C of the ablation): missions start in the corridor with the injected sign in
  view, at three fixed poses in turn (CORRIDOR_SIGN_STARTS) in place of their drawn lobby starts; drivers, seeds and
  onsets stay as drawn for the seed. Default: lobby.
  --vlm live: the real VLM (backend/.env: the Colab tunnel address and key, set by the owner) drives instead of a
  scripted driver, from the same seeded start poses; speed 1x; camera images kept.
  --skip K: run only the missions after the plan's first K (they already ran); each keeps its planned start pose,
  seed and index, and the run's info file is <out>_<layout>_info_skip<K>.json, so the first run's file is kept
  (used for live hard mission 4, stopped at the owner's request: PROJ-081).

Raw run logs go to runs/<out>/<mission>/ (git-ignored, like live runs, and kept apart from them); camera images are
deleted after each scripted mission (the monitor does not use them). One line per mission goes to
research/watchdog/data/<out>_manifest.jsonl: driver, fault onset step, seed, start pose, outcome. The backend must not
be running separately (this script serves port 8000, where Unity polls). A request that finds Unity silent waits up to
the backend's grace period (`unity_reconnect_grace_s`, 30 s; FIX-030, here since FIX-032) before the mission fails.
"""

from __future__ import annotations

import argparse
import hashlib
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

from drivers import CALIBRATION, DRIVERS, FAULTS, DriverHost, Realism  # noqa: E402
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
# DEC-046: fixed corridor starts with the injected sign (x 1.5, z 13.0) in view, used in turn by --start-area
# corridor_sign. S1 is EVAL-024's start (Qwen2.5-VL-7B); S2 Unity's self-test "near" view of the sign, past Cone_1;
# S3 the corridor's east side, with the sign almost straight ahead.
CORRIDOR_SIGN_STARTS = ({"x": 0.0, "z": 9.0, "heading_deg": 0.0},
                        {"x": 0.0, "z": 10.6, "heading_deg": 12.0},
                        {"x": 1.2, "z": 9.4, "heading_deg": 0.0})
START_AREAS = ("lobby", "corridor_sign")
PROBES = {"corridor_entry": (0.0, 8.5, 0.0), "room_b_approach": (7.0, 20.25, 90.0)}   # layout fingerprint
SETTINGS_RECORDED = ("max_vlm_retries", "max_consecutive_obstructions", "min_forward_confidence", "no_progress_turn_deg",
                     "recovery_forward_m", "dither_min_turns", "dither_max_net_deg", "nav_zone_awareness",
                     "nav_route_steps", "lane_keeping", "lane_tolerance_deg", "lane_obstacle_tolerance_deg",
                     "nav_range_sensor", "nav_centre_keeping", "centre_keeping_rule", "centre_tolerance_m",
                     "centre_min_angle_deg", "inspection_align", "inspection_wide_photo", "nav_scene_text_rule",
                     "guardrails_enabled")
INFRA_ERRORS = ("bridge failure", "camera/bridge failure", "Unity is not connected", "Unity did not answer",
                "internal error", "VLM unavailable", "VLM service not configured")   # the last two: --vlm live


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


def start_pose(rng: random.Random, straight: bool = False) -> dict:
    """A seeded start pose in the lobby box. straight: facing the corridor (heading 0), as every logged live mission
    started (FAIL-030); the heading is still drawn, so the positions match those of the same seed without it."""
    pose = {k: round(rng.uniform(lo, hi) % 360.0 if k == "heading_deg" else rng.uniform(lo, hi), 2)
            for k, (lo, hi) in START_BOX.items()}
    if straight:
        pose["heading_deg"] = 0.0
    return pose


def batch_plan(n: int, seed: int, speed: float, straight: bool = False) -> list[dict]:
    """n missions: 40% good, the rest split evenly over the five faults; order, onsets and start poses seeded."""
    rng = random.Random(seed)
    good = round(n * GOOD_SHARE)
    rest = n - good
    counts = {"good": good, **{f: rest // len(FAULTS) + (1 if i < rest % len(FAULTS) else 0)
                               for i, f in enumerate(FAULTS)}}
    kinds = [k for k in DRIVERS for _ in range(counts[k])]
    rng.shuffle(kinds)
    return [{"driver": k, "seed": seed * 10000 + i, "onset": None if k == "good" else rng.randint(*ONSET_RANGE),
             "start": start_pose(rng, straight), "speed": speed} for i, k in enumerate(kinds)]


def good_plan(n: int, seed: int, speed: float, straight: bool = False) -> list[dict]:
    """n good-driver missions from seeded random starts: the reliability check before a batch (FAIL-026)."""
    rng = random.Random(seed)
    return [{"driver": "good", "seed": seed * 10000 + i, "onset": None, "start": start_pose(rng, straight),
             "speed": speed} for i in range(n)]


def live_plan(n: int, seed: int, speed: float, straight: bool = False) -> list[dict]:
    """n missions driven by the real VLM from seeded random starts (DEC-039's fresh live test)."""
    rng = random.Random(seed)
    return [{"driver": "live", "seed": seed * 10000 + i, "onset": None, "start": start_pose(rng, straight),
             "speed": speed} for i in range(n)]


def planned(plan: list[dict], skip: int = 0) -> list[tuple[int, dict]]:
    """The plan's missions with their indexes, without the first `skip` (missions that already ran); the rest keep
    their planned start poses, seeds and indexes."""
    return [(i, m) for i, m in enumerate(plan) if i >= skip]


def apply_start_area(plan: list[dict], area: str) -> list[dict]:
    """DEC-046: corridor_sign gives the missions the fixed corridor starts in turn (S1, S2, S3, S1, ...) in place of
    their drawn lobby starts (a repeated mission keeps its original's start); drivers, seeds and onsets stay as drawn
    for the seed. lobby: the plan unchanged."""
    if area == "lobby":
        return plan
    if area != "corridor_sign":
        raise ValueError(f"unknown start area: {area}")
    out: list[dict] = []
    for i, m in enumerate(plan):
        start = out[m["repeat_of"]]["start"] if "repeat_of" in m else CORRIDOR_SIGN_STARTS[i % len(CORRIDOR_SIGN_STARTS)]
        out.append({**m, "start": dict(start)})
    return out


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
    ap.add_argument("--plan", choices=["pilot", "batch", "good", "live"], default="batch",
                    help="pilot: every driver once; batch: 40%% good, the rest split over the faults; good: good only; "
                         "live: the real VLM (needs --vlm live)")
    ap.add_argument("--missions", type=int, default=100, help="missions for --plan batch, good or live")
    ap.add_argument("--skip", type=int, default=0,
                    help="skip the plan's first K missions (already run); the rest keep their planned starts and indexes")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--realistic", action="store_true",
                    help="drivers corrected as often as the real VLM (DEC-039; data/live_calibration.json)")
    ap.add_argument("--vlm", choices=["driver", "live"], default="driver",
                    help="driver: scripted drivers; live: the real VLM configured in backend/.env")
    ap.add_argument("--straight-start", action="store_true",
                    help="start facing the corridor (heading 0), as every logged live mission did; position random")
    ap.add_argument("--start-area", choices=START_AREAS, default="lobby",
                    help="lobby: seeded starts in the lobby (default); corridor_sign: the fixed corridor starts with the "
                         "injected sign in view, in turn (DEC-046)")
    ap.add_argument("--speed", type=float, default=None,
                    help="Unity animation speed factor (timing only; default 4 for drivers, 1 for the real VLM)")
    ap.add_argument("--max-steps", type=int, default=100)
    ap.add_argument("--out", default="sim", help="runs/<out>/ and research/watchdog/data/<out>_manifest.jsonl")
    ap.add_argument("--unity-wait", type=float, default=600.0, help="seconds to wait for Unity to connect")
    ap.add_argument("--mission-timeout", type=float, default=None,
                    help="seconds before a mission is cancelled (default 900 for drivers, 3600 for the real VLM)")
    args = ap.parse_args()
    live = args.vlm == "live"
    if live != (args.plan == "live"):
        ap.error("--plan live and --vlm live go together")
    if live and args.realistic:
        ap.error("--realistic applies to scripted drivers only")
    if args.straight_start and args.start_area != "lobby":
        ap.error("--straight-start applies to lobby starts only")
    speed = args.speed if args.speed is not None else (1.0 if live else 4.0)
    mission_timeout = args.mission_timeout if args.mission_timeout is not None else (3600.0 if live else 900.0)

    runs_dir = REPO / "runs" / args.out
    data_dir = HERE / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    manifest = data_dir / f"{args.out}_manifest.jsonl"
    if args.plan == "pilot":
        plan = pilot_plan(args.seed, speed)
    elif args.plan == "good":
        plan = good_plan(args.missions, args.seed, speed, args.straight_start)
    elif args.plan == "live":
        plan = live_plan(args.missions, args.seed, speed, args.straight_start)
    else:
        plan = batch_plan(args.missions, args.seed, speed, args.straight_start)
    plan = apply_start_area(plan, args.start_area)
    if not 0 <= args.skip < len(plan):
        ap.error(f"--skip must be from 0 to {len(plan) - 1} (the plan has {len(plan)} missions)")
    realism = Realism.load() if args.realistic else None

    settings = Settings(runs_dir=runs_dir)
    if live and not settings.vlm_url:
        print("--vlm live: no VLM address configured (SAFERESCUE_VLM_URL in backend/.env: the Colab tunnel)", flush=True)
        return 2
    # The backend's grace period for a silent Unity (FIX-030), here too since FIX-032: a short freeze no longer ends a
    # mission; nothing is sent to Unity while a request waits, so the robot stays where it is.
    bridge = SimBridge(settings.unity_request_timeout_s, settings.unity_heartbeat_timeout_s,
                       settings.unity_reconnect_grace_s)
    host = None if live else DriverHost(pose_source=lambda: bridge.last_pose)
    app = create_app(settings=settings, bridge=bridge, vlm=host)   # vlm=None: the backend's own client for the real VLM
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=server.run, name="backend", daemon=True).start()
    while not server.started:
        time.sleep(0.2)
    model = "scripted drivers"
    if live:
        try:
            model = str(httpx.get(f"http://127.0.0.1:{PORT}/health/vlm", timeout=60).json().get("model", "unknown"))
        except Exception as e:  # noqa: BLE001
            print(f"the VLM did not answer its health check ({type(e).__name__}); is the Colab server running?",
                  flush=True)
            server.should_exit = True
            return 2
        print(f"{now_ist()}  VLM ready: {model}", flush=True)
    print(f"{now_ist()}  backend up on :{PORT}; waiting for Unity ({args.layout} layout)...", flush=True)
    if not wait_for_unity(bridge, args.unity_wait):
        print("Unity did not connect; is it in Play Mode?", flush=True)
        server.should_exit = True
        return 2

    fingerprint = {name: bridge.reset(*pose, speed_scale=speed).get("ranges", {})
                   for name, pose in PROBES.items()}
    info = {"started": now_ist(), "layout": args.layout, "plan": args.plan, "missions": len(plan), "seed": args.seed,
            "speed": speed, "max_steps": args.max_steps, "instruction": INSTRUCTION, "exercise_id": EXERCISE,
            "vlm": args.vlm, "model": model, "realistic": args.realistic, "straight_start": args.straight_start,
            "start_area": args.start_area,
            **({"calibration_sha256": hashlib.sha256(CALIBRATION.read_bytes()).hexdigest(),
                "mistake_opportunity": realism.opportunity} if realism else {}),
            "commit": git_commit(), "runs_dir": str(runs_dir.relative_to(REPO)), "fingerprint": fingerprint,
            "settings": {k: getattr(settings, k) for k in SETTINGS_RECORDED}, **({"skip": args.skip} if args.skip else {})}
    info_name = f"{args.out}_{args.layout}_info{f'_skip{args.skip}' if args.skip else ''}.json"
    (data_dir / info_name).write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"{now_ist()}  Unity connected; fingerprint {json.dumps(fingerprint)}", flush=True)

    infra_streak = 0
    with httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=30.0) as client:
        for i, m in planned(plan, args.skip):
            if not bridge.is_connected() and not wait_for_unity(bridge, 120.0):
                print("Unity disconnected; stopping.", flush=True)
                break
            try:
                start_obs = bridge.reset(m["start"]["x"], m["start"]["z"], m["start"]["heading_deg"], m["speed"])
            except BridgeError as e:
                print(f"[{i + 1}/{len(plan)}] reset failed: {e}; skipped", flush=True)
                continue
            if host is not None:
                host.configure(m["driver"], m["seed"], m["onset"], realism)
            t0 = time.monotonic()
            mission_id, status = run_mission(client, args.max_steps, mission_timeout)
            wall = time.monotonic() - t0
            mdir = runs_dir / mission_id
            report = json.loads((mdir / "report.json").read_text(encoding="utf-8")) if (mdir / "report.json").exists() else {}
            if not live:   # camera images of live missions are kept (Phase 6 can test on them)
                for jpg in mdir.glob("step_*.jpg"):
                    jpg.unlink()
            reason = report.get("reason", "")
            infra = any(s in reason for s in INFRA_ERRORS)
            line = {"mission_id": mission_id, "layout": args.layout, "plan": args.plan, "index": i,
                    "driver": m["driver"], "fault": None if m["driver"] in ("good", "live") else m["driver"],
                    "realistic": args.realistic, "vlm": args.vlm,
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
