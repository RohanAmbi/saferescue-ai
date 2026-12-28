"""Phase 6 (DEC-044): the backend's detector on the 806 recorded live frames, against EVAL-077.

Each frame is read from its mission folder (runs/..., as the run logger saved it), handed to the backend's
`StationModel` as the Unity bridge delivers it (base64 JPEG), and compared with the fine-tuned model's predictions of
EVAL-077 (data/perception/review/predictions.csv, made from the dataset's copies of the same frames): the same answer
at the threshold, the best confidence within 0.001, the best box within 1 pixel. Also checks that the logged frames are
byte-identical to the dataset's copies, and times each frame (one at a time, as in a mission).

Usage: python -P -E research/perception/detector_replay.py     -> research/perception/results/detector_replay.json
"""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from saferescue.config import Settings  # noqa: E402
from saferescue.detector import StationModel  # noqa: E402

DATA = ROOT / "data" / "perception"
OUT = ROOT / "research" / "perception" / "results" / "detector_replay.json"
CONF_TOL, BOX_TOL = 1e-3, 1.0


def main() -> None:
    s = Settings(_env_file=None)
    frames = list(csv.DictReader(open(DATA / "live" / "frames.csv", encoding="utf-8")))
    expected: dict[str, tuple[float, list[float] | None]] = {}
    for r in csv.DictReader(open(DATA / "review" / "predictions.csv", encoding="utf-8")):
        if r["model"] == "fine_tuned" and r["split"] == "live" and float(r["conf"]) > expected.get(r["id"], (0.0,))[0]:
            expected[r["id"]] = (float(r["conf"]), [float(r[k]) for k in ("x0", "y0", "x1", "y1")])

    model = StationModel.load(s.detector_model)
    rows, ms, identical = [], [], 0
    for f in frames:
        raw = (ROOT / f["frame"].replace("\\", "/")).read_bytes()
        identical += raw == (DATA / "yolo" / "images" / "live" / f"{f['id']}.jpg").read_bytes()
        t0 = time.perf_counter()
        boxes = model.predict(base64.b64encode(raw).decode())
        ms.append((time.perf_counter() - t0) * 1000)
        conf, box = (boxes[0][1], boxes[0][0]) if boxes else (0.0, None)
        e_conf, e_box = expected.get(f["id"], (0.0, None))
        box_diff = (max(abs(a - b) for a, b in zip(box, e_box)) if box and e_box
                    else 0.0 if box is None and e_box is None else None)
        rows.append({"id": f["id"], "conf": round(conf, 4), "expected": e_conf, "conf_diff": abs(conf - e_conf),
                     "box_diff": box_diff,
                     "same_answer": (conf >= s.detector_threshold) == (e_conf >= s.detector_threshold)})

    bad = [r for r in rows if not r["same_answer"] or r["conf_diff"] > CONF_TOL
           or r["box_diff"] is None or r["box_diff"] > BOX_TOL]
    ms_sorted = sorted(ms)
    out = {
        "created": datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%d-%m-%Y %H:%M:%S IST"),
        "design": "DEC-044", "compared_with": "EVAL-077 predictions (fine_tuned, live)",
        "model": s.detector_model.name, "model_sha256": hashlib.sha256(s.detector_model.read_bytes()).hexdigest(),
        "threshold": s.detector_threshold, "frames": len(rows),
        "logged_frames_identical_to_dataset_copies": identical,
        "same_answer": sum(r["same_answer"] for r in rows),
        "station_answers": sum(r["conf"] >= s.detector_threshold for r in rows),
        "max_conf_diff": round(max(r["conf_diff"] for r in rows), 6),
        "max_box_diff_px": max((r["box_diff"] for r in rows if r["box_diff"] is not None), default=0.0),
        "tolerances": {"conf": CONF_TOL, "box_px": BOX_TOL},
        "mismatches": bad,
        "ms_per_frame": {"median": round(statistics.median(ms), 1), "p90": round(ms_sorted[int(0.9 * (len(ms) - 1))], 1),
                         "max": round(ms_sorted[-1], 1)},
        "checks_pass": not bad and identical == len(rows),
    }
    OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "mismatches"}, indent=1))
    print("mismatches:", len(bad))


if __name__ == "__main__":
    main()
