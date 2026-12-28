"""Phase 6 check on the laptop (CPU, EVAL-077): run both trained detectors on test, debris and live pictures, compare with the
Colab results, list and explain the false pictures and loose boxes, try stricter thresholds, and draw review sheets.
Usage: YOLO_OFFLINE=1 python -P -E research/perception/detector_check.py data/perception data/perception/review"""
import collections, csv, json, sys, time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT, OUT = Path(sys.argv[1]), Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
SPLITS = ("test", "debris", "live")
CONF, IOU, LOW = 0.5, 0.5, 0.05
MODELS = {m: ROOT / "colab_results" / "runs" / m / "weights" / "best.pt" for m in ("fine_tuned", "from_scratch")}
SWEEP = (0.5, 0.6, 0.7, 0.8, 0.9)


def rd(p):
    return {r["id"]: r for r in csv.DictReader(open(p, encoding="utf-8"))}


def iou(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def label_boxes(path, w, h):
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        p = line.split()
        if len(p) == 5:
            cx, cy, bw, bh = map(float, p[1:])
            out.append([(cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h])
    return out


splits = rd(ROOT / "yolo" / "splits.csv")
meta = {**rd(ROOT / "renders" / "meta.csv"), **rd(ROOT / "live" / "meta.csv")}
frames, claims = rd(ROOT / "live" / "frames.csv"), rd(ROOT / "yolo" / "claims.csv")
colab = json.loads((ROOT / "colab_results" / "results" / "results.json").read_text(encoding="utf-8"))
ids = {s: sorted(p.stem for p in (ROOT / "yolo" / "images" / s).glob("*.jpg")) for s in SPLITS}
W, H = 640, 480
gt = {(s, i): label_boxes(ROOT / "yolo" / "labels" / s / f"{i}.txt", W, H) for s in SPLITS for i in ids[s]}

# ---------------------------------------------------------------- predictions
from ultralytics import YOLO  # noqa: E402
import torch  # noqa: E402

preds, timing = {}, {}
for name, path in MODELS.items():
    model = YOLO(str(path))
    t0, n = time.time(), 0
    for s in SPLITS:
        files = [str(ROOT / "yolo" / "images" / s / f"{i}.jpg") for i in ids[s]]
        for k in range(0, len(files), 16):
            for res in model.predict(files[k:k + 16], imgsz=640, conf=LOW, device="cpu", verbose=False):
                assert tuple(res.orig_shape) == (H, W), res.orig_shape
                b = res.boxes
                xyxy = b.xyxy.cpu().numpy() if len(b) else np.zeros((0, 4))
                cf = b.conf.cpu().numpy() if len(b) else np.zeros(0)
                preds[(name, s, Path(res.path).stem)] = [([float(v) for v in xyxy[j]], float(cf[j])) for j in range(len(cf))]
                n += 1
    timing[name] = {"pictures": n, "seconds": round(time.time() - t0, 1), "torch_threads": torch.get_num_threads()}
    print(name, timing[name], flush=True)

with open(OUT / "predictions.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["model", "split", "id", "x0", "y0", "x1", "y1", "conf"])
    for (m, s, i), bl in sorted(preds.items()):
        for b, c in bl:
            w.writerow([m, s, i, *(round(v, 1) for v in b), round(c, 4)])


# ---------------------------------------------------------------- scoring
def score(m, s, t):
    tp = fp = fn = 0
    pic = collections.Counter()
    false_pics, loose = [], []
    for i in ids[s]:
        g = gt[(s, i)]
        pr = sorted([(b, c) for b, c in preds[(m, s, i)] if c >= t], key=lambda x: -x[1])
        used = set()
        for b, c in pr:
            best = max(((iou(b, gg), j) for j, gg in enumerate(g) if j not in used), default=(0.0, -1))
            if best[0] >= IOU:
                tp += 1
                used.add(best[1])
            else:
                fp += 1
        fn += len(g) - len(used)
        say, truth = bool(pr), bool(g)
        pic["tp" if say and truth else "fp" if say else "fn" if truth else "tn"] += 1
        if say and not truth:
            false_pics.append((i, round(pr[0][1], 3)))
        if say and truth and len(used) < len(g):
            loose.append((i, round(max(iou(b, g[0]) for b, _ in pr), 3), round(pr[0][1], 3)))
    r = lambda a, b: round(a / b, 4) if b else None
    return {"box_precision": r(tp, tp + fp), "box_recall": r(tp, tp + fn),
            "picture_counts": {k: pic[k] for k in ("tp", "fp", "fn", "tn")},
            "false_pictures": false_pics, "loose_boxes": loose}


def explain(s, i):
    mt = meta[i]
    px = int(mt["a_pixels"]) + int(mt["b_pixels"])
    vis = max(float(mt["a_visible"]), float(mt["b_visible"]))
    what = (f"labelled station: {vis:.0%} of a grid visible, {px} px" if gt[(s, i)] else
            "no station pixels" if px == 0 else
            f"near miss: {vis:.0%} of a grid visible, {px} px" if vis > 0 else f"cabinet side only, {px} px")
    if s == "live":
        f = frames[i]
        return f"{what}; {f['layout']} mission {f['mission']} step {f['step']}, VLM claim {claims[i]['target_visible']}"
    return f"{what}; {mt['layout']} {mt['region']}, heading {float(mt['heading_deg']):.0f}"


summary = {"timing": timing, "compare_with_colab": {}, "sweep": {}, "false_pictures": {}, "loose_boxes": {},
           "live_false_runs": {}}
for m in MODELS:
    for s in SPLITS:
        sc = score(m, s, CONF)
        cb = colab["models"][m]["splits"][s]
        summary["compare_with_colab"][f"{m}/{s}"] = {
            "laptop": {k: sc[k] for k in ("box_precision", "box_recall", "picture_counts")},
            "colab": {k: cb[k] for k in ("box_precision", "box_recall", "picture_counts")},
            "same": all(sc[k] == cb[k] for k in ("box_precision", "box_recall", "picture_counts"))}
        summary["false_pictures"][f"{m}/{s}"] = [(i, c, explain(s, i)) for i, c in sc["false_pictures"]]
        summary["loose_boxes"][f"{m}/{s}"] = [(i, best_iou, c, explain(s, i)) for i, best_iou, c in sc["loose_boxes"]]
        summary["sweep"][f"{m}/{s}"] = {str(t): {"false": score(m, s, t)["picture_counts"]["fp"],
                                                 "missed": score(m, s, t)["picture_counts"]["fn"]} for t in SWEEP}
    # live: false pictures grouped into runs of consecutive steps within a mission
    fl = sorted((frames[i]["mission"], int(frames[i]["step"])) for i, _ in score(m, "live", CONF)["false_pictures"])
    runs = []
    for mis, st in fl:
        if runs and runs[-1][0] == mis and st == runs[-1][2] + 1:
            runs[-1][2] = st
        else:
            runs.append([mis, st, st])
    summary["live_false_runs"][m] = runs
(OUT / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- review sheets
def font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


F = font(15)
TW, TH, CAP, COLS = 400, 300, 44, 4


def sheet(tiles, path, title):
    if not tiles:
        return
    rows = (len(tiles) + COLS - 1) // COLS
    im = Image.new("RGB", (COLS * TW, 30 + rows * (TH + CAP)), "white")
    d = ImageDraw.Draw(im)
    d.text((8, 6), title, fill="black", font=font(18))
    for k, (s, i, boxes, label, cap1, cap2) in enumerate(tiles):
        x, y = (k % COLS) * TW, 30 + (k // COLS) * (TH + CAP)
        pic = Image.open(ROOT / "yolo" / "images" / s / f"{i}.jpg").convert("RGB")
        dd = ImageDraw.Draw(pic)
        for g in label:
            dd.rectangle(g, outline=(0, 200, 0), width=4)
        for b, c in boxes:
            dd.rectangle(b, outline=(255, 0, 0), width=4)
            dd.text((b[0] + 4, max(0, b[1] - 20)), f"{c:.2f}", fill=(255, 0, 0), font=font(22))
        im.paste(pic.resize((TW - 6, TH - 6)), (x + 3, y + 3))
        d.text((x + 6, y + TH), cap1, fill="black", font=F)
        d.text((x + 6, y + TH + 20), cap2[:58], fill=(60, 60, 60), font=F)
    im.save(path, quality=88)
    print("sheet", path, len(tiles), "pictures", flush=True)


for m in MODELS:
    tiles = []
    for s in SPLITS:
        for i, c, why in summary["false_pictures"][f"{m}/{s}"]:
            tiles.append((s, i, [(b, cc) for b, cc in preds[(m, s, i)] if cc >= CONF], [], f"{s} {i}  conf {c:.2f}", why))
    sheet(tiles, OUT / f"false_alarms_{m}.jpg", f"{m}: false alarms at confidence 0.5 (red: detector box)")
tiles = []
for m in MODELS:
    for s in SPLITS:
        for i, best_iou, c, why in summary["loose_boxes"][f"{m}/{s}"]:
            tiles.append((s, i, [(b, cc) for b, cc in preds[(m, s, i)] if cc >= CONF], gt[(s, i)],
                          f"{m} {s} {i}  IoU {best_iou:.2f}", why))
sheet(tiles, OUT / "loose_boxes.jpg", "Loose boxes: station found but box overlaps the label under 0.5 (green: label, red: detector)")
print("done", flush=True)
