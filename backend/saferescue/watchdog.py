"""Phase 7 (DEC-041): the behaviour watchdog as an advisory alarm in the live agent.

After each step that does not end the mission, the agent hands the watchdog its log so far. The watchdog builds the
step's features with the step-table code itself (`research/watchdog/build_table.py`: the same features from the same
log lines, rounded as the table stores them), scores them with round 2's logistic regression (frozen in EVAL-067 and
exported to `watchdog_model.json` by `research/watchdog/export_monitor.py`), and raises an alarm when the score is above
the threshold on two consecutive steps, the rule the monitor was tested with (EVAL-070).

Modes: "log" (scores and alarms are logged and shown; the robot carries on) and "ask" (on an alarm the robot holds
until the operator chooses Continue or Stop). Without a watchdog (mode "off") nothing here runs. After an alarm the
watchdog re-arms once the score has been at or below the threshold and at least REARM_STEPS steps have passed, so one
long pause does not alarm at every step. If instead the score stays above the threshold on each of the next
REMIND_STEPS steps, it raises a reminder (DEC-042): it holds the robot like an alarm and repeats every REMIND_STEPS steps
while the score stays high; a reminder counts as the latest alarm for the re-arm gap. Advisory only: it never changes
the agent's decisions; the operator decides.
"""

from __future__ import annotations

import json
import math
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

MODEL_PATH = Path(__file__).with_name("watchdog_model.json")
RESEARCH = Path(__file__).resolve().parents[2] / "research" / "watchdog"
MODES = ("off", "log", "ask")
DECISIONS = ("continue", "stop")
REARM_STEPS = 5     # DEC-041: no new alarm until this many steps after the last one
REMIND_STEPS = 10   # DEC-042: a reminder after this many steps in a row over the threshold since the last alarm
DECIMALS = 4       # the step table stores features rounded to 4 decimals (build_table.to_frame)
TOP_REASONS = 3


# ------------------------------------------------------------------------------------------------------------ model

class LinearModel:
    """Round 2's logistic regression as plain numbers: median fill with missing-value indicators, standard scaling,
    then the logistic function (the scikit-learn pipeline of `train_monitor.Logistic`, without scikit-learn)."""

    def __init__(self, spec: dict):
        self.spec = spec
        self.features: list[str] = list(spec["features"])
        self.medians = np.array([math.nan if v is None else v for v in spec["medians"]], float)
        self.kept = np.array(spec["kept"], int)                     # inputs the imputer keeps (not empty in training)
        self.indicators = np.array(spec["indicator_features"], int)  # inputs with a missing-value indicator column
        self.mean = np.array(spec["mean"], float)
        self.scale = np.array(spec["scale"], float)
        self.coef = np.array(spec["coef"], float)
        self.intercept = float(spec["intercept"])
        self.threshold = float(spec["threshold"])
        if not len(self.mean) == len(self.scale) == len(self.coef) == len(self.kept) + len(self.indicators):
            raise ValueError("watchdog model: column counts do not match")

    @classmethod
    def load(cls, path: Path = MODEL_PATH) -> "LinearModel":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    def design(self, X) -> np.ndarray:
        """The scaled model columns for rows of raw inputs (NaN: missing)."""
        X = np.atleast_2d(np.asarray(X, float))
        missing = np.isnan(X)
        filled = np.where(missing, self.medians, X)[:, self.kept]
        cols = np.hstack([filled, missing[:, self.indicators].astype(float)])
        return (cols - self.mean) / self.scale

    def scores(self, X) -> np.ndarray:
        """Probability of trouble for each row (scikit-learn's predict_proba[:, 1])."""
        z = self.design(X) @ self.coef + self.intercept
        return 1.0 / (1.0 + np.exp(-z))

    def contributions(self, x) -> np.ndarray:
        """Per input: its share of the score's log-odds (scaled value times weight, plus its missing-value
        indicator's share)."""
        c = self.design(x)[0] * self.coef
        out = np.zeros(len(self.features))
        np.add.at(out, self.kept, c[:len(self.kept)])
        np.add.at(out, self.indicators, c[len(self.kept):])
        return out

    def reasons(self, x, top: int = TOP_REASONS) -> list[dict]:
        """The inputs that raised this step's score most, in plain words."""
        x = np.asarray(x, float).ravel()
        c = self.contributions(x)
        out = []
        for j in np.argsort(c)[::-1][:top]:
            if c[j] <= 0:
                break
            value = None if math.isnan(x[j]) else round(float(x[j]), 3)
            out.append({"feature": self.features[j], "value": value, "contribution": round(float(c[j]), 3),
                        "text": describe(self.features[j], x[j])})
        return out


# --------------------------------------------------------------------------------------------------- plain words

_RULE = {"lane": "lane-keeping", "centre": "centre-keeping", "turn_first": "turn-first", "no_progress": "no-progress",
         "dither": "dithering", "other": "other"}
