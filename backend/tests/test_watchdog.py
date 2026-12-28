"""DEC-041 and DEC-042: the advisory watchdog and its reminder (saferescue/watchdog.py) on its own, in the agent, and
through the API."""

from __future__ import annotations

import gzip
import json
import threading
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fakes import FakeRobot, ScriptedVLM, decision
from test_bridge_api import run_with_unity   # the API harness with a fake Unity client

from saferescue.agent.graph import AgentTools, run_mission
from saferescue.api import create_app
from saferescue.bridge import UnityBridge
from saferescue.config import Settings
from saferescue.rag.mission_docs import load_mission_docs
from saferescue.run_logger import RunLogger
from saferescue.watchdog import DECIMALS, LinearModel, Watchdog, describe, step_rows

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "research" / "watchdog" / "data" / "steps_live2.csv.gz"
FIXTURE = Path(__file__).parent / "data" / "watchdog_replay_m-d77df155.jsonl.gz"   # written by export_monitor.py
S = Settings(_env_file=None, inspection_align=False)
DOCS = load_mission_docs(S.mission_doc_dir)

# EVAL-070: round 2's logistic regression on the 12 round-2 live missions, first alarm step (None: no alarm)
EVAL_070 = {"m-057620d9": 39, "m-29179104": 53, "m-2c76df6b": 10, "m-3b4f668b": 39, "m-4a36d5f6": 8,
            "m-4c549f1d": None, "m-88b9d696": None, "m-c569334b": None, "m-cd5295fb": 38, "m-d77df155": 21,
            "m-f194a814": 8, "m-f59fb3b7": None}


class Fixed:
    """A stand-in model: every step gets the same score (0.9 against a threshold of 0.5: an alarm at step 2)."""
    features = ["since_best"]
    threshold = 0.5

    def __init__(self, score: float = 0.9):
        self.score = score

    def scores(self, X):
        return np.full(len(np.atleast_2d(X)), self.score)

    def reasons(self, x):
        return [{"feature": "since_best", "value": float(np.ravel(x)[0]), "contribution": 1.0, "text": "test reason"}]


class Scripted(Fixed):
    """A stand-in model scoring each step from a list (step 1 first)."""
    features = ["step"]

    def __init__(self, scores):
        self.listed = list(scores)

    def scores(self, X):
        return np.array([self.listed[int(np.atleast_2d(X)[0][0]) - 1]])


def two_step_first_alarms(model, df: pd.DataFrame) -> dict:
    out = {}
    for mission, g in df.sort_values(["mission", "step"]).groupby("mission"):
        over = model.scores(g[model.features].to_numpy(float)) > model.threshold
        hits = np.flatnonzero(over[1:] & over[:-1])
        out[mission] = int(g["step"].iloc[hits[0] + 1]) if len(hits) else None
    return out


# ------------------------------------------------------------------------------------- the model and its features

def test_model_file_reproduces_eval_070_on_the_live_table():
    assert two_step_first_alarms(LinearModel.load(), pd.read_csv(TABLE)) == EVAL_070


def test_live_features_and_first_alarm_replay_a_real_mission():
    with gzip.open(FIXTURE, "rt", encoding="utf-8") as f:
        events = [json.loads(line) for line in f if line.strip()]
    model = LinearModel.load()
    table = pd.read_csv(TABLE)
    want = table[table["mission"] == "m-d77df155"].sort_values("step")[model.features].to_numpy(float)
    live = np.round(np.array([[r[f] for f in model.features] for r in step_rows(events)], float), DECIMALS)
    assert live.shape == want.shape == (40, len(model.features))
    assert np.allclose(live, want, rtol=0, atol=1e-9, equal_nan=True)
    wd = Watchdog("log", model=model)
    alarms = [a["step"] for i, ev in enumerate(events) if ev["node"] == "act" and (a := wd.after_step(events[:i + 1]))]
    assert alarms[0] == 21 and not wd.waiting
    reasons = wd.alarms[0]["reasons"]
    assert 1 <= len(reasons) <= 3 and all(r["text"] and r["contribution"] > 0 for r in reasons)
    assert [r["contribution"] for r in reasons] == sorted((r["contribution"] for r in reasons), reverse=True)


