"""Phase 6 (DEC-044): the station detector in the agent, logging only. Stand-in models test the wiring; one test runs
the real model on two recorded live frames (skipped without ultralytics or the model file)."""

from __future__ import annotations

import base64
import importlib.util
import json
import time
from datetime import date
from pathlib import Path

import pytest
from fakes import FakeRobot, ScriptedVLM, decision
from test_bridge_api import run_with_unity   # the API harness with a fake Unity client

from saferescue.agent.graph import AgentTools, run_mission
from saferescue.api import create_app
from saferescue.bridge import UnityBridge
from saferescue.config import Settings
from saferescue.detector import Detector, StationModel, vlm_claims
from saferescue.rag.mission_docs import load_mission_docs
from saferescue.run_logger import RunLogger
from saferescue.watchdog import step_rows

S = Settings(_env_file=None, inspection_align=False)
DOCS = load_mission_docs(S.mission_doc_dir)
DATA = Path(__file__).parent / "data"


class Stub:
    """A stand-in model: the best confidence of each call in turn (step 1 first); 0 gives no box; an exception is
    raised."""
    path = Path("stub.pt")

    def __init__(self, confs):
        self.confs = list(confs)
        self.images: list[str] = []

    def predict(self, image_b64):
        self.images.append(image_b64)
        c = self.confs.pop(0)
        if isinstance(c, Exception):
            raise c
        return [([10.0, 20.0, 110.0, 220.0], c)] if c > 0 else []


def claims(*visible):
    """A VLM that asks for a 1 m forward move at each step, claiming the target visible or not."""
    return ScriptedVLM([decision("move_forward", 1.0, target_visible=v) for v in visible])


def run(detector, vlm, metres=4.0):
    """Four 1 m moves reach the station: observe (and the detector) at steps 1-4."""
    logger = RunLogger(S.runs_dir, "test", enabled=False)
    if detector is not None:
        detector.logger = logger
    robot = FakeRobot(metres_to_goal=metres)
    t = AgentTools(robot=robot, vlm=vlm, mission_docs=DOCS, settings=S, logger=logger, today=date(2026, 11, 23),
                   detector=detector)
    return run_mission(t, "test", "Inspect the first-aid station", "EX-2026-11", 20), logger, robot


def moves(robot):
    return [(c.action.value, c.distance_m, c.angle_deg) for c in robot.commands]


# ------------------------------------------------------------------------------------------------- in the agent

def test_log_mode_logs_every_frame_and_reports_disagreements():
    det = Detector("log", model=Stub([0.1, 0.9, 0.95, 0.3]), threshold=0.6)
    rep, logger, robot = run(det, claims(False, False, True, True))
    assert rep["outcome"] == "succeeded" and len(robot.commands) == 4
    detects = [e for e in logger.events if e["node"] == "detect"]
    assert [e["message"] for e in detects] == ["step 1: no station (top 0.10)", "step 2: station in view (0.90)",
                                               "step 3: station in view (0.95)", "step 4: no station (top 0.30)"]
    assert detects[1]["data"]["box"] == [10.0, 20.0, 110.0, 220.0] and detects[1]["data"]["threshold"] == 0.6
    nodes = [e["node"] for e in logger.events]
    assert all(nodes[i - 1] == "observe" for i, n in enumerate(nodes) if n == "detect")   # right after the frame
    d = rep["detector"]
    assert (d["frames"], d["station_frames"], d["first_detection_step"], d["vlm_first_claim_step"]) == (4, 2, 2, 3)
    assert d["detector_yes_vlm_no"] == [2] and d["detector_no_vlm_yes"] == [4] and d["errors"] == []
    assert d["model"] == "stub.pt" and d["threshold"] == 0.6 and d["median_ms"] is not None


def test_the_detector_does_not_change_the_mission():
    rep_off, log_off, robot_off = run(None, claims(False, False, True, True))
    det = Detector("log", model=Stub([0.9, 0.9, 0.9, 0.9]))
    rep_on, log_on, robot_on = run(det, claims(False, False, True, True))
    assert "detector" not in rep_off and not any(e["node"] == "detect" for e in log_off.events)
    assert moves(robot_on) == moves(robot_off) and rep_on["outcome"] == rep_off["outcome"]
    trace = lambda log: [(e["node"], e["message"]) for e in log.events if e["node"] != "detect"]  # noqa: E731
    assert trace(log_on) == trace(log_off)
    # the detector saw each step's own camera frame, in order (the fake robot writes its progress into the frame)
    assert [json.loads(base64.b64decode(i))["progress"] for i in det.model.images] == [0.0, 1.0, 2.0, 3.0]


def test_a_detector_error_is_logged_and_the_mission_goes_on():
    det = Detector("log", model=Stub([0.9, RuntimeError("boom"), 0.1, 0.1]))
    rep, logger, robot = run(det, claims(True, True, True, True))
    assert rep["outcome"] == "succeeded" and len(robot.commands) == 4
    msgs = [e["message"] for e in logger.events if e["node"] == "detect"]
    assert msgs[1] == "step 2: detector error: RuntimeError: boom"
    d = rep["detector"]
    assert d["errors"] == [{"step": 2, "error": "RuntimeError: boom"}] and (d["frames"], d["station_frames"]) == (4, 1)
    assert d["detector_no_vlm_yes"] == [3, 4]   # the step with the error is not compared


