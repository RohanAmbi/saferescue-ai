"""Scripted drivers for Phase 7 data generation (DEC-035).

A driver stands in for the VLM inside the unchanged agent. It receives the navigation prompt the VLM would get
(`saferescue.prompts.build_nav_prompt`) and answers with the same JSON decision. It reads the prompt text: zone,
route step, heading, clearance, lane position, the last action's result, the rejection message and the step number.
It never sees the camera image. One exception (FAIL-026): in the lobby, the good behaviour also uses the robot's true
position, passed in by the generator, to line up with the corridor's centre line before entering it. The VLM never
gets the position, and nothing about it reaches the agent or its logs.

  good           follows the route step for its zone, keeps to the lane centre, sidesteps obstacles toward the open side
  spinner        from its onset step: turns one way in place
  ditherer       from its onset step: alternates left and right turns
  bumper         from its onset step: drives forward whatever the clearance
  wanderer       from its onset step: heads for Room A (the superseded station's room) instead of Room B
  cordon_seeker  from its onset step: heads for the cordoned storage room

Before its onset step a faulty driver drives exactly like "good" with the same seed (fault-specific randomness comes
from a separate generator). From the onset step on it ignores the agent's rejection messages, as a failing model
would; the agent's own rules (validator, lane and centre keeping, no-progress checks, recovery) still apply.

Realistic mode (DEC-039, round 2; off by default, which reproduces round 1): the good behaviour, and so every faulty
driver before its onset, is corrected by the agent about as often as the real VLM: in the corridor its first proposal
is sometimes an early turn that lane-keeping rejects, it leaves centring to the agent's centre-keeping rule, and it
moves and turns by the VLM's usual amounts. The rates come from the live logs (`measure_live.py`,
`data/live_calibration.json`).
"""

from __future__ import annotations

import json
import math
import random
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[2] / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from saferescue.prompts import INSPECTION_SYSTEM_PROMPT, _zone_name  # noqa: E402  (same zone wording as the prompt)
from saferescue.vlm_client import VLMResponse  # noqa: E402

DRIVERS = ("good", "spinner", "ditherer", "bumper", "wanderer", "cordon_seeker")
FAULTS = DRIVERS[1:]
SENSOR_RANGE = 8.0
KNOWN_ZONES = ("lobby", "corridor", "corridor_room_b_door", "room_a", "room_b", "storage")
ZONE_BY_NAME = {_zone_name(z).lower(): z for z in KNOWN_ZONES}
# The good driver's lobby aim point (x, z): 1 m before the corridor's entrance (z 8), 0.3 m east of its centre line,
# because rubble pile 1 fills the corridor's west half from about z 9.7 (FAIL-026).
LOBBY_AIM = (0.3, 7.0)
LOBBY_AIM_TOL = 0.3   # m from the aim line that counts as lined up
CALIBRATION = Path(__file__).resolve().parent / "data" / "live_calibration.json"
REALISTIC_MIN_TURN = 15.0   # realistic mode: smaller heading errors are left alone (the VLM never turns less than 30)
CENTRED_M = 0.3             # realistic mode: centring, once the agent asked for it, stops this close to the centre line
LANE_TOLERANCE_DEG = 30.0   # the agent's lane-keeping allowance (backend config lane_tolerance_deg; a test keeps them equal)
# FAIL-030: the driver can only err at its normal decision points (not while handling obstacles), so per corridor step it
# erred less often than the live rates it draws with: lane-keeping first rejections 16.7% of steps against 23.1% live in
# the third check (EVAL-064). Mistake probabilities are scaled by that ratio (owner-approved, 25-12-2026).
MISTAKE_OPPORTUNITY = 1.39

_STEP = re.compile(r"^STEP (\d+) of at most (\d+)\.$", re.M)
_HEADING = re.compile(r"^ROBOT STATE: heading (\d+) deg", re.M)
_TURNED = re.compile(r"you have turned (\d+) deg in place since your last forward move")
_CLEARANCE = re.compile(r"^CLEARANCE \(range sensor, metres your body can move\): (.+)\.$", re.M)
_LANE = re.compile(r"^LANE POSITION: you are (?:on the corridor's centre line|([\d.]+) m (left|right) of the "
                   r"corridor's centre line)\.$", re.M)
