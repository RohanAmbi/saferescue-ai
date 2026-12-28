"""Unity bridge: lets synchronous agent code call Unity as a tool.

Unity is an HTTP *client* that long-polls the backend (GET /unity/poll) and posts results
(POST /unity/response). Reasons (see ENGINEERING_LOG DEC-002): no firewall/URL-ACL setup for a
server inside Unity, UnityWebRequest runs on the main thread (safe for scene access), and the
backend stays the single hub that the agent, the operator API and Unity all talk to.

Flow for one agent tool call:
    agent thread: bridge.capture() / bridge.move(cmd)
        -> enqueue {request_id, type, command} and block on a per-request Event
    Unity poll:   receives the request, executes it in the scene
    Unity post:   /unity/response {request_id, ...}  -> Event set -> agent thread resumes

Duplicate execution is prevented by command_id: Unity caches results per command_id and returns
the cached result (duplicate=true) if the same command is delivered twice.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from .schemas import MoveCommand, MoveResult, Observation

log = logging.getLogger("saferescue")


class BridgeError(RuntimeError):
    """Raised when Unity is unreachable or does not answer in time."""


class RobotInterface(Protocol):
    """What the agent needs from the simulator. UnityBridge and test fakes implement this."""

    def capture(self) -> Observation: ...

    def move(self, command: MoveCommand) -> MoveResult: ...

    def is_connected(self) -> bool: ...


@dataclass
class _Pending:
    request: dict[str, Any]
    event: threading.Event = field(default_factory=threading.Event)
    response: dict[str, Any] | None = None
    delivered_at: float | None = None


class UnityBridge:
    def __init__(self, request_timeout_s: float = 20.0, heartbeat_timeout_s: float = 5.0,
                 reconnect_grace_s: float = 0.0):
        self.request_timeout_s = request_timeout_s
        self.heartbeat_timeout_s = heartbeat_timeout_s
        # FAIL-034: how long a request waits for a silent Unity to poll again before failing (0: fail at once).
        self.reconnect_grace_s = reconnect_grace_s
        self._queue: queue.Queue[str] = queue.Queue()
        self._pending: dict[str, _Pending] = {}
        self._lock = threading.Lock()
        self._last_poll: float = 0.0
        self.unity_info: dict[str, Any] = {}

    # ------------------------------------------------------------ agent side
    def is_connected(self) -> bool:
        return (time.monotonic() - self._last_poll) < self.heartbeat_timeout_s

    def capture(self) -> Observation:
        resp = self._call({"type": "capture"})
        if resp.get("error"):
            raise BridgeError(f"Unity capture failed: {resp['error']}")
        return Observation.model_validate(resp["observation"])

    def move(self, command: MoveCommand) -> MoveResult:
        resp = self._call({"type": "move", "command": command.model_dump(mode="json")})
        if resp.get("error"):
            return MoveResult(command_id=command.command_id, status="error", message=resp["error"])
        return MoveResult.model_validate(resp["result"])

    def _await_unity(self) -> bool:
        """True once Unity is polling. FAIL-034: after a 20-minute hold with little free memory, Unity went silent for
        about 6 s and the next request failed at once; now a request first waits up to `reconnect_grace_s` for Unity
        to poll again. Nothing has been sent to Unity yet, so the robot stays where it is during the wait."""
        if self.is_connected():
            return True
        last, start = self._last_poll, time.monotonic()
        while time.monotonic() - start < self.reconnect_grace_s:
            time.sleep(0.1)
            if self.is_connected():
                if last:
                    log.warning("Unity polled again after %.1f s of silence (heartbeat %g s); request sent",
                                self._last_poll - last, self.heartbeat_timeout_s)
                return True
        return False

    def _call(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._await_unity():
            grace = f", nor in the {self.reconnect_grace_s:g} s grace period after it" if self.reconnect_grace_s else ""
            raise BridgeError(f"Unity is not connected (no poll within heartbeat timeout{grace})")
        request_id = f"req-{uuid.uuid4().hex[:12]}"
        request = {"request_id": request_id, **payload}
        request.setdefault("command", MoveCommand(action="stop", command_id="").model_dump(mode="json"))
        pending = _Pending(request=request)
        with self._lock:
            self._pending[request_id] = pending
        self._queue.put(request_id)
        try:
            if not pending.event.wait(self.request_timeout_s):
                raise BridgeError(
                    f"Unity did not answer {payload['type']} request within {self.request_timeout_s:.0f}s"
                )
            assert pending.response is not None
            return pending.response
        finally:
            with self._lock:
                self._pending.pop(request_id, None)

    # ------------------------------------------------------------ Unity side
    def poll(self, timeout_s: float = 1.0, info: dict[str, Any] | None = None) -> dict[str, Any]:
        """Called by GET /unity/poll. Returns the next request, or {'type': 'none'}."""
        self._last_poll = time.monotonic()
        if info:
            self.unity_info = info
        deadline = time.monotonic() + max(0.0, min(timeout_s, 10.0))
        while True:
            remaining = deadline - time.monotonic()
            try:
                request_id = self._queue.get(timeout=max(0.0, remaining))
            except queue.Empty:
                self._last_poll = time.monotonic()
                return {"type": "none", "request_id": ""}
            with self._lock:
                pending = self._pending.get(request_id)
            if pending is None:  # requester already timed out; skip stale request
                continue
            pending.delivered_at = time.monotonic()
            self._last_poll = time.monotonic()
            return pending.request

    def respond(self, response: dict[str, Any]) -> bool:
        """Called by POST /unity/response. Returns False if nobody is waiting (late/unknown)."""
        self._last_poll = time.monotonic()
        request_id = response.get("request_id", "")
        with self._lock:
            pending = self._pending.get(request_id)
        if pending is None:
            return False
        pending.response = response
        pending.event.set()
        return True