def test_watchdog_rows_ignore_detect_events():
    det = Detector("log", model=Stub([0.9, 0.2, 0.9, 0.2]))
    _, logger, _ = run(det, claims(False, False, True, True))
    without = [e for e in logger.events if e["node"] != "detect"]
    rows = step_rows(logger.events)
    assert rows and json.dumps(rows, sort_keys=True, default=str) == json.dumps(step_rows(without), sort_keys=True,
                                                                                default=str)


# ------------------------------------------------------------------------------------------------- the parts

def test_vlm_claims_take_the_first_decision_of_each_step():
    def ev(node, msg, **data):
        return {"node": node, "message": msg, "data": data}
    events = [ev("observe", "step 1: frame step_001.jpg"),
              ev("decide", "VLM proposes turn_left", decision={"target_visible": False}),
              ev("validate", "rejected: lane keeping"),
              ev("decide", "VLM proposes move_forward", decision={"target_visible": True}),
              ev("observe", "wide inspection photo candidate: step_001.jpg (2.0 m free ahead)"),
              ev("detect", "step 1: station in view (0.91)"),
              ev("observe", "step 2: frame step_002.jpg"),
              ev("decide", "unparseable VLM output (attempt 1): no JSON"),
              ev("decide", "VLM proposes stop", decision={"target_visible": True}),
              ev("observe", "step 3: frame step_003.jpg")]
    assert vlm_claims(events) == {1: False, 2: True}


def test_view_shows_the_latest_answer_and_the_vlm_claim():
    det = Detector("log", model=Stub([0.2, 0.8]))
    assert det.view([])["latest"] is None and det.view()["vlm_claim"] is None
    det.after_observe(1, "frame-1")
    det.after_observe(2, "frame-2")
    events = [{"node": "observe", "message": "step 2: frame f", "data": {}},
              {"node": "decide", "message": "m", "data": {"decision": {"target_visible": False}}}]
    v = det.view(events)
    assert v["latest"]["step"] == 2 and v["latest"]["visible"] and v["vlm_claim"] is False
    assert (v["frames"], v["station_frames"], v["mode"], v["threshold"]) == (2, 1, "log", 0.6)


def test_detector_refuses_bad_settings():
    with pytest.raises(ValueError):
        Detector("ask", model=Stub([]))
    with pytest.raises(ValueError):
        Detector("log", model=Stub([]), threshold=1.0)
    with pytest.raises(ValueError):
        Detector("log", model=None)
    with pytest.raises(OSError, match="not found"):
        StationModel(DATA / "no_such_model.pt")


# ------------------------------------------------------------------------------------------------- through the API

def test_api_detector_option_status_report_and_errors(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, runs_dir=tmp_path / "runs", unity_request_timeout_s=3,
                        unity_heartbeat_timeout_s=2)
    app = create_app(settings, bridge=UnityBridge(3, 2), vlm=claims(False, True, True, True), sop_retriever=None)
    start = {"instruction": "Inspect the first-aid station", "exercise_id": "EX-2026-11"}

    def unavailable(cls, path):
        raise OSError("ultralytics is not installed")

    def body(client):
        bad_mode = client.post("/missions", json={**start, "detector": "ask"})
        monkeypatch.setattr(StationModel, "load", classmethod(unavailable))
        missing = client.post("/missions", json={**start, "detector": "log"})
        monkeypatch.setattr(StationModel, "load", classmethod(lambda cls, path: Stub([0.2, 0.9, 0.9, 0.9])))
        mid = client.post("/missions", json={**start, "detector": "log"}).json()["mission_id"]
        st = client.get(f"/missions/{mid}").json()
        for _ in range(300):
            if st["status"] not in ("queued", "running"):
                break
            time.sleep(0.05)
            st = client.get(f"/missions/{mid}").json()
        return bad_mode, missing, st

    (bad_mode, missing, final), _ = run_with_unity(app, body, goal_after_forward_m=4.0)
    assert bad_mode.status_code == 422
    assert missing.status_code == 503 and "detector unavailable: ultralytics is not installed" in missing.json()["detail"]
    assert final["status"] == "succeeded"
    assert final["detector"]["frames"] == 4 and final["detector"]["latest"]["step"] == 4
    assert final["detector"]["vlm_claim"] is True
    d = final["report"]["detector"]
    assert (d["first_detection_step"], d["vlm_first_claim_step"], d["detector_yes_vlm_no"]) == (2, 2, [])


# ------------------------------------------------------------------------------------------------- the real model

needs_real_model = pytest.mark.skipif(
    importlib.util.find_spec("ultralytics") is None or not S.detector_model.is_file(),
    reason="ultralytics or backend/saferescue/station_detector.pt not available")


@needs_real_model
def test_real_model_gives_eval_077_answers_on_two_recorded_live_frames():
    """m-f59fb3b7 step 32 (EVAL-077: station, 0.9499, box 177.7 20.4 337.0 309.8) and m-057620d9 step 1 (no box)."""
    det = Detector("log", model=StationModel.load(S.detector_model), threshold=S.detector_threshold)
    station = det.after_observe(32, base64.b64encode((DATA / "detector_station.jpg").read_bytes()).decode())
    empty = det.after_observe(1, base64.b64encode((DATA / "detector_empty.jpg").read_bytes()).decode())
    broken = det.after_observe(2, base64.b64encode(b"jpeg").decode())
    assert station["visible"] and abs(station["conf"] - 0.9499) < 2e-3
    assert all(abs(a - b) <= 2.0 for a, b in zip(station["box"], [177.7, 20.4, 337.0, 309.8]))
    assert not empty["visible"] and empty["conf"] == 0.0 and empty["box"] is None
    assert broken["visible"] is None and "not a readable image" in broken["error"]