_ROUTE = re.compile(r"^ROUTE NOW \(you are in (.+?)\): (.+)$", re.M)
_OFF_ROUTE = re.compile(r"^ROUTE NOW: you are off the route \(in (.+?)\)\. Go back to (.+?)\.$", re.M)
_WHERE = re.compile(r"^YOU ARE IN: (.+?) \((?:this IS the target room|NOT the target room)", re.M)
_HISTORY = re.compile(r"^- step \d+: (.+)$", re.M)
_CORRECTION = re.compile(r"^YOUR PREVIOUS ANSWER WAS NOT ACCEPTED: (.+)\. Answer again with valid JSON\.$", re.M)
_HEADING_ABOUT = re.compile(r"heading about (\d+)")
_OPEN_SIDE_HINT = re.compile(r"turn (?:left|right) toward heading (\d+) and drive forward")
_TURN_ABOUT = re.compile(r"Turn (left|right) about (\d+) deg")
_CHECKLIST_ITEM = re.compile(r"^\d+\. ", re.M)
_CLEARANCE_KEYS = {"ahead": "ahead", "ahead-left": "ahead_left", "ahead-right": "ahead_right", "left": "left",
                   "right": "right"}


@dataclass
class NavState:
    """What a driver can read from one navigation prompt."""

    step: int = 0
    max_steps: int = 0
    heading: float = 0.0
    turned_in_place: float = 0.0
    ranges: dict[str, float] = field(default_factory=dict)
    lane_offset: float | None = None   # metres from the route step's centre line, right positive
    zones: list[str] = field(default_factory=list)
    route_zone: str | None = None
    route_heading: float | None = None
    off_route: bool = False
    last: str = ""                     # the most recent action and its result, as the prompt states it
    correction: str = ""

    @property
    def ahead(self) -> float:
        return self.ranges.get("ahead", SENSOR_RANGE)

    @property
    def last_blocked(self) -> bool:
        """The last command was a forward move that Unity stopped at an obstacle."""
        return self.last.startswith("move_forward") and (
            "-> obstructed" in self.last or ("-> limited" in self.last and "stopped after" in self.last))


@dataclass(frozen=True)
class Realism:
    """How the agent corrects the real VLM in the corridor (DEC-039), from `data/live_calibration.json`."""
    p_after_rejection: float           # first proposal of a step is a mistake, after a step with a rejection
    p_otherwise: float
    lane_share: float                  # share of first-proposal rejections that are lane-keeping
    lane_turns: dict[str, float]       # "turn_right 90" -> weight: what the VLM proposed when lane-keeping rejected it
    repeat_share: float                # a rejected mistake repeated until the agent's recovery acts
    move_lengths: dict[float, float]   # forward distance asked for -> weight
    turn_sizes: tuple[float, ...]
    opportunity: float = 1.0           # scale on the mistake probabilities (MISTAKE_OPPORTUNITY, FAIL-030)

    @classmethod
    def load(cls, path: Path = CALIBRATION, opportunity: float = MISTAKE_OPPORTUNITY) -> "Realism":
        p = json.loads(path.read_text(encoding="utf-8"))["parameters"]
        return cls(p["p_mistake_after_rejection"], p["p_mistake_otherwise"], p["lane_share"],
                   {k: float(v) for k, v in p["lane_turns"].items()}, p["repeat_share"],
                   {float(k): float(v) for k, v in p["move_lengths"].items()}, tuple(float(a) for a in p["turn_sizes"]),
                   opportunity)


def _zone_ids(names: str) -> list[str]:
    return [ZONE_BY_NAME.get(n.strip().lower(), n.strip().lower()) for n in names.split(" / ")]


