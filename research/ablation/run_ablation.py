"""DEC-045: run the ablation's configurations (research/ablation/configs.json) with the Phase 7 generator.

  python -P -E research/ablation/run_ablation.py A --dry-run       # show what would run
  python -P -E research/ablation/run_ablation.py A                 # part A: every A configuration, every layout
  python -P -E research/ablation/run_ablation.py A A0 A2           # only some configurations
  python -P -E research/ablation/run_ablation.py B                 # part B: the real model (Colab must be up)
  python -P -E research/ablation/run_ablation.py C                 # part C (DEC-046): the sign from corridor starts

One Unity session per layout and Unity option set; inside it the configurations run one after another, each a separate
generator run (research/watchdog/generate_data.py) with the part's seed for that layout, so every configuration gets the
same missions. A configuration's switches reach the generator's in-process backend as SAFERESCUE_* environment
variables (anything else keeps the shipped default). A configuration and layout already in its manifest
(research/watchdog/data/abl_<config>_manifest.jsonl) is skipped, or resumed with the generator's --skip if it stopped
part-way. Before each launch: no other Unity editor running (FIX-023) and any leftover project Temp folder moved aside
(FIX-028); each session has a time limit and is closed by its own process id. Each run writes a launch record,
research/ablation/data/abl_<config>_<layout>_launch.json (switches, arguments, times, exit code, commit). Unity logs and
moved Temp folders go to $ABL_LOGS (default: the system temp folder).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CONFIGS = HERE / "configs.json"
LAUNCHES = HERE / "data"
GENERATOR = ROOT / "research" / "watchdog" / "generate_data.py"
MANIFESTS = ROOT / "research" / "watchdog" / "data"
UNITY_PROJECT = ROOT / "unity" / "SafeRescueSim"
UNITY_EXE = os.environ.get("UNITY_EXE", "C:/Program Files/Unity/Hub/Editor/6000.6.6f1/Editor/Unity.exe")
KEEP_ENV = ("SAFERESCUE_VLM_URL", "SAFERESCUE_VLM_API_KEY")   # never set by a configuration; normally in backend/.env
IST = timezone(timedelta(hours=5, minutes=30))


def now() -> str:
    return datetime.now(IST).strftime("%d-%m-%Y %H:%M:%S IST")


def load(path: Path = CONFIGS) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sessions(spec: dict, part: str, chosen: list[str] | None = None) -> list[dict]:
    """The Unity sessions of a part in run order: per layout, one session per set of Unity arguments, holding the
    chosen configurations in configs.json order."""
    names = [n for n, c in spec["configs"].items() if c["part"] == part]
    unknown = sorted(set(chosen or []) - set(names))
    if unknown:
        raise ValueError(f"not configurations of part {part}: {', '.join(unknown)}")
    names = [n for n in names if not chosen or n in chosen]
    out = []
    for layout, seed in spec["parts"][part]["layouts"].items():
        groups: dict[tuple, list[str]] = {}
        for n in names:
            groups.setdefault(tuple(spec["configs"][n].get("unity", [])), []).append(n)
        out += [{"layout": layout, "seed": seed, "unity_args": list(k), "configs": v} for k, v in groups.items()]
    return out


def planned_missions(spec: dict, part: str, name: str) -> int:
    return int(spec["configs"][name].get("missions", spec["parts"][part].get("missions", 0)))


def generator_command(spec: dict, part: str, name: str, layout: str, seed: int, skip: int = 0) -> list[str]:
    cmd = [sys.executable, "-P", "-E", "-u", str(GENERATOR), "--layout", layout, "--seed", str(seed),
           "--out", f"abl_{name}", "--unity-wait", "1200", *spec["parts"][part]["generator"]]
    if "missions" in spec["configs"][name]:
        cmd += ["--missions", str(spec["configs"][name]["missions"])]
    if skip:
        cmd += ["--skip", str(skip)]
    return cmd


def environment(spec: dict, name: str, base: dict | None = None) -> dict:
    """The process environment for one configuration: no SAFERESCUE_* switch but this configuration's."""
    env = {k: v for k, v in (os.environ if base is None else base).items()
           if not k.startswith("SAFERESCUE_") or k in KEEP_ENV}
    env.update(spec["configs"][name]["env"])
    return env


def done_missions(name: str, layout: str) -> int:
    m = MANIFESTS / f"abl_{name}_manifest.jsonl"
    if not m.exists():
        return 0
    return sum(1 for line in m.read_text(encoding="utf-8").splitlines()
               if line.strip() and json.loads(line).get("layout") == layout)


def unity_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Unity.exe"], capture_output=True, text=True).stdout
    return "Unity.exe" in out


