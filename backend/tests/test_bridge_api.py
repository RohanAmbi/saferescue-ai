"""Bridge + API tests with a simulated Unity client talking HTTP to the real FastAPI app."""

import base64
import json
import threading
import time
from datetime import date

import pytest
from fastapi.testclient import TestClient
from fakes import ScriptedVLM, decision

from saferescue.api import create_app
from saferescue.bridge import BridgeError, UnityBridge
from saferescue.config import Settings
from saferescue.schemas import MoveCommand
from saferescue.watchdog import LinearModel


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


def test_missions_read_the_documents_on_the_scenario_date(settings):
    """FAIL-039: the backend reads the mission documents on settings.mission_date, not on the computer's date."""
    def resolved(day: date) -> str:
        s = settings.model_copy(update={"mission_date": day})
        app = create_app(s, bridge=UnityBridge(s.unity_request_timeout_s, s.unity_heartbeat_timeout_s),
                         vlm=ScriptedVLM([decision("move_forward", 2.0)] * 3), sop_retriever=None)

        def body(client):
            m = client.post("/missions", json={"instruction": "Inspect the first-aid station",
                                               "exercise_id": "EX-2026-11"}).json()
            for _ in range(100):
                if client.get(f"/missions/{m['mission_id']}").json()["status"] not in ("queued", "running"):
                    break
                time.sleep(0.05)
            return m["mission_id"]

        mission_id, _ = run_with_unity(app, body)
        lines = (s.runs_dir / mission_id / "steps.jsonl").read_text(encoding="utf-8").splitlines()
        return next(e["message"] for e in map(json.loads, lines) if e["node"] == "resolve")

    assert Settings(_env_file=None).mission_date == date(2026, 11, 23)
    # inside the exercise briefing's window (it ends 31-12-2026): Room B; after it: the site directory's Room A
    assert resolved(date(2026, 11, 23)) == "destination resolved: room_b"
    assert resolved(date(2027, 3, 1)) == "destination resolved: room_a"


def test_two_starts_at_once_give_one_mission(harness, monkeypatch):
    """FAIL-033: a second POST /missions that arrives while the first is still loading its models is refused (409).
    Before the fix both passed the one-mission check and two missions ran."""
    real_load = LinearModel.load

    def slow_load(cls, path=None):
        time.sleep(0.5)  # like the detector's first load, which opened the window live
        return real_load()

    monkeypatch.setattr(LinearModel, "load", classmethod(slow_load))
    gate = threading.Event()

    def held(prompt, image_b64):  # the first decision waits, so the first mission is still running when checked
        gate.wait(10)
        return decision("stop")

    app, _ = harness(vlm=ScriptedVLM([held] + [decision("stop")] * 5))
    start = {"instruction": "Inspect the first-aid station", "exercise_id": "EX-2026-11", "watchdog": "log",
             "max_steps": 3}

    def body(client):
        results = []
        posts = [threading.Thread(target=lambda: results.append(client.post("/missions", json=start)))
                 for _ in range(2)]
        for th in posts:
            th.start()
        for th in posts:
            th.join(10)
        started = [r.json()["mission_id"] for r in results if r.status_code == 200]
        gate.set()
        for mid in started:
            client.post(f"/missions/{mid}/cancel")
        for mid in started:
            for _ in range(100):
                if client.get(f"/missions/{mid}").json()["status"] not in ("queued", "running"):
                    break
                time.sleep(0.05)
        return results, started

    (results, started), _ = run_with_unity(app, body)
    assert sorted(r.status_code for r in results) == [200, 409] and len(started) == 1
    refused = next(r for r in results if r.status_code == 409)
    assert refused.json()["detail"] == f"mission {started[0]} is still running"


def _observation():
    return {"image_b64": base64.b64encode(b"jpeg").decode(), "width": 640, "height": 480,
            "pose": {"x": 0, "z": 0, "heading_deg": 0}, "zones": ["lobby"], "frame": 1}


def test_bridge_waits_for_a_silent_unity_within_the_grace_period(caplog):
    """FAIL-034: Unity silent for longer than the heartbeat, back within the grace period: the request goes through,
    and the gap is logged."""
    b = UnityBridge(request_timeout_s=2.0, heartbeat_timeout_s=0.2, reconnect_grace_s=3.0)
    b.poll(0)
    time.sleep(0.3)  # silent for longer than the heartbeat
    assert not b.is_connected()

    def unity_comes_back():
        time.sleep(0.5)
        req = b.poll(1.0)  # polls again and receives the request that waited for it
        while req["type"] == "none":
            req = b.poll(1.0)
        b.respond({"request_id": req["request_id"], "type": "capture", "error": "", "observation": _observation()})

    threading.Thread(target=unity_comes_back, daemon=True).start()
    t0 = time.monotonic()
    obs = b.capture()
    assert obs.width == 640 and time.monotonic() - t0 >= 0.4
    assert any("Unity polled again after" in r.getMessage() for r in caplog.records)


def test_bridge_fails_when_unity_stays_silent_past_the_grace_period():
    """FAIL-034: no poll within the grace period either: the request fails as before, after the wait."""
    b = UnityBridge(request_timeout_s=2.0, heartbeat_timeout_s=0.2, reconnect_grace_s=0.5)
    b.poll(0)
    time.sleep(0.3)
    t0 = time.monotonic()
    with pytest.raises(BridgeError, match=r"Unity is not connected .*0\.5 s grace period"):
        b.capture()
    assert 0.5 <= time.monotonic() - t0 < 1.5