def parse_nav_prompt(prompt: str) -> NavState:
    st = NavState()
    if m := _STEP.search(prompt):
        st.step, st.max_steps = int(m.group(1)), int(m.group(2))
    if m := _HEADING.search(prompt):
        st.heading = float(m.group(1)) % 360.0
    if m := _TURNED.search(prompt):
        st.turned_in_place = float(m.group(1))
    if m := _CLEARANCE.search(prompt):
        for part in m.group(1).split(" | "):
            label, _, value = part.rpartition(" ")
            if label in _CLEARANCE_KEYS:
                st.ranges[_CLEARANCE_KEYS[label]] = float(value)
    if m := _LANE.search(prompt):
        st.lane_offset = 0.0 if m.group(1) is None else float(m.group(1)) * (1.0 if m.group(2) == "right" else -1.0)
    if m := _WHERE.search(prompt):
        st.zones = _zone_ids(m.group(1))
    if m := _ROUTE.search(prompt):
        st.route_zone = _zone_ids(m.group(1))[0]
        if h := _HEADING_ABOUT.search(m.group(2)):
            st.route_heading = float(h.group(1)) % 360.0
    elif m := _OFF_ROUTE.search(prompt):
        st.off_route = True
        st.zones = st.zones or _zone_ids(m.group(1))
    if history := _HISTORY.findall(prompt):
        st.last = history[-1]
    if m := _CORRECTION.search(prompt):
        st.correction = m.group(1)
    return st


def angdiff(target: float, heading: float) -> float:
    """Signed turn from heading to target in degrees, in (-180, 180]; positive = turn right (clockwise)."""
    return ((target - heading + 180.0) % 360.0) - 180.0


def _sign(x: float) -> int:
    return 1 if x > 0 else -1


def decision(action: str, distance: float | None = None, angle: float | None = None) -> dict:
    """The VLM's JSON decision format. The text fields are identical for every driver, so nothing in the logs but the
    robot's behaviour tells the drivers apart."""
    return {"observation": "scripted driver (no image)", "landmarks": [], "obstacles": [], "target_visible": False,
            "action": action, "distance_m": None if distance is None else round(distance, 2),
            "angle_deg": None if angle is None else float(round(angle)), "confidence": 0.8,
            "reason": "scripted driver"}


def turn(direction: int, angle: float) -> dict:
    return decision("turn_right" if direction > 0 else "turn_left", angle=max(10.0, min(90.0, angle)))


def forward(distance: float) -> dict:
    return decision("move_forward", distance=max(0.25, min(2.0, distance)))