def numbered(events: list[dict]) -> list[dict]:
    """Stand-in step table: one row per call, so the n-th call scores step n."""
    return [{"step": i + 1} for i in range(len(events))]


def fire_all(wd: Watchdog, n_steps: int) -> list[tuple[int, str]]:
    return [(a["step"], a["kind"]) for n in range(1, n_steps + 1) if (a := wd.after_step([{}] * n))]


@pytest.mark.parametrize("scores, alarms", [
    ([0.9] * 12, [2]),                                             # over from the start, never back below: one alarm
    ([0.9, 0.9, 0.9, 0.9, 0.2, 0.9, 0.9, 0.9, 0.9, 0.9], [2, 7]),  # below at 5; re-armed at 7 (alarm 2 + 5 steps)
    ([0.2, 0.9, 0.9, 0.2, 0.2, 0.2, 0.2, 0.2, 0.9, 0.9], [3, 10]),
    ([0.9, 0.2, 0.9, 0.2, 0.9, 0.5], []),                          # never over on two steps in a row (0.5 is not over)
])
def test_two_step_alarm_and_rearm_rule(scores, alarms):
    """DEC-041's rule alone (reminders off)."""
    wd = Watchdog("log", model=Scripted(scores), rows=numbered, remind_steps=None)
    assert fire_all(wd, len(scores)) == [(s, "alarm") for s in alarms]
    assert not wd.waiting and wd.view()["alarms"] == len(alarms) and wd.view()["reminders"] == 0


@pytest.mark.parametrize("scores, events", [
    ([0.9] * 11, [(2, "alarm")]),                                       # 9 steps over since the alarm: no reminder yet
    ([0.9] * 12, [(2, "alarm"), (12, "reminder")]),                     # 10 steps over since the alarm (3-12)
    ([0.9] * 22, [(2, "alarm"), (12, "reminder"), (22, "reminder")]),   # and again every 10 steps while over
    # a step below ends the count and DEC-041's re-arm applies (alarm at 11); the next reminder counts from that alarm
    ([0.9] * 8 + [0.2] + [0.9] * 13, [(2, "alarm"), (11, "alarm"), (21, "reminder")]),
    # the re-arm gap counts from the reminder (12 + 5 = 17), not from the alarm (2 + 5: an alarm at 15)
    ([0.9] * 12 + [0.2] + [0.9] * 6, [(2, "alarm"), (12, "reminder"), (17, "alarm")]),
])
def test_reminder_after_ten_steps_over_the_threshold(scores, events):
    """DEC-042: after an alarm, a reminder when the score stays over the threshold on each of the next 10 steps."""
    wd = Watchdog("log", model=Scripted(scores), rows=numbered)
    assert fire_all(wd, len(scores)) == events
    kinds = [k for _, k in events]
    assert wd.view()["alarms"] == kinds.count("alarm") and wd.view()["reminders"] == kinds.count("reminder")
    assert wd.alarms[0]["since_step"] is None
    for before, entry in zip(wd.alarms, wd.alarms[1:]):
        assert entry["since_step"] == (before["step"] if entry["kind"] == "reminder" else None)


def test_reasons_in_plain_words():
    assert describe("since_best", 8) == "8 steps without getting closer to the goal"
    assert describe("since_best", 1) == "1 step without getting closer to the goal"
    assert describe("net_disp_5", 0.2) == "moved 0.20 m in the last 5 steps"
    assert describe("rej_lane_5", 3) == "3 lane-keeping rejections in the last 5 steps"
    assert describe("rej_turn_first", 1) == "1 turn-first rejection this step"
    assert describe("clr_ahead", float("nan")) == "no range-sensor reading"
    assert describe("off_route", 1) == "off the route"


def test_watchdog_refuses_unknown_modes_and_decisions():
    with pytest.raises(ValueError):
        Watchdog("off", model=Fixed())
    with pytest.raises(ValueError):
        Watchdog("log", model=Fixed(), remind_steps=0)
    wd = Watchdog("ask", model=Fixed())
    with pytest.raises(ValueError):
        wd.decide("maybe")
    assert wd.decide("continue") is False      # nothing is waiting


# ------------------------------------------------------------------------------------------------- in the agent

def forward_mission():
    """Four 1 m moves reach the station at step 4; the watchdog scores steps 1-3 (step 4 ends the mission)."""
    return FakeRobot(metres_to_goal=4.0), ScriptedVLM([decision("move_forward", 1.0)] * 4)


