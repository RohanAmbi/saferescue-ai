"""Phase 6 (DEC-038): the live test frames, labelled from the robot's logged poses.

  python -P -E research/perception/live_poses.py poses     # -> data/perception/live/poses.csv, claims.csv
  (Unity: StationRenderer -renderPoses data/perception/live/poses.csv -renderOut data/perception/live/rendered -renderImages)
  python -P -E research/perception/live_poses.py collect   # -> data/perception/live/images, labels, meta.csv
  python -P -E research/perception/live_poses.py compare [--n 40] [--seed 0]   # -> data/perception/live/compare_*.png

Missions: the live missions whose layout is recorded: the 12 round-2 live test missions (layout in
research/watchdog/data/live2_manifest.jsonl; logs in runs/live2/) and the 2 live demonstration missions (hard layout,
EVAL-072; runs/m-98872593, runs/m-6d9ad92f). The frame of step N (step_NNN.jpg) is captured at that step's observe,
whose event logs the robot's pose (x, z, heading_deg); the Unity tool places the robot there, so the camera sits on its
mount as live, and labels the view with the same rule as the training renders.

claims.csv: per frame, the VLM's first "target_visible" claim at that step (the first decide event after the observe).
compare: sheets of the real frame beside the tool's render from the logged pose, both with the label box, to check by
eye that the poses are reproduced (DEC-038, validation).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import shutil
from pathlib import Path

import pandas as pd
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "data" / "perception" / "live"
MANIFEST = ROOT / "research" / "watchdog" / "data" / "live2_manifest.jsonl"
DEMO = {"m-98872593": "hard", "m-6d9ad92f": "hard"}   # EVAL-072
STEP = re.compile(r"^step (\d+): frame (step_\d+\.jpg)")


def missions() -> dict[str, tuple[Path, str]]:
    """Mission id -> (log folder, layout)."""
    out = {}
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        if line.strip():
            m = json.loads(line)
            out[m["mission_id"]] = (ROOT / "runs" / "live2" / m["mission_id"], m["layout"])
    for mid, layout in DEMO.items():
        out[mid] = (ROOT / "runs" / mid, layout)
    return out


def poses() -> None:
    rows, claims = [], []
    for mid, (folder, layout) in sorted(missions().items()):
        events = [json.loads(line) for line in (folder / "steps.jsonl").read_text(encoding="utf-8").splitlines()
                  if line.strip()]
        current = None
        for ev in events:
            node, data = ev.get("node"), ev.get("data") or {}
            m = STEP.match(ev.get("message", "")) if node == "observe" else None
            if m and "pose" in data:
                step, frame = int(m.group(1)), m.group(2)
                if not (folder / frame).exists():
                    current = None
                    continue
                current = f"{mid}_{step:03d}"
                p = data["pose"]
                rows.append({"id": current, "layout": layout, "x": p["x"], "z": p["z"], "heading_deg": p["heading_deg"],
                             "mission": mid, "step": step, "frame": str((folder / frame).relative_to(ROOT))})
                claims.append({"id": current, "target_visible": None})
            elif node == "decide" and current is not None and claims and claims[-1]["id"] == current \
                    and claims[-1]["target_visible"] is None:
                claims[-1]["target_visible"] = (data.get("decision") or {}).get("target_visible")
    OUT.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    df[["id", "layout", "x", "z", "heading_deg"]].to_csv(OUT / "poses.csv", index=False, lineterminator="\n")
    df.to_csv(OUT / "frames.csv", index=False, lineterminator="\n")
    pd.DataFrame(claims).to_csv(OUT / "claims.csv", index=False, lineterminator="\n")
    c = pd.DataFrame(claims)["target_visible"]
    print(f"{len(df)} frames of {df['mission'].nunique()} missions "
          f"({', '.join(f'{k} {v}' for k, v in df.groupby('layout')['mission'].nunique().items())} missions); "
          f"VLM claimed the target visible on {int((c == True).sum())} frames")   # noqa: E712
    print(f"wrote {OUT.relative_to(ROOT)}/poses.csv, frames.csv, claims.csv")


def collect() -> None:
    frames = pd.read_csv(OUT / "frames.csv")
    rendered = OUT / "rendered"
    (OUT / "images").mkdir(exist_ok=True)
    (OUT / "labels").mkdir(exist_ok=True)
    for r in frames.itertuples():
        shutil.copyfile(ROOT / r.frame, OUT / "images" / f"{r.id}.jpg")
        shutil.copyfile(rendered / "labels" / f"{r.id}.txt", OUT / "labels" / f"{r.id}.txt")
    shutil.copyfile(rendered / "meta.csv", OUT / "meta.csv")
    meta = pd.read_csv(OUT / "meta.csv")
    print(f"{len(frames)} live frames with labels in {OUT.relative_to(ROOT)}: {int((meta['boxes'] > 0).sum())} with a station")


def boxes(path: Path) -> list[tuple[float, float, float, float]]:
    if not path.exists():
        return []
    return [tuple(float(v) for v in line.split()[1:]) for line in path.read_text(encoding="utf-8").splitlines()
            if len(line.split()) == 5]


def drawn(path: Path, label: Path, size=(320, 240)) -> Image.Image:
    im = Image.open(path).convert("RGB").resize(size)
    d = ImageDraw.Draw(im)
    w, h = size
    for cx, cy, bw, bh in boxes(label):
        d.rectangle([(cx - bw / 2) * w, (cy - bh / 2) * h, (cx + bw / 2) * w, (cy + bh / 2) * h], outline=(255, 0, 255), width=2)
    return im


def compare(n: int, seed: int) -> None:
    meta = pd.read_csv(OUT / "rendered" / "meta.csv").set_index("id")
    frames = pd.read_csv(OUT / "frames.csv").set_index("id")
    pos = [i for i in frames.index if meta.loc[i, "boxes"] > 0]
    neg = [i for i in frames.index if meta.loc[i, "boxes"] == 0]
    rng = random.Random(seed)
    rng.shuffle(pos)
    rng.shuffle(neg)
    picked = pos[: n // 2] + neg[: n - min(n // 2, len(pos))]
    per = 10
    for s in range(0, len(picked), per):
        ids = picked[s:s + per]
        sheet = Image.new("RGB", (2 * 320 * 2, ((len(ids) + 1) // 2) * (240 + 16)), "white")
        d = ImageDraw.Draw(sheet)
        for k, i in enumerate(ids):
            x, y = (k % 2) * 640, (k // 2) * 256
            sheet.paste(drawn(ROOT / frames.loc[i, "frame"], OUT / "rendered" / "labels" / f"{i}.txt"), (x, y))
            sheet.paste(drawn(OUT / "rendered" / "images" / f"{i}.jpg", OUT / "rendered" / "labels" / f"{i}.txt"), (x + 320, y))
            m = meta.loc[i]
            d.text((x + 3, y + 242), f"{i} ({frames.loc[i, 'layout']})  live | render   B {m['b_visible']:.2f}"
                   + (f"  A {m['a_visible']:.2f}" if m["a_present"] == 1 else ""), fill=(0, 0, 0))
        path = OUT / f"compare_{s // per + 1}.png"
        sheet.save(path)
        print(f"{path.relative_to(ROOT)}: {len(ids)} pairs")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["poses", "collect", "compare"])
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    {"poses": poses, "collect": collect, "compare": lambda: compare(a.n, a.seed)}[a.command]()


if __name__ == "__main__":
    main()