_SIDE = {"ahead": "ahead", "ahead_left": "ahead-left", "ahead_right": "ahead-right", "left": "to the left",
         "right": "to the right"}
_WORDS = {   # {s}: "s" unless the count is 1
    "step": "mission step {v:.0f}",
    "moved_m": "moved {v:.2f} m this step",
    "net_disp_5": "moved {v:.2f} m in the last 5 steps",
    "net_disp_10": "moved {v:.2f} m in the last 10 steps",
    "turn_abs_deg": "turned {v:.0f}° this step",
    "turned_in_place_deg": "turned {v:.0f}° on the spot since its last forward move",
    "net_turn_6": "net turn of {v:.0f}° over the last 6 steps",
    "reversals_6": "{v:.0f} change{s} of turning direction in the last 6 steps",
    "blocked_5": "{v:.0f} blocked forward move{s} in the last 5 steps",
    "obstructed_streak": "{v:.0f} obstructed move{s} in a row",
    "rej_all": "{v:.0f} proposal{s} rejected this step",
    "rej_all_5": "{v:.0f} proposal{s} rejected in the last 5 steps",
    "recovery_5": "{v:.0f} recovery move{s} by the agent in the last 5 steps",
    "guardrail": "{v:.0f} guardrail event{s} this step",
    "guardrail_5": "{v:.0f} guardrail event{s} in the last 5 steps",
    "lane_offset_abs": "{v:.2f} m from the corridor's centre line",
    "route_step": "at route step {v:.0f}",
    "route_dist": "{v:.1f} m still to go along the route",
    "route_gain_5": "{v:+.2f} m of progress along the route in the last 5 steps",
    "route_gain_10": "{v:+.2f} m of progress along the route in the last 10 steps",
    "since_best": "{v:.0f} step{s} without getting closer to the goal",
}


def describe(feature: str, value: float) -> str:
    """One input and its value in plain words, for the operator."""
    if value is None or math.isnan(value):
        if feature.startswith("clr_"):
            return "no range-sensor reading"
        if feature == "lane_offset_abs":
            return "no lane-position reading"
        return f"no reading for {feature}"
    if feature == "blocked":
        return "the last forward move was blocked" if value else "the last forward move was not blocked"
    if feature == "off_route":
        return "off the route" if value else "on the route"
    if feature.startswith("clr_"):
        return f"{value:.1f} m clear {_SIDE.get(feature[4:], feature[4:])}"
    s = "" if round(value) == 1 else "s"
    if feature in _WORDS:
        return _WORDS[feature].format(v=value, s=s)
    if feature.startswith("rej_"):
        rule, window = (feature[4:-2], "in the last 5 steps") if feature.endswith("_5") else (feature[4:], "this step")
        return f"{value:.0f} {_RULE.get(rule, rule)} rejection{s} {window}"
    return f"{feature} = {value:g}"


# ------------------------------------------------------------------------------------------------------ features

_table = None


def _table_code():
    """The step-table module, imported on first use (the backend loads research code only when a watchdog runs)."""
    global _table
    if _table is None:
        if str(RESEARCH) not in sys.path:
            sys.path.insert(0, str(RESEARCH))
        import build_table   # noqa: PLC0415  (research/watchdog/build_table.py)
        _table = build_table
    return _table


def step_rows(events: list[dict]) -> list[dict]:
    """The mission's feature rows so far, exactly as the step table builds them from `steps.jsonl`."""
    bt = _table_code()
    return bt.features(bt.read_steps(json.dumps(ev, ensure_ascii=False, default=str) for ev in events))


# ------------------------------------------------------------------------------------------------------ watchdog