def run_with_watchdog(wd, robot, vlm, cancel=None):
    logger = RunLogger(S.runs_dir, "test", enabled=False)
    wd.logger = logger
    t = AgentTools(robot=robot, vlm=vlm, mission_docs=DOCS, settings=S, logger=logger, today=date(2026, 11, 23),
                   watchdog=wd, cancel=cancel or threading.Event())
    return run_mission(t, "test", "Inspect the first-aid station", "EX-2026-11", 20), logger


def when_waiting(wd, act):
    def run():
        for _ in range(1000):
            if wd.view()["waiting"]:
                act()
                return
            time.sleep(0.01)
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th


def test_ask_mode_holds_the_robot_until_the_operator_continues():
    wd = Watchdog("ask", model=Fixed())
    robot, vlm = forward_mission()
    when_waiting(wd, lambda: wd.decide("continue"))
    rep, logger = run_with_watchdog(wd, robot, vlm)
    assert rep["outcome"] == "succeeded" and len(robot.commands) == 4
    assert [(a["step"], a["decision"]) for a in rep["watchdog"]["alarms"]] == [(2, "continue")]
    msgs = [e["message"] for e in logger.events if e["node"] == "watchdog"]
    assert any(m.startswith("ALARM at step 2") for m in msgs)
    assert any(m.startswith("robot holding after step 2") for m in msgs)
    assert any(m.startswith("operator decision: continue") for m in msgs)


def test_stop_ends_the_mission_after_the_alarm():
    wd = Watchdog("ask", model=Fixed())
    robot, vlm = forward_mission()
    when_waiting(wd, lambda: wd.decide("stop"))
    rep, _ = run_with_watchdog(wd, robot, vlm)
    assert rep["outcome"] == "stopped" and rep["reason"] == "stopped by the operator after a watchdog alarm"
    assert [c.action.value for c in robot.commands] == ["move_forward", "move_forward", "stop"]   # then a safe stop


def test_cancel_while_waiting_ends_the_mission_as_a_cancel():
    cancel = threading.Event()
    wd = Watchdog("ask", model=Fixed())
    robot, vlm = forward_mission()
    when_waiting(wd, cancel.set)
    rep, _ = run_with_watchdog(wd, robot, vlm, cancel=cancel)
    assert rep["outcome"] == "stopped" and rep["reason"] == "cancelled by operator"
    assert rep["watchdog"]["alarms"][0]["decision"] == "cancelled"


def test_log_mode_records_the_alarm_without_holding():
    wd = Watchdog("log", model=Fixed())
    robot, vlm = forward_mission()
    rep, _ = run_with_watchdog(wd, robot, vlm)
    assert rep["outcome"] == "succeeded" and len(robot.commands) == 4
    assert [(a["step"], a["decision"]) for a in rep["watchdog"]["alarms"]] == [(2, None)]


def long_mission():
    """Fourteen 1 m moves reach the station at step 14. With a stand-in model over the threshold on every step, the
    watchdog alarms at step 2 and reminds at step 12 (steps 3-12 over); step 13 is scored, step 14 ends the mission."""
    return FakeRobot(metres_to_goal=14.0), ScriptedVLM([decision("move_forward", 1.0)] * 14)


def run_answering(wd, robot, vlm, decisions):
    """Run a mission, answering each hold with the next decision in turn (the last one repeats)."""
    done = threading.Event()

    def answer():
        i = 0
        while not done.is_set():
            if wd.view()["waiting"] and wd.decide(decisions[min(i, len(decisions) - 1)]):
                i += 1
            time.sleep(0.01)

    threading.Thread(target=answer, daemon=True).start()
    try:
        return run_with_watchdog(wd, robot, vlm)
    finally:
        done.set()


def test_reminder_holds_the_robot_again_after_continue():
    wd = Watchdog("ask", model=Fixed())
    robot, vlm = long_mission()
    rep, logger = run_answering(wd, robot, vlm, ["continue"])
    assert rep["outcome"] == "succeeded" and len(robot.commands) == 14
    assert [(a["step"], a["kind"], a["since_step"], a["decision"]) for a in rep["watchdog"]["alarms"]] == [
        (2, "alarm", None, "continue"), (12, "reminder", 2, "continue")]
    msgs = [e["message"] for e in logger.events if e["node"] == "watchdog"]
    assert any(m.startswith("REMINDER at step 12, over the threshold on every step since step 2") for m in msgs)
    assert any(m.startswith("robot holding after step 12") for m in msgs)


