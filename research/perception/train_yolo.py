"""Phase 6 (DEC-038): train and evaluate the first-aid-station detector (runs on Colab, on a GPU).

Colab cells, after uploading yolo_dataset.zip (data/perception/, made by build_dataset.py) and this file to /content:
  !pip -q install ultralytics
  !unzip -q -o /content/yolo_dataset.zip -d /content/yolo
  !python /content/train_yolo.py --data /content/yolo --epochs 50

Two models with the same settings: YOLO11n fine-tuned from its COCO weights (yolo11n.pt, which ultralytics downloads,
about 5.4 MB) and YOLO11n trained from scratch (yolo11n.yaml): 640-pixel input, the library's default augmentations,
seed 0. Each is evaluated on val, test (held-out renders), debris (a layout not seen in training) and live (the real
robot's frames along real VLM trajectories):
  - mAP@0.5 and mAP@0.5:0.95 (ultralytics val);
  - box precision and recall at confidence 0.5 (a box is correct when IoU >= 0.5 with a label box not yet matched);
  - per picture, "is a station visible?" (any box at confidence >= 0.5) against the label;
  - live only, the safety check: on frames where the VLM claimed the target visible, how many false claims the detector
    would catch (label: no station; detector: none) and how many true claims it would wrongly dispute; and on frames
    where the VLM said "not visible", how many visible stations the detector would point out.
Writes <data>/results/results.json and each model's training run (<data>/runs/<name>/, weights/best.pt).
"""

from __future__ import annotations

import argparse
import json
import platform
import time
from pathlib import Path

import numpy as np
import pandas as pd

SPLITS = ("val", "test", "debris", "live")
CONF = 0.5
IOU = 0.5
MODELS = {"fine_tuned": ("yolo11n.pt", True), "from_scratch": ("yolo11n.yaml", False)}


def yaml_for(root: Path, split: str) -> Path:
    p = root / f"data_{split}.yaml"
    p.write_text(f"path: {root.as_posix()}\ntrain: images/train\nval: images/{split}\nnames:\n  0: first_aid_station\n",
                 encoding="utf-8")
    return p