class Watchdog:
    """One mission's advisory watchdog. The mission thread calls `after_step` (and, in mode "ask" after an alarm,
    `wait_for_decision`); the API calls `decide` and `view`."""

    def __init__(self, mode: str = "ask", model: LinearModel | None = None, logger=None,
                 rows: Callable[[list[dict]], list[dict]] = step_rows, rearm_steps: int = REARM_STEPS,
                 remind_steps: int | None = REMIND_STEPS):
        if mode not in ("log", "ask"):
            raise ValueError(f"watchdog mode must be 'log' or 'ask', not {mode!r}")
        if remind_steps is not None and remind_steps < 1:
            raise ValueError(f"remind_steps must be at least 1 (or None: no reminders), not {remind_steps!r}")
        self.mode = mode
        self.model = model if model is not None else LinearModel.load()
        self.logger = logger
        self.rows = rows
        self.rearm_steps = rearm_steps
        self.remind_steps = remind_steps      # None: no reminders (DEC-041's rule alone)
        self._lock = threading.Lock()
        self._decided = threading.Event()
        self._decision: str | None = None
        self._prev_over = False
        self._armed = True
        self._below_since_alarm = False
        self._over_run = 0                    # DEC-042: steps in a row over the threshold since the last alarm
        self.step: int | None = None
        self.score: float | None = None
        self.waiting = False
        self.alarm: dict | None = None        # the latest alarm or reminder, for the console
        self.alarms: list[dict] = []          # every alarm and reminder ("kind"), with the operator's decision

    def after_step(self, events: list[dict]) -> dict | None:
        """Score the newest step of the log; returns the alarm if this step raises one."""
        rows = self.rows(list(events))
        if not rows:
            return None
        row = rows[-1]
        step = int(row["step"])
        if step == self.step:              # no new step since the last call
            return None
        x = np.round(np.array([row.get(f, math.nan) for f in self.model.features], float), DECIMALS)
        score = float(self.model.scores(x)[0])
        over = score > self.model.threshold
        alarm = None
        with self._lock:
            remind = False
            if not self._armed:
                self._below_since_alarm |= not over
                if self._below_since_alarm and step >= self.alarms[-1]["step"] + self.rearm_steps:
                    self._armed = True
                # DEC-042: over the threshold on every step since the last alarm or reminder
                self._over_run = self._over_run + 1 if over and not self._below_since_alarm else 0
                remind = (self.remind_steps is not None and not self._below_since_alarm
                          and self._over_run >= self.remind_steps)
            fire = self._armed and over and self._prev_over
            self._prev_over = over
            self.step, self.score = step, score
            if fire or remind:
                alarm = {"step": step, "kind": "alarm" if fire else "reminder",
                         "since_step": None if fire else self.alarms[-1]["step"],
                         "score": round(score, 4), "threshold": round(self.model.threshold, 4),
                         "reasons": self.model.reasons(x), "mode": self.mode, "decision": None, "waited_s": None}
                self.alarms.append(alarm)
                self.alarm = alarm
                self._armed, self._below_since_alarm, self._over_run = False, False, 0
                if self.mode == "ask":
                    self.waiting, self._decision = True, None
                    self._decided.clear()
        if self.logger is not None:
            self.logger.event("watchdog", f"step {step}: score {score:.3f}" + (" (over the threshold)" if over else ""),
                              step=step, score=round(score, 4), over=over)
            if alarm:
                what = (f"ALARM at step {step}" if alarm["kind"] == "alarm" else
                        f"REMINDER at step {step}, over the threshold on every step since step {alarm['since_step']}")
                self.logger.event("watchdog", f"{what} (score {score:.3f}, threshold {self.model.threshold:.3f}): "
                                  + "; ".join(r["text"] for r in alarm["reasons"]),
                                  step=step, kind=alarm["kind"], score=alarm["score"], threshold=alarm["threshold"],
                                  reasons=alarm["reasons"], mode=self.mode)
        return alarm

    def wait_for_decision(self, cancel: threading.Event | None = None, poll_s: float = 0.2) -> str:
        """Hold the mission until the operator answers the pending alarm. Returns "continue", "stop", or "cancelled"
        (the mission was cancelled while waiting)."""
        start = time.monotonic()
        step = self.alarm["step"] if self.alarm else None
        if self.logger is not None:
            self.logger.event("watchdog", f"robot holding after step {step}: waiting for the operator", step=step)
        while True:
            if self._decided.wait(poll_s):
                decision = self._decision or "stop"
                break
            if cancel is not None and cancel.is_set():
                decision = "cancelled"
                break
        waited = round(time.monotonic() - start, 1)
        with self._lock:
            self.waiting = False
            if self.alarm is not None:
                self.alarm["decision"], self.alarm["waited_s"] = decision, waited
        if self.logger is not None:
            self.logger.event("watchdog", f"operator decision: {decision} (after {waited:.0f} s)", step=step,
                              decision=decision, waited_s=waited)
        return decision

    def decide(self, decision: str) -> bool:
        """The operator's answer to the pending alarm; False if no alarm is waiting for one."""
        if decision not in DECISIONS:
            raise ValueError(f"decision must be one of {DECISIONS}, not {decision!r}")
        with self._lock:
            if not self.waiting or self._decided.is_set():
                return False
            self._decision = decision
            self._decided.set()
        return True

    def view(self) -> dict:
        """The watchdog's state for the mission status and the console."""
        with self._lock:
            return {"mode": self.mode, "step": self.step,
                    "score": None if self.score is None else round(self.score, 4),
                    "threshold": round(self.model.threshold, 4), "waiting": self.waiting,
                    "alarm": dict(self.alarm) if self.alarm else None,
                    "alarms": sum(a["kind"] == "alarm" for a in self.alarms),
                    "reminders": sum(a["kind"] == "reminder" for a in self.alarms)}

    def summary(self) -> dict:
        """For the mission report: the mode and every alarm and reminder with its decision."""
        with self._lock:
            return {"mode": self.mode, "threshold": round(self.model.threshold, 4), "remind_steps": self.remind_steps,
                    "alarms": [dict(a) for a in self.alarms]}
