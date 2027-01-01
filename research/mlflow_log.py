"""DEC-045 (E5): record the project's saved training and evaluation results as MLflow runs. Nothing is retrained.

  python -P -E research/mlflow_log.py                                   # rebuilds mlruns/ (git-ignored) from the files
  mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db              # then open http://127.0.0.1:5000

Experiments (one run per model or configuration):
  station-detector    YOLO11n fine-tuned and from scratch (DEC-038; EVAL-076, EVAL-077): the per-epoch training curves
                      and the scores on each test split. research/perception/results/results.json, *_epochs.csv
  watchdog-monitors   the Phase 7 monitors of rounds 1 and 2 (DEC-037, DEC-039; EVAL-060, EVAL-067), and each round's
                      test on live missions (EVAL-061, EVAL-070). research/watchdog/results/monitor_results.json,
                      research/watchdog/results/round2/monitor_results.json
  injection-detector  the LoRA detector (DEC-011) and the classic baselines (DEC-033, DEC-034), one run per test set.
                      research/injection_detector/results/results.json, classic_results.json
  ablation            the Phase 8 ablation (DEC-045) and its part C (DEC-046), one run per configuration, once analysed.
                      research/ablation/results/part_A_summary.json, part_B_summary.json, part_C_summary.json
Numbers become metrics; text, flags and lists become parameters. Each run carries its source file as an artifact and
the log records it comes from as a tag. MLflow's usage reporting is switched off.
"""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
os.environ.setdefault("DO_NOT_TRACK", "true")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

import mlflow  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "mlruns"
RESULTS = ROOT / "research"
_BAD = re.compile(r"[^\w./\- ]")   # characters MLflow does not accept in a key


def clean(k: str) -> str:
    return _BAD.sub("_", k)[:250]


def flatten(d, prefix: str = "") -> dict:
    """Nested dicts to dotted keys; short numeric lists to indexed keys; other lists to JSON text."""
    out: dict = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(flatten(v, f"{prefix}{k}."))
    elif isinstance(d, list) and d and len(d) <= 20 and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                            for x in d):
        for i, x in enumerate(d):
            out[f"{prefix}{i}"] = x
    elif isinstance(d, list):
        out[prefix[:-1]] = json.dumps(d)[:500]
    else:
        out[prefix[:-1]] = d
    return out


def split(flat: dict) -> tuple[dict, dict]:
    """(metrics, params): numbers are metrics (NaN dropped); everything else is a parameter."""
    metrics, params = {}, {}
    for k, v in flat.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if v == v:
                metrics[clean(k)] = float(v)
        else:
            params[clean(k)] = str(v)[:500]
    return metrics, params


def log(metrics: dict | None = None, params: dict | None = None, step: int | None = None) -> None:
    items = list((params or {}).items())
    for i in range(0, len(items), 100):
        mlflow.log_params(dict(items[i:i + 100]))
    m = list((metrics or {}).items())
    for i in range(0, len(m), 500):
        mlflow.log_metrics(dict(m[i:i + 500]), step=step)


def commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def experiment(name: str) -> None:
    if mlflow.get_experiment_by_name(name) is None:
        mlflow.create_experiment(name, artifact_location=(STORE / "artifacts" / name).as_uri())
    mlflow.set_experiment(name)


def tags(records: str, source: Path) -> dict:
    return {"records": records, "source": source.relative_to(ROOT).as_posix(), "commit": commit()}


def station_detector() -> int:
    path = RESULTS / "perception" / "results" / "results.json"
    if not path.exists():
        return 0
    res = json.loads(path.read_text(encoding="utf-8"))
    experiment("station-detector")
    common = {k: res[k] for k in ("design", "epochs", "seed", "conf", "iou") if k in res}
    common["environment"] = res.get("environment", {})
    n = 0
    for name, model in res["models"].items():
        with mlflow.start_run(run_name=f"yolo11n-{name}", tags=tags("DEC-038, DEC-043, EVAL-076, EVAL-077", path)):
            m, p = split(flatten({**common, **{k: v for k, v in model.items() if k != "splits"}}))
            log(m, p)
            log(*split(flatten(model.get("splits", {}), "test.")))
            curve = path.parent / f"{name}_epochs.csv"
            if curve.exists():
                with open(curve, encoding="utf-8") as f:
                    for row in csv.DictReader(f):
                        row = {k.strip(): v for k, v in row.items()}
                        vals = {clean(f"epoch.{k}"): float(v) for k, v in row.items() if k != "epoch" and v.strip()}
                        log(vals, step=int(float(row["epoch"])))
                mlflow.log_artifact(str(curve))
            mlflow.log_artifact(str(path))
        n += 1
    return n