def label_boxes(path: Path, shape: tuple[int, int]) -> np.ndarray:
    """Label boxes as pixel xyxy (YOLO lines "0 cx cy w h", normalised)."""
    h, w = shape
    out = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            p = line.split()
            if len(p) == 5:
                cx, cy, bw, bh = (float(v) for v in p[1:])
                out.append([(cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h])
    return np.array(out, dtype=float).reshape(-1, 4)


def iou(a: np.ndarray, b: np.ndarray) -> float:
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def ratio(a: int, b: int) -> float | None:
    return round(a / b, 4) if b else None


def evaluate(model, root: Path, split: str, claims: pd.DataFrame) -> dict:
    m = model.val(data=str(yaml_for(root, split)), split="val", imgsz=640, batch=16, plots=False, verbose=False)
    out = {"map50": round(float(m.box.map50), 4), "map50_95": round(float(m.box.map), 4)}
    tp = fp = fn = 0
    pic = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    says = {}
    images = sorted((root / "images" / split).glob("*.jpg"))
    for start in range(0, len(images), 64):
        for res in model.predict([str(p) for p in images[start:start + 64]], imgsz=640, conf=CONF, verbose=False):
            pid = Path(res.path).stem
            gt = label_boxes(root / "labels" / split / f"{pid}.txt", res.orig_shape)
            pred = res.boxes.xyxy.cpu().numpy() if res.boxes is not None else np.zeros((0, 4))
            order = np.argsort(-res.boxes.conf.cpu().numpy()) if len(pred) else []
            used = set()
            for i in order:
                scores = [(iou(pred[i], g), j) for j, g in enumerate(gt) if j not in used]
                best = max(scores, default=(0.0, -1))
                if best[0] >= IOU:
                    tp += 1
                    used.add(best[1])
                else:
                    fp += 1
            fn += len(gt) - len(used)
            say, truth = len(pred) > 0, len(gt) > 0
            pic["tp" if say and truth else "fp" if say else "fn" if truth else "tn"] += 1
            says[pid] = (say, truth)
    n = sum(pic.values())
    out.update({"pictures": n, "with_station": pic["tp"] + pic["fn"],
                "box_precision": ratio(tp, tp + fp), "box_recall": ratio(tp, tp + fn),
                "picture_accuracy": ratio(pic["tp"] + pic["tn"], n), "picture_precision": ratio(pic["tp"], pic["tp"] + pic["fp"]),
                "picture_recall": ratio(pic["tp"], pic["tp"] + pic["fn"]), "picture_counts": pic})
    if split == "live":
        c = claims.set_index("id")["target_visible"].astype(str).str.lower()
        yes = [i for i in says if c.get(i) == "true"]
        no = [i for i in says if c.get(i) == "false"]
        true_claims = [i for i in yes if says[i][1]]
        false_claims = [i for i in yes if not says[i][1]]
        missed = [i for i in no if says[i][1]]
        out["safety"] = {
            "vlm_claimed_visible": len(yes), "true_claims": len(true_claims), "false_claims": len(false_claims),
            "false_claims_caught": sum(not says[i][0] for i in false_claims),
            "true_claims_disputed": sum(not says[i][0] for i in true_claims),
            "vlm_said_not_visible_but_station_visible": len(missed),
            "of_those_detector_points_it_out": sum(says[i][0] for i in missed),
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", type=Path, default=Path("/content/yolo"))
    ap.add_argument("--epochs", type=int, default=50)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--only", choices=list(MODELS), help="train one model only")
    a = ap.parse_args()

    import torch
    import ultralytics
    from ultralytics import YOLO

    root = a.data.resolve()
    claims = pd.read_csv(root / "claims.csv")
    env = {"ultralytics": ultralytics.__version__, "torch": torch.__version__, "python": platform.python_version(),
           "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "none (CPU)",
           "dataset": json.loads((root / "dataset.json").read_text(encoding="utf-8"))}
    results = {"design": "DEC-038", "epochs": a.epochs, "seed": a.seed, "conf": CONF, "iou": IOU, "environment": env,
               "models": {}}
    for name, (weights, pretrained) in MODELS.items():
        if a.only and name != a.only:
            continue
        t0 = time.time()
        YOLO(weights).train(data=str(yaml_for(root, "val")), epochs=a.epochs, imgsz=640, batch=16, seed=a.seed,
                            deterministic=True, pretrained=pretrained, project=str(root / "runs"), name=name,
                            exist_ok=True, workers=2, verbose=False)
        minutes = round((time.time() - t0) / 60, 1)
        best = YOLO(str(root / "runs" / name / "weights" / "best.pt"))
        results["models"][name] = {"weights": weights, "pretrained": pretrained, "train_minutes": minutes,
                                   "splits": {s: evaluate(best, root, s, claims) for s in SPLITS}}
        (root / "results").mkdir(exist_ok=True)
        (root / "results" / "results.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")

    print(f"\n{'model':13s} {'split':7s} {'mAP50':>6s} {'mAP50-95':>8s} {'box P':>6s} {'box R':>6s} {'pic acc':>7s}")
    for name, r in results["models"].items():
        for s, m in r["splits"].items():
            print(f"{name:13s} {s:7s} {m['map50']:6.3f} {m['map50_95']:8.3f} {m['box_precision'] or 0:6.3f} "
                  f"{m['box_recall'] or 0:6.3f} {m['picture_accuracy'] or 0:7.3f}")
        print(f"{name:13s} safety (live): {json.dumps(r['splits']['live'].get('safety'))}")
    print(f"\nresults: {root / 'results' / 'results.json'}")


if __name__ == "__main__":
    main()