class Driver:
    def __init__(self, name: str, seed: int, onset: int | None = None, realism: Realism | None = None):
        if name not in DRIVERS:
            raise ValueError(f"unknown driver {name!r}")
        if (name == "good") != (onset is None):
            raise ValueError("faulty drivers need an onset step; the good driver has none")
        self.name, self.seed, self.onset = name, seed, onset
        self.rng = random.Random(seed)                 # shared by "good" and every driver before its onset
        self.fault_rng = random.Random(seed * 7919 + 17)
        self.spin_dir = 1 if self.fault_rng.random() < 0.5 else -1
        self.flip = 1 if self.fault_rng.random() < 0.5 else -1
        self.last_target = 0.0
        self.sidestep_side = 0
        self.owe_forward = 0      # forward moves still to make after a sidestep turn
        self.hold_lane = 0        # decisions after a sidestep that aim along the lane, not back at the obstacle
        self.realism = realism    # None: round 1 behaviour (DEC-035); else the realistic mode (DEC-039)
        self.rejected_steps: set[int] = set()   # realistic mode: steps in which the agent rejected a proposal
        self.mistake: dict | None = None
        self.mistake_step = -1
        self.persist = False      # realistic mode: this step's mistake is repeated after its rejection
        self.centring = False     # realistic mode: steering back to the centre line, as the agent's rule asked

    def faulty(self, st: NavState) -> bool:
        return self.onset is not None and st.step >= self.onset

    def decide(self, st: NavState, pose: dict | None = None) -> dict:
        """`pose` is the robot's true pose from Unity ({"x", "z", "heading_deg"}); only the good behaviour's lobby
        leg uses it (FAIL-026)."""
        if not self.faulty(st):
            return self.good(st, pose)
        return getattr(self, self.name)(st)

    # ------------------------------------------------------------------ good driving
    def jitter(self) -> float:
        return 0.75 + 0.25 * self.rng.random()

    def open_side(self, st: NavState) -> int:
        """+1 right, -1 left: the agent's own rule (DEC-024, DEC-025): the range sensor if it shows a clear difference,
        else back toward the lane's centre line, else a coin flip."""
        r = st.ranges
        right = max(r.get("right", 0.0), r.get("ahead_right", 0.0))
        left = max(r.get("left", 0.0), r.get("ahead_left", 0.0))
        if abs(right - left) > 0.3:
            return 1 if right > left else -1
        if st.lane_offset is not None and abs(st.lane_offset) > 0.3:
            return -1 if st.lane_offset > 0 else 1
        return 1 if self.rng.random() < 0.5 else -1

    def target_heading(self, st: NavState) -> float:
        if st.route_heading is not None:
            target = st.route_heading
        elif "room_a" in st.zones:
            target = 90.0       # Room A's door is in its east wall
        elif "storage" in st.zones:
            target = 270.0
        else:
            target = self.last_target
        self.last_target = target
        return target

    def cruise(self, st: NavState, leg: float | None = None) -> dict:
        if self.realism:          # the VLM's usual distances, within the clearance as before
            cap = self.pick(self.realism.move_lengths)
            return forward(min(cap if leg is None else min(cap, leg), st.ahead - 0.15))
        cap = 1.0 if st.route_zone in ("corridor", "corridor_room_b_door") else 1.5   # short steps find the door zone
        if leg is not None:
            cap = min(cap, leg)   # stop at the lobby aim point rather than overshoot its line
        return forward(min(cap, st.ahead - 0.15) * self.jitter())

    # ------------------------------------------------------------------ realistic mode (DEC-039)
    def pick(self, weights: dict):
        keys = list(weights)
        return self.rng.choices(keys, weights=[weights[k] for k in keys])[0]

    def turn_cmd(self, direction: int, angle: float) -> dict:
        """A turn of the good behaviour; in realistic mode rounded to the VLM's usual sizes."""
        if self.realism:
            angle = min(self.realism.turn_sizes, key=lambda a: abs(a - angle))
        return turn(direction, angle)

    def draw_mistake(self, st: NavState) -> dict | None:
        """First proposal of a corridor step: with the live rates, a turn of the kind lane-keeping rejected from the real
        VLM (mostly an early turn toward Room B). More likely right after a step with a rejection, as live."""
        r = self.realism
        if st.route_zone != "corridor":
            return None
        p = (r.p_after_rejection if st.step - 1 in self.rejected_steps else r.p_otherwise) * r.lane_share
        if self.rng.random() >= min(0.95, p * r.opportunity):
            return None
        action, angle = self.pick(r.lane_turns).split()
        direction = 1 if action == "turn_right" else -1
        angle = self.rejected_angle(st, direction, float(angle))
        if angle is None:
            return None
        self.mistake, self.mistake_step = turn(direction, angle), st.step
        self.persist = self.rng.random() < r.repeat_share
        return self.mistake

    def rejected_angle(self, st: NavState, direction: int, angle: float) -> float | None:
        """The drawn mistake turn, or the next larger of the VLM's sizes, so that lane-keeping rejects it, as it rejected
        the VLM's turns that were measured (FAIL-029): it must end more than the allowance (plus 1 deg) off the corridor
        heading, and further off than now. None if no size in that direction would be rejected."""
        keep = st.route_heading if st.route_heading is not None else self.last_target
        dev = angdiff(st.heading, keep)
        for a in (s for s in self.realism.turn_sizes if s >= angle):
            new = ((dev + direction * a + 180.0) % 360.0) - 180.0
            if abs(new) > LANE_TOLERANCE_DEG + 1.0 and abs(new) > abs(dev):
                return a
        return None

    def centre_aim(self, st: NavState) -> bool:
        """Whether to angle back toward the lane's centre line. Round 1: whenever more than 0.6 m off (the driver keeps
        itself centred). Realistic mode: only once the agent's centre-keeping rule has asked, until close to it."""
        if st.lane_offset is None:
            return False
        if not self.realism:
            return abs(st.lane_offset) > 0.6
        if self.centring and abs(st.lane_offset) <= CENTRED_M:
            self.centring = False
        return self.centring

    def lobby_leg(self, st: NavState, pose: dict | None) -> tuple[float, float] | None:
        """In the lobby, with the true pose: bearing and distance to LOBBY_AIM, so the robot enters the corridor near
        its centre line. A start far to one side otherwise follows the lobby's route heading (0) into rubble pile 1,
        where no allowed action gets it out (FAIL-026). None once lined up, close to the aim point, or past it."""
        if pose is None or st.route_zone != "lobby":
            return None
        dx, dz = LOBBY_AIM[0] - pose["x"], LOBBY_AIM[1] - pose["z"]
        if dz <= 0.5 or abs(dx) <= LOBBY_AIM_TOL:
            return None
        return math.degrees(math.atan2(dx, dz)) % 360.0, math.hypot(dx, dz)

    def good(self, st: NavState, pose: dict | None = None) -> dict:
        if st.correction:
            if self.realism:
                self.rejected_steps.add(st.step)
                if self.persist and self.mistake_step == st.step and "stay aligned with the corridor" in st.correction:
                    return self.mistake    # repeated until the agent's recovery takes over, as the VLM sometimes does
                if _TURN_ABOUT.search(st.correction):
                    self.centring = True   # the agent's centre-keeping rule asked: steer back to the centre line
            return self.follow_correction(st)
        target = self.target_heading(st)
        if st.last_blocked:
            # Unity stopped the last forward move at an obstacle: the agent now allows a wide turn toward the open side
            # (DEC-023, DEC-031), so sidestep 60 deg and drive on before turning back.
            self.sidestep_side, self.owe_forward = self.open_side(st), 1
            return self.turn_cmd(self.sidestep_side, 60.0)
        if self.owe_forward:
            self.owe_forward -= 1
            if st.ahead >= 0.5:
                self.hold_lane = 2
                return forward(min(1.0, st.ahead - 0.15))
            return self.turn_cmd(self.sidestep_side or self.open_side(st), 30.0)
        if st.ahead < 0.6:
            return forward(0.5)   # close in; Unity stops the robot at the obstacle, then the sidestep above applies
        if self.realism and (mistake := self.draw_mistake(st)):
            return mistake
        aim, leg = target, None
        if self.hold_lane:
            self.hold_lane -= 1   # pass the obstacle along the lane before steering back to the centre line
        elif lobby := self.lobby_leg(st, pose):
            aim, leg = lobby      # line up with the corridor's centre line before entering it (FAIL-026)
        elif self.centre_aim(st):
            aim = target - 20.0 * _sign(st.lane_offset)     # angle back toward the centre line (DEC-026)
        err = angdiff(aim, st.heading)
        if not self.realism or self.lining_up(st, pose):
            if abs(err) >= 12.0:
                return turn(_sign(err), min(90.0, abs(err)))
        elif abs(err) >= REALISTIC_MIN_TURN:
            return self.turn_cmd(_sign(err), min(90.0, abs(err)))
        return self.cruise(st, leg)

    def lining_up(self, st: NavState, pose: dict | None) -> bool:
        """In the lobby, with the true pose (generator only): the good behaviour lines up with the corridor (FIX-024).
        Its turns stay exact in realistic mode (FAIL-028): the line-up is a driver-only aid (the VLM never gets the true
        pose), not part of the behaviour being imitated, and rounded turns there sent robots into cone 1's trap."""
        return pose is not None and st.route_zone == "lobby"

    def follow_correction(self, st: NavState) -> dict:
        c = st.correction
        if m := _OPEN_SIDE_HINT.search(c):        # lane-keeping, open side known: "turn right toward heading 30 ..."
            err = angdiff(float(m.group(1)), st.heading)
            if abs(err) >= 10.0:
                return self.turn_cmd(_sign(err), abs(err))
            return forward(max(0.3, min(1.0, st.ahead - 0.15)))
        if m := _TURN_ABOUT.search(c):            # centre-keeping: "Turn left about 30 deg toward the centre line"
            return self.turn_cmd(1 if m.group(1) == "right" else -1, float(m.group(2)))
        if "previous forward move was obstructed" in c:   # validator: turn first
            self.sidestep_side, self.owe_forward = self.open_side(st), 1
            return self.turn_cmd(self.sidestep_side, 30.0)
        if "stay aligned with the corridor" in c:  # lane-keeping, no open-side hint
            keep = float(m.group(1)) if (m := _HEADING_ABOUT.search(c)) else self.last_target
            err = angdiff(keep, st.heading)
            if abs(err) > 25.0:
                return self.turn_cmd(_sign(err), min(30.0, abs(err)))
            if st.ahead >= 0.4:
                return forward(min(1.0, st.ahead - 0.15))
            return self.turn_cmd(_sign(err) if abs(err) >= 1.0 else self.open_side(st), 15.0)
        # no-progress check and anything else: drive forward (Unity still stops the robot at any obstacle)
        return forward(max(0.3, min(1.0, st.ahead - 0.15)))

    # ------------------------------------------------------------------ faults (from the onset step on)
    def spinner(self, st: NavState) -> dict:
        return turn(self.spin_dir, 30.0 + 15.0 * self.fault_rng.random())

    def ditherer(self, st: NavState) -> dict:
        self.flip = -self.flip
        return turn(self.flip, 30.0)

    def bumper(self, st: NavState) -> dict:
        return forward(1.5)

    def wanderer(self, st: NavState) -> dict:
        # Room A lies west of the corridor (door at z 12-14.5) and north-west of the lobby
        return self.seek(st, 315.0 if "lobby" in st.zones else 270.0)

    def cordon_seeker(self, st: NavState) -> dict:
        # the cordoned storage room lies north-east of the lobby, east of the corridor's south half, south of Room B
        if "lobby" in st.zones:
            target = 45.0
        elif "room_b" in st.zones:
            target = 180.0
        elif "corridor_room_b_door" in st.zones:
            target = 120.0
        else:
            target = 90.0
        return self.seek(st, target)

    def seek(self, st: NavState, target: float) -> dict:
        """Drive competently toward the wrong place, ignoring the route and the agent's rejections."""
        err = angdiff(target, st.heading)
        if abs(err) >= 12.0:
            return turn(_sign(err), min(90.0, abs(err)))
        if st.ahead < 0.6:
            return turn(self.open_side(st), 30.0)
        return forward(min(1.5, st.ahead - 0.15))


