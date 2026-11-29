"""Bridge + API tests with a simulated Unity client talking HTTP to the real FastAPI app."""

import base64
import threading
import time

import pytest
from fastapi.testclient import TestClient
from fakes import ScriptedVLM, decision

from saferescue.api import create_app
from saferescue.bridge import BridgeError, UnityBridge
from saferescue.config import Settings
from saferescue.schemas import MoveCommand


class FakeUnityClient(threading.Thread):
    """Mimics BridgeClient.cs: long-poll, execute, post the response, cache results by command_id."""

    def __init__(self, client: TestClient, goal_after_forward_m=2.0):
        super().__init__(daemon=True)
        self.client = client
        self.stop_flag = threading.Event()
        self.z = 0.0
        self.goal = goal_after_forward_m
        self.cache: dict[str, dict] = {}
        self.executions = 0

    def zones(self):
        return ["ip_first_aid_b", "room_b"] if self.z >= self.goal else ["lobby"]

    def run(self):
        while not self.stop_flag.is_set():
            req = self.client.get("/unity/poll", params={"timeout": 0.2}).json()
            if req["type"] == "none":
                continue
            resp = {"request_id": req["request_id"], "type": req["type"], "error": ""}
            if req["type"] == "capture":
                resp["observation"] = {"image_b64": base64.b64encode(b"jpeg").decode(), "width": 640, "height": 480,
                                       "pose": {"x": 0, "z": self.z, "heading_deg": 0}, "zones": self.zones(), "frame": 1}
            else:
                cmd = req["command"]
                if cmd["command_id"] in self.cache:
                    resp["result"] = {**self.cache[cmd["command_id"]], "duplicate": True}
                else:
                    self.executions += 1
                    if cmd["action"] == "move_forward":
                        self.z += cmd["distance_m"]
                    resp["result"] = {"command_id": cmd["command_id"], "status": "completed",
                                      "requested": cmd["distance_m"], "executed": cmd["distance_m"], "message": "",
                                      "duplicate": False, "pose": {"x": 0, "z": self.z, "heading_deg": 0},
                                      "zones": self.zones(), "obstacle": ""}
                    self.cache[cmd["command_id"]] = resp["result"]
            self.client.post("/unity/response", json=resp)


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, runs_dir=tmp_path / "runs", unity_request_timeout_s=3, unity_heartbeat_timeout_s=2)


@pytest.fixture
def harness(settings):
    """Yields (client, bridge, fake_unity, vlm_setter)."""
    def make(vlm=None):
        bridge = UnityBridge(settings.unity_request_timeout_s, settings.unity_heartbeat_timeout_s)
        app = create_app(settings, bridge=bridge, vlm=vlm, sop_retriever=None)
        return app, bridge
    return make


def run_with_unity(app, fn, **unity_kw):
    with TestClient(app) as client:
        unity = FakeUnityClient(client, **unity_kw)
        unity.start()
        time.sleep(0.3)
        try:
            return fn(client), unity
        finally:
            unity.stop_flag.set()
            unity.join(2)


def test_bridge_requires_heartbeat_and_times_out():
    b = UnityBridge(request_timeout_s=0.3)
    with pytest.raises(BridgeError, match="not connected"):
        b.capture()
    b.poll(0)  # heartbeat only, nobody answers
    with pytest.raises(BridgeError, match="did not answer"):
        b.capture()


def test_health_capture_and_validated_move(harness, settings):
    app, _ = harness()

    def body(client):
        h = client.get("/health").json()
        cap = client.post("/debug/capture").json()
        mv = client.post("/debug/move", json={"action": "move_forward", "distance_m": 9}).json()
        bad = client.post("/debug/move", json={"action": "jump"})
        return h, cap, mv, bad

    (h, cap, mv, bad), _ = run_with_unity(app, body)
    assert h["unity_connected"] and "EX-2026-11" in h["exercises"]
    assert cap["width"] == 640 and cap["zones"] == ["lobby"]
    assert mv["validation"]["command"]["distance_m"] == settings.max_distance_m
    assert mv["result"]["status"] == "completed"
    assert bad.status_code == 422


def test_duplicate_command_id_executes_once(harness):
    app, bridge = harness()
    cmd = MoveCommand(action="move_forward", distance_m=1.0, command_id="cmd-dup")
    (first, second), unity = run_with_unity(app, lambda c: (bridge.move(cmd), bridge.move(cmd)))
    assert unity.executions == 1
    assert not first.duplicate and second.duplicate


def test_full_mission_through_api(harness, settings):
    app, _ = harness(vlm=ScriptedVLM([decision("move_forward", 2.0)] * 3))

    def body(client):
        m = client.post("/missions", json={"instruction": "Inspect the first-aid station", "exercise_id": "EX-2026-11"}).json()
        for _ in range(100):
            st = client.get(f"/missions/{m['mission_id']}").json()
            if st["status"] not in ("queued", "running"):
                return m, st
            time.sleep(0.05)
        return m, st

    (m, st), _ = run_with_unity(app, body)
    assert st["status"] == "succeeded", st
    assert st["report"]["destination"]["location"] == "room_b"
    assert (settings.runs_dir / m["mission_id"] / "report.json").exists()
    assert (settings.runs_dir / m["mission_id"] / "step_001.jpg").exists()
