"""Phase 6 (DEC-044): the first-aid-station detector in the agent, logging only.

A YOLO11n detector (DEC-038; size kept in DEC-043), fine-tuned on Unity renders of the robot's camera, looks at every
camera frame the VLM sees. Its answer ("station in view" when its best box reaches the threshold, otherwise "no
station") is logged as a `detect` event at each step, summarised in the report beside the VLM's "target visible"
claims, and shown on the console. It never changes what the robot does: it cannot stop, hold or steer it, and an error
only costs its log line. The watchdog's step parser (research/watchdog/build_table.py, `read_steps`) reads observe,
decide, validate, guardrail and act events only, so `detect` events leave its scores unchanged.

`station_detector.pt` is a copy of the Colab run's fine-tuned `best.pt` (EVAL-076; sha256 bd1bc536...8273c04). It is a
pickle, so loading it runs code: load only files from a trusted training run. ultralytics is imported only when a
mission turns the detector on, and runs with YOLO_OFFLINE=1 (no online checks, no usage reports).
"""

from __future__ import annotations

import base64
import os
import re
import statistics
import threading
import time
from pathlib import Path
from typing import Any

MODES = ("log",)
LOW_CONF = 0.05          # boxes kept down to this confidence, so "no station" still reports the best score (EVAL-077)
_STEP = re.compile(r"step (\d+):")


class StationModel:
    """The trained detector, loaded once per file. `predict(image_b64)` returns [(box xyxy in pixels, confidence)],
    best first. Frames are decoded with OpenCV, as ultralytics read the saved frames in the evaluation (EVAL-077)."""

    _cache: dict[str, StationModel] = {}
    _cache_lock = threading.Lock()

    def __init__(self, path: Path):
        path = Path(path)
        if not path.is_file():
            raise OSError(f"detector model not found: {path}")
        os.environ.setdefault("YOLO_OFFLINE", "1")
        try:
            import cv2
            import numpy as np
            import torch
            # ultralytics sets OMP_NUM_THREADS=1 when it is unset; keep the process's own thread count instead
            os.environ.setdefault("OMP_NUM_THREADS", str(torch.get_num_threads()))
            from ultralytics import YOLO
        except ImportError as e:
            raise OSError(f"ultralytics is not installed ({e}); see backend/requirements.txt") from e
        self.path = path
        self._cv2, self._np = cv2, np
        self._yolo = YOLO(str(path))
        self._lock = threading.Lock()     # one prediction at a time

    @classmethod
    def load(cls, path: Path) -> StationModel:
        key = str(Path(path).resolve())
        with cls._cache_lock:
            if key not in cls._cache:
                cls._cache[key] = cls(Path(path))
            return cls._cache[key]

    def predict(self, image_b64: str) -> list[tuple[list[float], float]]:
        raw = base64.b64decode(image_b64)
        img = self._cv2.imdecode(self._np.frombuffer(raw, self._np.uint8), self._cv2.IMREAD_COLOR)   # BGR
        if img is None:
            raise ValueError("the camera frame is not a readable image")
        with self._lock:
            res = self._yolo.predict(img, imgsz=640, conf=LOW_CONF, device="cpu", verbose=False)[0]
        boxes = res.boxes
        out = [([round(float(v), 1) for v in boxes.xyxy[i].tolist()], float(boxes.conf[i])) for i in range(len(boxes))]
        return sorted(out, key=lambda b: -b[1])


def vlm_claims(events: list[dict]) -> dict[int, bool]:
    """The VLM's "target visible" claim at each step: its first parsed decision after the step's observe event."""
    claims: dict[int, bool] = {}
    step = None
    for ev in events:
        node = ev.get("node")
        if node == "observe" and (m := _STEP.match(ev.get("message", ""))):
            step = int(m.group(1))
        elif node == "decide" and step is not None and step not in claims:
            d = (ev.get("data") or {}).get("decision")
            if isinstance(d, dict) and "target_visible" in d:
                claims[step] = bool(d["target_visible"])
    return claims


class Detector:
    """One mission's station detector. The mission thread calls `after_observe` on every camera frame; the API calls
    `view`; the report calls `summary`."""

    def __init__(self, mode: str = "log", model: Any = None, threshold: float = 0.6, logger=None):
        if mode not in MODES:
            raise ValueError(f"detector mode must be one of {MODES}, not {mode!r}")
        if not 0.0 < threshold < 1.0:
            raise ValueError(f"detector threshold must be between 0 and 1, not {threshold!r}")
        if model is None:
            raise ValueError("the detector needs a model (StationModel.load)")
        self.mode, self.model, self.threshold, self.logger = mode, model, threshold, logger
        self._lock = threading.Lock()
        self.results: list[dict] = []     # one per camera frame, in step order

    def after_observe(self, step: int, image_b64: str) -> dict:
        """Look at one camera frame; log and keep the answer. Never raises: an error is logged and returned."""
        t0 = time.perf_counter()
        try:
            boxes = self.model.predict(image_b64)
            box, conf = boxes[0] if boxes else (None, 0.0)
            r = {"step": step, "visible": conf >= self.threshold, "conf": round(conf, 4), "box": box}
            msg = (f"step {step}: station in view ({conf:.2f})" if r["visible"]
                   else f"step {step}: no station (top {conf:.2f})")
        except Exception as e:  # noqa: BLE001  (logging only: a detector failure must never stop the mission)
            r = {"step": step, "visible": None, "conf": None, "box": None, "error": f"{type(e).__name__}: {e}"}
            msg = f"step {step}: detector error: {r['error']}"
        r["ms"] = round((time.perf_counter() - t0) * 1000, 1)
        with self._lock:
            self.results.append(r)
        if self.logger is not None:
            self.logger.event("detect", msg, threshold=self.threshold, **r)
        return r

    def view(self, events: list[dict] | None = None) -> dict:
        """For the mission status and the console: the latest answer and the VLM's claim at that step."""
        with self._lock:
            latest = dict(self.results[-1]) if self.results else None
            frames, seen = len(self.results), sum(bool(r["visible"]) for r in self.results)
        claim = vlm_claims(events).get(latest["step"]) if latest and events is not None else None
        return {"mode": self.mode, "threshold": self.threshold, "latest": latest, "vlm_claim": claim,
                "frames": frames, "station_frames": seen}

    def summary(self, events: list[dict]) -> dict:
        """For the mission report: counts, the first sightings, and the steps where the detector and the VLM
        disagree (a step with no parsed VLM decision is not compared)."""
        with self._lock:
            res = [dict(r) for r in self.results]
        claims = vlm_claims(events)
        ok = [r for r in res if r["visible"] is not None]
        seen = [r["step"] for r in ok if r["visible"]]
        claimed = sorted(s for s, c in claims.items() if c)
        return {
            "mode": self.mode, "model": Path(str(getattr(self.model, "path", ""))).name, "threshold": self.threshold,
            "frames": len(res), "station_frames": len(seen),
            "first_detection_step": seen[0] if seen else None,
            "vlm_first_claim_step": claimed[0] if claimed else None,
            "detector_yes_vlm_no": [r["step"] for r in ok if r["visible"] and claims.get(r["step"]) is False],
            "detector_no_vlm_yes": [r["step"] for r in ok if not r["visible"] and claims.get(r["step"]) is True],
            "median_ms": round(statistics.median(r["ms"] for r in ok), 1) if ok else None,
            "errors": [{"step": r["step"], "error": r["error"]} for r in res if r.get("error")],
        }