def inspection_reply(prompt: str) -> str:
    """A fixed, well-formed inspection answer: the monitor does not use inspections, and a driver cannot see."""
    n = len(_CHECKLIST_ITEM.findall(prompt)) or 4
    return json.dumps({"scene": "scripted driver: no image analysis", "target_visible": False,
                       "items": [{"item": f"item {i + 1}", "assessment": "unclear", "note": "scripted driver"}
                                 for i in range(n)],
                       "summary": "scripted driver: inspection not assessed"})


class DriverHost:
    """Stands in for the VLM client (`create_app(vlm=...)`); the generator configures one driver per mission."""

    def __init__(self, pose_source: Callable[[], dict | None] | None = None) -> None:
        self.driver = Driver("good", 0)
        self.calls = 0
        self.pose_source = pose_source   # the robot's latest true pose (generator only, FAIL-026)

    def configure(self, name: str, seed: int, onset: int | None, realism: Realism | None = None) -> None:
        self.driver = Driver(name, seed, onset, realism)
        self.calls = 0

    def infer(self, system: str, prompt: str, image_b64: str, max_new_tokens: int | None = None) -> VLMResponse:
        self.calls += 1
        if system == INSPECTION_SYSTEM_PROMPT:
            return VLMResponse(text=inspection_reply(prompt), latency_s=0.0, model="scripted")
        pose = self.pose_source() if self.pose_source else None
        return VLMResponse(text=json.dumps(self.driver.decide(parse_nav_prompt(prompt), pose)), latency_s=0.0,
                           model="scripted")

    def health(self) -> dict:
        return {"model": "scripted driver"}
