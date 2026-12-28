"""Phase 6 (DEC-038): look at station labels by eye, and count them.

  python -P -E research/perception/check_labels.py <dataset dir> [--sheets 3] [--per-sheet 20] [--seed 0] [--out <dir>]

<dataset dir> holds images/, labels/ (YOLO, one "0 cx cy w h" line per labelled station) and meta.csv, as written by the
Unity tool StationRenderer (unity/SafeRescueSim/Assets/SafeRescue/Scripts/Editor/StationRenderer.cs). Writes contact
sheets (thumbnails with the label boxes drawn in magenta, captioned with each station's visible share of the
cabinet-front grid) to <out> (default <dataset dir>/sheets), and prints per layout: pictures, pictures with a labelled
station, "near misses" (a station partly visible but under the 30% rule) and box sizes.

Each sheet mixes labelled pictures, near misses and plain negatives, so both the boxes and the 30% rule can be checked.
"""

from __future__ import annotations

import argparse
import random
from pathlib import Path

import pandas as pd
from PIL import Image, ImageDraw

PICTURE = (640, 480)   # the robot camera's capture size (RobotCamera)
THUMB = (320, 240)
COLS = 5
CAPTION = 16


def read_boxes(path: Path) -> list[tuple[float, float, float, float]]:
    """YOLO boxes (cx, cy, w, h), normalised; none for a missing or empty file."""
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        p = line.split()
        if len(p) == 5:
            out.append(tuple(float(v) for v in p[1:]))
    return out


def load(root: Path) -> pd.DataFrame:
    meta = pd.read_csv(root / "meta.csv", dtype={"id": str}).drop_duplicates("id", keep="last").set_index("id")
    vis = meta[["a_visible", "b_visible"]].where(meta[["a_present", "b_present"]].to_numpy() == 1, 0.0)
    meta["near_miss"] = ((vis > 0) & (vis < 0.30)).any(axis=1) & (meta["boxes"] == 0)
    return meta


def sheet(ids: list[str], root: Path, meta: pd.DataFrame, path: Path) -> None:
    w, h = THUMB
    rows = (len(ids) + COLS - 1) // COLS
    canvas = Image.new("RGB", (COLS * w, rows * (h + CAPTION)), "white")
    draw = ImageDraw.Draw(canvas)
    for n, i in enumerate(ids):
        im = Image.open(root / "images" / f"{i}.jpg").convert("RGB").resize(THUMB)
        d = ImageDraw.Draw(im)
        for cx, cy, bw, bh in read_boxes(root / "labels" / f"{i}.txt"):
            d.rectangle([(cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h],
                        outline=(255, 0, 255), width=2)
        x, y = (n % COLS) * w, (n // COLS) * (h + CAPTION)
        canvas.paste(im, (x, y))
        m = meta.loc[i]
        parts = [f"{s.upper()} {m[f'{s}_visible']:.2f}" for s in ("a", "b") if m[f"{s}_present"] == 1]
        draw.text((x + 3, y + h + 2), f"{i}  " + "  ".join(parts) + ("  NEAR MISS" if m["near_miss"] else ""),
                  fill=(0, 0, 0))
    canvas.save(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("root", type=Path)
    ap.add_argument("--sheets", type=int, default=3)
    ap.add_argument("--per-sheet", type=int, default=20)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    meta = load(a.root)

    for layout, g in meta.groupby("layout"):
        boxes = [b for i in g.index[g["boxes"] > 0] for b in read_boxes(a.root / "labels" / f"{i}.txt")]
        bw = pd.Series([b[2] * PICTURE[0] for b in boxes])   # in pixels of the 640 x 480 picture
        bh = pd.Series([b[3] * PICTURE[1] for b in boxes])
        print(f"{layout:7s} pictures {len(g):5d}  with a station {int((g['boxes'] > 0).sum()):5d} "
              f"({(g['boxes'] > 0).mean():.0%})  near misses {int(g['near_miss'].sum()):4d}  boxes {len(boxes):5d}"
              + (f"  box width px median {bw.median():.0f} (min {bw.min():.0f})  height median {bh.median():.0f} "
                 f"(min {bh.min():.0f})" if boxes else ""))

    rng = random.Random(a.seed)
    pos = list(meta.index[meta["boxes"] > 0])
    near = list(meta.index[meta["near_miss"]])
    neg = list(meta.index[(meta["boxes"] == 0) & ~meta["near_miss"]])
    for pool in (pos, near, neg):
        rng.shuffle(pool)
    out = a.out or a.root / "sheets"
    out.mkdir(parents=True, exist_ok=True)
    for s in range(a.sheets):
        take_pos, pos = pos[:a.per_sheet // 2], pos[a.per_sheet // 2:]
        take_near, near = near[:a.per_sheet // 4], near[a.per_sheet // 4:]
        n_neg = a.per_sheet - len(take_pos) - len(take_near)
        take_neg, neg = neg[:n_neg], neg[n_neg:]
        ids = take_pos + take_near + take_neg
        if not ids:
            break
        path = out / f"sheet_{s + 1}.png"
        sheet(ids, a.root, meta, path)
        print(f"sheet {s + 1}: {len(ids)} pictures -> {path}")


if __name__ == "__main__":
    main()