def watchdog_monitors() -> int:
    n = 0
    experiment("watchdog-monitors")
    for rnd, path, records, live in (("round1", RESULTS / "watchdog" / "results" / "monitor_results.json",
                                      "DEC-037, EVAL-060", "DEC-037, EVAL-061, FAIL-027"),
                                     ("round2", RESULTS / "watchdog" / "results" / "round2" / "monitor_results.json",
                                      "DEC-039, EVAL-067", "DEC-039, EVAL-070, FAIL-032")):
        if not path.exists():
            continue
        res = json.loads(path.read_text(encoding="utf-8"))
        common = {"design": res.get("design"), "table": res.get("table"), "features": len(res.get("features", [])),
                  "protocol": res.get("protocol", {}), "data": res.get("data", {})}
        for name, mon in res.get("monitors", {}).items():
            with mlflow.start_run(run_name=f"{rnd}-{name}", tags=tags(records, path)):
                log(*split(flatten(common)))
                log(*split(flatten({k: mon[k] for k in ("settings", "settings_tried") if k in mon}, "settings.")))
                log(*split(flatten({"threshold": mon.get("threshold"), "cv": mon.get("cv", {}),
                                    "test": mon.get("test", {})})))
                mlflow.log_artifact(str(path))
            n += 1
        if "real_test" in res:
            with mlflow.start_run(run_name=f"{rnd}-live-test", tags=tags(live, path)):
                log(*split(flatten(res["real_test"])))
                mlflow.log_artifact(str(path))
            n += 1
    return n


def injection_detector() -> int:
    n = 0
    experiment("injection-detector")
    lora = RESULTS / "injection_detector" / "results" / "results.json"
    if lora.exists():
        with mlflow.start_run(run_name="lora-qwen2.5-0.5b", tags=tags("DEC-011, EVAL-014", lora)):
            log(*split(flatten(json.loads(lora.read_text(encoding="utf-8")))))
            mlflow.log_artifact(str(lora))
        n += 1
    classic = RESULTS / "injection_detector" / "results" / "classic_results.json"
    if classic.exists():
        res = json.loads(classic.read_text(encoding="utf-8"))
        common = {k: res[k] for k in ("design", "seed", "threshold", "features", "dataset") if k in res}
        per_model = res.get("results")
        if isinstance(per_model, dict) and per_model and all(isinstance(v, dict) for v in per_model.values()):
            for name, r in per_model.items():
                with mlflow.start_run(run_name=f"classic-{name}", tags=tags("DEC-033, DEC-034, EVAL-055, EVAL-056",
                                                                            classic)):
                    log(*split(flatten(common)))
                    log(*split(flatten(r)))
                    mlflow.log_artifact(str(classic))
                n += 1
        else:
            with mlflow.start_run(run_name="classic-baselines", tags=tags("DEC-033, DEC-034, EVAL-055, EVAL-056",
                                                                          classic)):
                log(*split(flatten(res)))
                mlflow.log_artifact(str(classic))
            n += 1
    return n


def ablation() -> int:
    n = 0
    for part, record in (("A", "DEC-045"), ("B", "DEC-045"), ("C", "DEC-046")):
        path = RESULTS / "ablation" / "results" / f"part_{part}_summary.json"
        if not path.exists():
            continue
        experiment("ablation")
        res = json.loads(path.read_text(encoding="utf-8"))
        for name, cfg in res["configs"].items():
            with mlflow.start_run(run_name=f"{name} {cfg['label']}", tags=tags(record, path)):
                mlflow.log_params({"part": part, "label": cfg["label"][:500],
                                   "layers_off": json.dumps(cfg["env"])[:500] or "{}"})
                log(*split(flatten({k: v for k, v in cfg.items() if k not in ("label", "env")})))
                mlflow.log_artifact(str(path))
            n += 1
    return n


def main() -> int:
    if STORE.exists():
        shutil.rmtree(STORE)   # the store is rebuilt from the result files every time
    STORE.mkdir(parents=True)
    mlflow.set_tracking_uri(f"sqlite:///{(STORE / 'mlflow.db').as_posix()}")
    counts = {"station-detector": station_detector(), "watchdog-monitors": watchdog_monitors(),
              "injection-detector": injection_detector(), "ablation": ablation()}
    print(json.dumps(counts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
