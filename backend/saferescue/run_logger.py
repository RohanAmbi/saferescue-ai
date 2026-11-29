"""Per-mission evidence log: every step's image, prompt, raw VLM text, command, and Unity feedback.

runs/<mission_id>/
  steps.jsonl      one JSON line per event
  step_003.jpg     camera frame the VLM saw at step 3
  report.json      final mission report
This is what proves "actual model output, not a script, controlled the robot".
"""

from __future__ import annotations

import base64
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))


def now_ist() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")


class RunLogger:
    def __init__(self, runs_dir: Path, mission_id: str, enabled: bool = True):
        self.dir = runs_dir / mission_id
        self.enabled = enabled
        self._lock = threading.Lock()
        self.events: list[dict] = []
        self.latest_frame: bytes | None = None
        if enabled:
            self.dir.mkdir(parents=True, exist_ok=True)

    def event(self, node: str, message: str, **data) -> dict:
        ev = {"t": now_ist(), "node": node, "message": message, **({"data": data} if data else {})}
        with self._lock:
            self.events.append(ev)
            if self.enabled:
                with open(self.dir / "steps.jsonl", "a", encoding="utf-8") as f:
                    f.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
        return ev

    def frame(self, step: int, image_b64: str) -> str:
        raw = base64.b64decode(image_b64)
        self.latest_frame = raw
        if not self.enabled:
            return ""
        path = self.dir / f"step_{step:03d}.jpg"
        path.write_bytes(raw)
        return path.name

    def report(self, report: dict) -> None:
        if self.enabled:
            (self.dir / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
