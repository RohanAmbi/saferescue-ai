"""Phase 6 (DEC-038): the YOLO dataset, with its splits fixed before any training.

  python -P -E research/perception/build_dataset.py [--seed 0]

Inputs (git-ignored, made by the Unity tool StationRenderer and live_poses.py):
  data/perception/renders/   random-pose renders of the easy, hard and debris layouts (images, labels, meta.csv)
  data/perception/live/      the live frames of the 14 known-layout missions, labelled from their logged poses

Splits:
  train / val / test  the easy and hard renders, shuffled with --seed and cut 80 / 10 / 10. "Near misses" (a station
                      partly visible but under the 30% rule, so unlabelled) are left out of train and val, where they
                      would teach an arbitrary boundary; test keeps every picture.
  debris              every debris-layout render: a layout never seen in training (clutter beside the station).
  live                every live frame: the real robot's camera along real VLM trajectories (test only).

Writes data/perception/yolo/: images/<split>/, labels/<split>/ (copies), splits.csv (id, split, layout, boxes, near
miss), claims.csv (the VLM's target_visible claim per live frame), dataset.json (counts and a fingerprint of the split
lists); and data/perception/yolo_dataset.zip for upload to Colab (research/perception/train_yolo.py runs there).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "data" / "perception"
OUT = DATA / "yolo"
IST = timezone(timedelta(hours=5, minutes=30))


def meta(folder: Path) -> pd.DataFrame:
    m = pd.read_csv(folder / "meta.csv", dtype={"id": str}).drop_duplicates("id", keep="last")
    vis = m[["a_visible", "b_visible"]].where(m[["a_present", "b_present"]].to_numpy() == 1, 0.0)
    m["near_miss"] = ((vis > 0) & (vis < 0.30)).any(axis=1) & (m["boxes"] == 0)
    m["folder"] = str(folder)
    return m


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()

    renders, live = meta(DATA / "renders"), meta(DATA / "live" / "rendered")
    live["folder"] = str(DATA / "live")   # the real frames and their copied labels (live_poses.py collect)
    main_set = renders[renders["layout"].isin(["easy", "hard"])].sort_values("id")
    ids = list(main_set["id"])
    random.Random(a.seed).shuffle(ids)
    n = len(ids)
    cut = {"train": ids[: int(0.8 * n)], "val": ids[int(0.8 * n): int(0.9 * n)], "test": ids[int(0.9 * n):]}
    split = {i: s for s, group in cut.items() for i in group}
    rows = []
    for m, source in ((main_set, "renders"), (renders[renders["layout"] == "debris"], "renders"), (live, "live")):
        for r in m.itertuples():
            s = "live" if source == "live" else "debris" if r.layout == "debris" else split[r.id]
            if s in ("train", "val") and r.near_miss:
                s = "excluded (near miss)"
            rows.append({"id": r.id, "split": s, "layout": r.layout, "boxes": int(r.boxes), "near_miss": bool(r.near_miss),
                         "folder": r.folder})
    df = pd.DataFrame(rows)

    if OUT.exists():
        shutil.rmtree(OUT)
    for r in df[~df["split"].str.startswith("excluded")].itertuples():
        for kind, ext in (("images", ".jpg"), ("labels", ".txt")):
            dst = OUT / kind / r.split / f"{r.id}{ext}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(Path(r.folder) / kind / f"{r.id}{ext}", dst)
    df.drop(columns="folder").to_csv(OUT / "splits.csv", index=False, lineterminator="\n")
    shutil.copyfile(DATA / "live" / "claims.csv", OUT / "claims.csv")

    lists = {s: sorted(g["id"]) for s, g in df.groupby("split")}
    counts = {s: {"pictures": len(g), "with_station": int((g["boxes"] > 0).sum()), "near_misses": int(g["near_miss"].sum())}
              for s, g in df.groupby("split")}
    info = {"created": datetime.now(IST).strftime("%d-%m-%Y %H:%M:%S IST"), "design": "DEC-038",
            "seed": a.seed, "class": "first_aid_station (cabinet and wall board, 30% rule)", "counts": counts,
            "split_sha256": hashlib.sha256(json.dumps(lists, sort_keys=True).encode()).hexdigest()}
    (OUT / "dataset.json").write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8", newline="\n")

    zip_path = DATA / "yolo_dataset.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as z:   # JPEGs do not compress further
        for f in sorted(OUT.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(OUT).as_posix())
    for s, c in counts.items():
        print(f"{s:22s} {c['pictures']:5d} pictures, {c['with_station']:5d} with a station, {c['near_misses']:3d} near misses")
    print(f"split fingerprint {info['split_sha256'][:16]}...; wrote {OUT.relative_to(ROOT)} and "
          f"{zip_path.relative_to(ROOT)} ({zip_path.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
