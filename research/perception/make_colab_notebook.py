"""Phase 6 (DEC-038): build train_yolo_colab.ipynb, the one notebook to open in Colab for training the detector.

  python -P -E research/perception/make_colab_notebook.py

The notebook carries a copy of train_yolo.py (a %%writefile cell writes it to /content), so it is the only file to
open in Colab; rebuild it whenever train_yolo.py changes. The dataset (data/perception/yolo_dataset.zip, 46 MB) is too
large to embed, so the notebook asks for it with an upload button. At the end it downloads yolo_results.zip: the
results (results.json), the two models' best weights and their training curves.
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "train_yolo.py"
OUT = HERE / "train_yolo_colab.ipynb"

INTRO = """\
# Phase 6: training the first-aid-station detector (SafeRescue, DEC-038)

Trains YOLO11n twice with the same settings, fine-tuned from its COCO weights and from scratch, on pictures from the
robot's camera in Unity, and evaluates both on held-out renders, on the debris layout (never seen in training) and on
the real robot's frames from 14 live missions, including the check against the VLM's "target visible" claims.

**How to run**
1. Runtime → Change runtime type → **T4 GPU** (or better), then Runtime → **Run all**.
2. When the upload cell asks, choose `data/perception/yolo_dataset.zip` from the project folder (46 MB).
3. Training takes about 30–45 minutes on a T4. At the end the browser downloads `yolo_results.zip` (results.json, the
   two models' best weights and their training curves): put it in the project's `data/perception/` folder.

If the session disconnects, run all again: the upload cell skips the upload when the zip is still there.

Downloads on Colab: the `ultralytics` package (PyPI) and its pretrained `yolo11n.pt` (about 5.4 MB, from Ultralytics'
GitHub releases). Built by `research/perception/make_colab_notebook.py` from `research/perception/train_yolo.py`."""

GPU = """\
import torch
assert torch.cuda.is_available(), "No GPU: Runtime > Change runtime type > T4 GPU, then Run all again"
print("GPU:", torch.cuda.get_device_name(0))"""

UPLOAD = """\
import os
from google.colab import files

ZIP = "/content/yolo_dataset.zip"
if not os.path.exists(ZIP):
    print("Choose data/perception/yolo_dataset.zip from the project folder (46 MB)")
    uploaded = files.upload()   # saved in /content
    name = next(iter(uploaded))
    if os.path.abspath(name) != ZIP:
        os.replace(name, ZIP)
print(f"{ZIP}: {os.path.getsize(ZIP) / 1e6:.0f} MB")"""

INSTALL = "!pip -q install ultralytics"

UNZIP = """\
!unzip -q -o /content/yolo_dataset.zip -d /content/yolo
import json
info = json.load(open("/content/yolo/dataset.json"))
print("split fingerprint", info["split_sha256"][:16])
for split, c in info["counts"].items():
    print(f"{split:22s} {c['pictures']:5d} pictures, {c['with_station']:4d} with a station")"""

TRAIN = "!python /content/train_yolo.py --data /content/yolo --epochs 50"

DOWNLOAD = """\
!cd /content/yolo && zip -q -r /content/yolo_results.zip results runs/fine_tuned/weights/best.pt runs/fine_tuned/results.csv runs/from_scratch/weights/best.pt runs/from_scratch/results.csv
from google.colab import files
files.download("/content/yolo_results.zip")"""


def lines(text: str) -> list[str]:
    parts = text.split("\n")
    return [p + "\n" for p in parts[:-1]] + [parts[-1]]


def cell(kind: str, text: str, n: int) -> dict:
    c = {"cell_type": kind, "id": f"cell-{n}", "metadata": {}, "source": lines(text)}
    if kind == "code":
        c.update({"execution_count": None, "outputs": []})
    return c


def main() -> None:
    script = SCRIPT.read_text(encoding="utf-8")
    parts = [("markdown", INTRO), ("code", GPU), ("code", UPLOAD), ("code", INSTALL), ("code", UNZIP),
             ("code", "%%writefile /content/train_yolo.py\n" + script.rstrip("\n")), ("code", TRAIN),
             ("code", DOWNLOAD)]
    nb = {"cells": [cell(kind, text, n) for n, (kind, text) in enumerate(parts)],
          "metadata": {"accelerator": "GPU", "colab": {"provenance": [], "gpuType": "T4"},
                       "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                       "language_info": {"name": "python"}},
          "nbformat": 4, "nbformat_minor": 5}
    OUT.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {OUT.name}: {len(nb['cells'])} cells, train_yolo.py embedded ({len(script.splitlines())} lines)")


if __name__ == "__main__":
    main()
