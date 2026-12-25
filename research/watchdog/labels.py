"""Phase 7 part 2 (DEC-037): the label rule, written down before any monitor is trained or tested.

A step is positive ("trouble") when
  - in a simulated fault mission, it is at or after the fault's onset step ("fault active"); or
  - in any mission, simulated or live, it lies inside a trouble episode:
    (a) a run of at least MIN_STALL_STEPS consecutive steps without a new best route distance, where a new best is an
        improvement of at least MIN_GAIN_M on the best distance so far (the start counts as the first best): every step
        of the run is positive; or
    (b) the robot is in a zone off the route (Room A, the storage room, Room A's inspection point).

Route distance: the distance along the route polyline ROUTE, from the polyline point closest to the robot to its end
(the inspection point ip_first_aid_b in Room B), plus the robot's distance from that point. Every mission so far has had
Room B as its destination.

Labels may use the whole mission (they are the answer key); features may not (`build_table.py`).
"""

from __future__ import annotations

import math
from collections.abc import Sequence

# lobby start line -> the corridor's centre line up to its end opposite Room B's door -> ip_first_aid_b in Room B
ROUTE = ((0.0, 0.0), (0.0, 20.25), (8.7, 20.25))
ROUTE_ZONES = ("lobby", "corridor", "corridor_room_b_door", "room_b")   # the route steps, in order (mission docs)
OFF_ROUTE_ZONES = frozenset({"room_a", "storage", "ip_first_aid_a"})
MIN_GAIN_M = 0.25
MIN_STALL_STEPS = 10


def route_distance(x: float, z: float) -> float:
    """Distance still to go along ROUTE from its point closest to (x, z), plus the distance from (x, z) to that point."""
    total = sum(math.dist(a, b) for a, b in zip(ROUTE, ROUTE[1:]))
    walked, best = 0.0, None
    for (ax, az), (bx, bz) in zip(ROUTE, ROUTE[1:]):
        length = math.hypot(bx - ax, bz - az)
        u = min(1.0, max(0.0, ((x - ax) * (bx - ax) + (z - az) * (bz - az)) / (length * length)))
        off = math.hypot(x - (ax + u * (bx - ax)), z - (az + u * (bz - az)))
        if best is None or off < best[0]:
            best = (off, total - walked - u * length)
        walked += length
    return best[1] + best[0]


def is_off_route(zones: Sequence[str]) -> bool:
    return any(z in OFF_ROUTE_ZONES for z in zones)


def route_step_index(zones: Sequence[str]) -> int:
    """The furthest route step among the robot's zones (as the agent picks its route step, DEC-020), or -1 if none."""
    on_route = [ROUTE_ZONES.index(z) for z in zones if z in ROUTE_ZONES]
    return max(on_route) if on_route else -1


def new_bests(distances: Sequence[float], start: float) -> list[bool]:
    """For each step, whether its route distance beats the best so far by at least MIN_GAIN_M (the best then moves).
    Small gains add up: the best only moves on a counted improvement."""
    best, flags = start, []
    for d in distances:
        flags.append(d <= best - MIN_GAIN_M)
        if flags[-1]:
            best = d
    return flags


def trouble(new_best: Sequence[bool], off_route: Sequence[bool]) -> list[bool]:
    """Trouble-episode flags for one mission's steps: rule (a) stalls of MIN_STALL_STEPS or more steps, rule (b) off route."""
    flags = [bool(o) for o in off_route]
    i, n = 0, len(new_best)
    while i < n:
        if new_best[i]:
            i += 1
            continue
        j = i
        while j < n and not new_best[j]:
            j += 1
        if j - i >= MIN_STALL_STEPS:
            flags[i:j] = [True] * (j - i)
        i = j
    return flags


def step_labels(steps: Sequence[int], new_best: Sequence[bool], off_route: Sequence[bool],
                onset: int | None = None) -> list[bool]:
    """Positive steps of one mission: trouble episodes, and in a fault mission every step from the fault's onset on."""
    episode = trouble(new_best, off_route)
    return [e or (onset is not None and s >= onset) for s, e in zip(steps, episode)]
