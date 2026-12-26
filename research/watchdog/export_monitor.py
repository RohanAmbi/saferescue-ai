"""DEC-041: export round 2's frozen logistic regression for the live watchdog, and check the export.

  python -P -E research/watchdog/export_monitor.py

1. Loads results/round2/frozen_monitors.pkl (checked against the hash its `sim` run recorded, EVAL-067) and writes the
   logistic regression as plain numbers to backend/saferescue/watchdog_model.json.
2. Checks that the backend's scoring of that file equals the pickled model's on every step of the 21 nav-v8 live
   missions (data/steps_live.csv.gz with the 9 of EVAL-061, data/steps_live2.csv.gz with the 12 of EVAL-070).
3. Replays the 12 round-2 live logs (runs/live2/, local, git-ignored) step by step through the backend's live watchdog:
   its features must equal the step table's, and its first alarms EVAL-070's.
4. Writes a trimmed copy of one replayed log (the lines the step table reads) as a backend test fixture.
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (HERE, ROOT / "backend"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
from build_table import _ACT, features, read_steps  # noqa: E402
from train_monitor import load_frozen, now  # noqa: E402

from saferescue.watchdog import DECIMALS, MODEL_PATH, LinearModel, Watchdog, step_rows  # noqa: E402

DATA = HERE / "data"
ROUND2 = HERE / "results" / "round2"
FIXTURE_MISSION = "m-d77df155"   # 40 steps; EVAL-070: logistic regression's first alarm at step 21
FIXTURE = ROOT / "backend" / "tests" / "data" / f"watchdog_replay_{FIXTURE_MISSION}.jsonl.gz"
LIVE_TABLES = (("steps_live.csv.gz", "real_test_missions.json"), ("steps_live2.csv.gz", "live2_test_missions.json"))
TRIM = {"observe": ("pose", "zones"), "decide": ("prompt", "prompt_version"), "validate": (), "guardrail": (),
        "act": ("result",)}   # what build_table.read_steps reads from each node's events


def export() -> tuple[object, float]:
    frozen, digest = load_frozen(ROUND2)
    entry = frozen["monitors"]["logistic_regression"]
    mon, threshold = entry["model"], float(entry["threshold"])
    imp, scaler, lr = (mon.model.named_steps[k] for k in ("simpleimputer", "standardscaler", "logisticregression"))
    stats = imp.statistics_
    keep_empty = bool(getattr(imp, "keep_empty_features", False))
    spec = {
        "name": "logistic_regression", "design": "DEC-041", "created": now(),
        "trained": "round 2 (DEC-039), frozen in EVAL-067; live test EVAL-070",
        "source": "research/watchdog/results/round2/frozen_monitors.pkl", "source_sha256": digest,
        "pipeline": "median fill with missing-value indicators -> standard scaling -> logistic regression",
        "features": list(mon.features),
        "medians": [None if np.isnan(v) else float(v) for v in stats],
        "kept": [i for i, v in enumerate(stats) if keep_empty or not np.isnan(v)],
        "indicator_features": [int(i) for i in imp.indicator_.features_] if imp.add_indicator else [],
        "mean": [float(v) for v in scaler.mean_], "scale": [float(v) for v in scaler.scale_],
        "coef": [float(v) for v in lr.coef_[0]], "intercept": float(lr.intercept_[0]),
        "threshold": threshold, "alarm": "score above the threshold on two consecutive steps",
        "decimals": DECIMALS,
    }
    MODEL_PATH.write_text(json.dumps(spec, indent=1) + "\n", encoding="utf-8")
    print(f"exported {spec['name']} ({len(spec['features'])} inputs, {len(spec['coef'])} columns, threshold "
          f"{threshold:.6f}) -> {MODEL_PATH.relative_to(ROOT)}")
    return mon, threshold


def check_scores(mon, model: LinearModel) -> None:
    worst, steps, missions = 0.0, 0, 0
    for table, listing in LIVE_TABLES:
        df = pd.read_csv(DATA / table)
        df = df[df["mission"].isin(json.loads((DATA / listing).read_text(encoding="utf-8"))["main"])]
        a = mon.score(df)
        b = model.scores(df[model.features].to_numpy(float))
        worst, steps, missions = max(worst, float(np.max(np.abs(a - b)))), steps + len(df), missions + df["mission"].nunique()
    print(f"scores: exported vs pickled, {steps} steps of {missions} live missions: largest difference {worst:.2e}")
    assert worst < 1e-9, "the exported model does not reproduce the pickled one"


def replay(model: LinearModel) -> None:
    results = json.loads((ROUND2 / "monitor_results.json").read_text(encoding="utf-8"))["real_test"]["main"]["missions"]
    table = pd.read_csv(DATA / "steps_live2.csv.gz")
    print(f"{'mission':11s} {'EVAL-070 first alarm':>21s} {'live replay':>12s} {'feature diff':>13s}")
    ok = True
    for mission in sorted(results):
        events = [json.loads(line) for line in
                  (ROOT / "runs" / "live2" / mission / "steps.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        rows = step_rows(events)
        live = np.round(np.array([[r[f] for f in model.features] for r in rows], float), DECIMALS)
        want = table[table["mission"] == mission].sort_values("step")[model.features].to_numpy(float)
        diff = float(np.nanmax(np.abs(live - want))) if live.shape == want.shape else float("inf")
        nan_match = live.shape == want.shape and bool((np.isnan(live) == np.isnan(want)).all())
        wd, first = Watchdog("log", model=model), None
        for i, ev in enumerate(events):
            if (ev.get("node") == "act" and (ev.get("data") or {}).get("result") and _ACT.match(ev.get("message", ""))
                    and (alarm := wd.after_step(events[:i + 1])) and first is None):
                first = alarm["step"]
        expected = results[mission]["logistic_regression"]["first_alarm_step"]
        good = first == expected and diff < 1e-9 and nan_match
        ok &= good
        print(f"{mission:11s} {str(expected):>21s} {str(first):>12s} {diff:13.1e}{'' if good else '   MISMATCH'}")
    assert ok, "the live watchdog does not reproduce EVAL-070"


def write_fixture() -> None:
    lines = (ROOT / "runs" / "live2" / FIXTURE_MISSION / "steps.jsonl").read_text(encoding="utf-8").splitlines()
    full = [json.loads(line) for line in lines if line.strip()]
    trimmed = []
    for ev in full:
        node = ev.get("node")
        if node not in TRIM:
            continue
        out = {"node": node, "message": ev.get("message", "")}
        data = {k: v for k, v in (ev.get("data") or {}).items() if k in TRIM[node]}
        if data:
            out["data"] = data
        trimmed.append(out)
    text = "".join(json.dumps(ev, ensure_ascii=False) + "\n" for ev in trimmed)
    assert "trycloudflare" not in text and "api_key" not in text.lower()
    as_lines = text.splitlines()
    assert pd.DataFrame(features(read_steps(as_lines))).equals(pd.DataFrame(features(read_steps(lines)))), \
        "trimming changed the features"
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    with open(FIXTURE, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as f:
        f.write(text.encode("utf-8"))
    print(f"fixture: {len(trimmed)} of {len(full)} events of {FIXTURE_MISSION} -> {FIXTURE.relative_to(ROOT)} "
          f"({FIXTURE.stat().st_size} bytes)")


def main() -> None:
    mon, _ = export()
    model = LinearModel.load()
    check_scores(mon, model)
    replay(model)
    write_fixture()


if __name__ == "__main__":
    main()