def test_stop_after_a_reminder_ends_the_mission():
    wd = Watchdog("ask", model=Fixed())
    robot, vlm = long_mission()
    rep, _ = run_answering(wd, robot, vlm, ["continue", "stop"])
    assert rep["outcome"] == "stopped" and rep["reason"] == "stopped by the operator after a watchdog reminder"
    assert [c.action.value for c in robot.commands] == ["move_forward"] * 12 + ["stop"]
    assert [(a["kind"], a["decision"]) for a in rep["watchdog"]["alarms"]] == [
        ("alarm", "continue"), ("reminder", "stop")]


def test_log_mode_records_reminders_without_holding():
    wd = Watchdog("log", model=Fixed())
    robot, vlm = long_mission()
    rep, _ = run_with_watchdog(wd, robot, vlm)
    assert rep["outcome"] == "succeeded" and len(robot.commands) == 14
    assert [(a["step"], a["kind"], a["decision"]) for a in rep["watchdog"]["alarms"]] == [
        (2, "alarm", None), (12, "reminder", None)]
    assert rep["watchdog"]["remind_steps"] == 10 and (wd.view()["alarms"], wd.view()["reminders"]) == (1, 1)


def test_real_model_scores_every_continuing_step():
    wd = Watchdog("log")
    robot, vlm = forward_mission()
    rep, logger = run_with_watchdog(wd, robot, vlm)
    scored = [e["data"] for e in logger.events if e["node"] == "watchdog" and e["message"].startswith("step ")]
    assert rep["outcome"] == "succeeded" and [d["step"] for d in scored] == [1, 2, 3]
    assert all(0.0 <= d["score"] <= 1.0 for d in scored)


# ------------------------------------------------------------------------------------------------- through the API

def test_api_alarm_continue_and_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(LinearModel, "load", classmethod(lambda cls, path=None: Fixed()))
    settings = Settings(_env_file=None, runs_dir=tmp_path / "runs", unity_request_timeout_s=3,
                        unity_heartbeat_timeout_s=2)
    app = create_app(settings, bridge=UnityBridge(3, 2), vlm=ScriptedVLM([decision("move_forward", 1.0)] * 4),
                     sop_retriever=None)
    start = {"instruction": "Inspect the first-aid station", "exercise_id": "EX-2026-11"}

    def wait_for(client, mid, done):
        st = client.get(f"/missions/{mid}").json()
        for _ in range(300):
            if done(st):
                break
            time.sleep(0.05)
            st = client.get(f"/missions/{mid}").json()
        return st

    def body(client):
        bad_mode = client.post("/missions", json={**start, "watchdog": "maybe"})
        mid = client.post("/missions", json={**start, "watchdog": "ask"}).json()["mission_id"]
        waiting = wait_for(client, mid, lambda st: st["watchdog"]["waiting"])
        bad_decision = client.post(f"/missions/{mid}/watchdog", json={"decision": "maybe"})
        ok = client.post(f"/missions/{mid}/watchdog", json={"decision": "continue"})
        final = wait_for(client, mid, lambda st: st["status"] not in ("queued", "running"))
        late = client.post(f"/missions/{mid}/watchdog", json={"decision": "stop"})
        unknown = client.post("/missions/m-none/watchdog", json={"decision": "stop"})
        return bad_mode, waiting, bad_decision, ok, final, late, unknown

    (bad_mode, waiting, bad_decision, ok, final, late, unknown), _ = run_with_unity(app, body, goal_after_forward_m=4.0)
    assert bad_mode.status_code == 422
    assert waiting["status"] == "running" and waiting["watchdog"]["waiting"]
    assert waiting["watchdog"]["alarm"]["step"] == 2 and waiting["watchdog"]["alarm"]["reasons"][0]["text"] == "test reason"
    assert bad_decision.status_code == 422 and ok.status_code == 200
    assert final["status"] == "succeeded" and final["report"]["watchdog"]["alarms"][0]["decision"] == "continue"
    assert late.status_code == 409 and unknown.status_code == 404