def wait_no_unity(timeout_s: float = 300.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while unity_running():
        if time.monotonic() > deadline:
            return False
        time.sleep(2.0)
    return True


def move_temp(logs: Path, tag: str) -> str | None:
    """FIX-028: a force-closed editor leaves the project's Temp folder behind, and the next start can wait on a
    "Scene Backup Detected" dialog (FAIL-031); a normal exit deletes it, so a leftover one is moved aside first."""
    temp = UNITY_PROJECT / "Temp"
    if not temp.exists():
        return None
    dest = logs / f"unity_Temp_{tag}_{datetime.now(IST).strftime('%H%M%S')}"
    shutil.move(str(temp), str(dest))
    return str(dest)


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def main(argv: list[str] | None = None) -> int:
    spec = load()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("part", choices=sorted(spec["parts"]))
    ap.add_argument("configs", nargs="*", help="configurations to run (default: all of the part)")
    ap.add_argument("--dry-run", action="store_true", help="print the sessions and commands, launch nothing")
    args = ap.parse_args(argv)
    part = spec["parts"][args.part]
    plan = sessions(spec, args.part, args.configs)
    logs = Path(os.environ.get("ABL_LOGS") or Path(os.environ.get("TEMP", "/tmp")) / "saferescue_ablation")

    for sess in plan:
        todo = []
        for name in sess["configs"]:
            n, done = planned_missions(spec, args.part, name), done_missions(name, sess["layout"])
            if done >= n:
                print(f"{now()}  {name} {sess['layout']}: all {n} missions already in the manifest; skipped", flush=True)
            else:
                todo.append((name, done))
        sess["todo"] = todo
        for name, done in todo:
            env = spec["configs"][name]["env"]
            print(f"{now()}  plan: {sess['layout']:<6} {name} ({spec['configs'][name]['label']}) "
                  f"{'resume after ' + str(done) + ' ' if done else ''}env {env or '{}'} unity {sess['unity_args']}",
                  flush=True)
            if args.dry_run:
                print("        " + " ".join(generator_command(spec, args.part, name, sess["layout"], sess["seed"], done)),
                      flush=True)
    if args.dry_run:
        return 0

    logs.mkdir(parents=True, exist_ok=True)
    LAUNCHES.mkdir(parents=True, exist_ok=True)
    for sess in plan:
        if not sess["todo"]:
            continue
        layout = sess["layout"]
        if not wait_no_unity():
            print(f"{now()}  {layout}: another Unity editor is still running after 5 min; stopping", flush=True)
            return 3
        time.sleep(10)
        moved = move_temp(logs, f"abl_{args.part}_{layout}")
        if moved:
            print(f"{now()}  {layout}: moved Unity's leftover Temp folder aside (FIX-028): {moved}", flush=True)
        tag = "_".join(sess["unity_args"]).strip("-") or "plain"
        unity_log = logs / f"unity_abl_{args.part}_{layout}_{tag}.log"
        cmd = [UNITY_EXE, "-projectPath", str(UNITY_PROJECT), "-executeMethod",
               "SafeRescue.EditorTools.PlayModeHarness.Run", "-layout", layout,
               "-playSeconds", str(part["play_seconds"]), "-logFile", str(unity_log), *sess["unity_args"]]
        print(f"{now()}  {layout}: launching Unity {sess['unity_args'] or ''}(closes itself after "
              f"{part['play_seconds'] // 3600} h at the latest); log {unity_log}", flush=True)
        unity = subprocess.Popen(cmd)
        stop = False
        try:
            for name, done in sess["todo"]:
                gen = generator_command(spec, args.part, name, layout, sess["seed"], done)
                record = {"config": name, "label": spec["configs"][name]["label"], "part": args.part,
                          "layout": layout, "seed": sess["seed"], "env": spec["configs"][name]["env"],
                          "unity_args": sess["unity_args"], "generator_args": gen[4:], "resumed_after": done,
                          "unity_pid": unity.pid, "commit": git_commit(), "started": now()}
                print(f"{now()}  {layout}: {name} ({record['label']}) starting", flush=True)
                code = subprocess.run(gen, cwd=ROOT, env=environment(spec, name)).returncode
                record.update(ended=now(), exit_code=code, missions_in_manifest=done_missions(name, layout))
                suffix = f"_resume{done}" if done else ""
                (LAUNCHES / f"abl_{name}_{layout}_launch{suffix}.json").write_text(json.dumps(record, indent=2),
                                                                                  encoding="utf-8")
                print(f"{now()}  {layout}: {name} finished, generator exit {code}, "
                      f"{record['missions_in_manifest']} missions in the manifest", flush=True)
                if code != 0:
                    print(f"{now()}  {layout}: the generator failed; stopping (rerun to resume)", flush=True)
                    stop = True
                    break
        finally:
            if unity.poll() is None:
                subprocess.run(["taskkill", "/PID", str(unity.pid), "/T", "/F"], capture_output=True)
            try:
                unity.wait(timeout=120)
            except subprocess.TimeoutExpired:
                pass
            print(f"{now()}  {layout}: Unity closed", flush=True)
        if stop:
            return 1
    print(f"{now()}  part {args.part} done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
