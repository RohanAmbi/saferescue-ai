"""FastAPI backend: operator API, Unity bridge endpoints, and milestone/debug endpoints.

Run:  cd backend ; python -m uvicorn saferescue.api:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import logging
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from .agent.graph import AgentTools, run_mission
from .bridge import BridgeError, UnityBridge
from .config import Settings, get_settings
from .detector import Detector, StationModel
from .prompts import INSPECTION_SYSTEM_PROMPT, SYSTEM_PROMPT, build_inspection_prompt, build_nav_prompt
from .rag.mission_docs import checklist_for, checklist_guidance_for, known_exercises, load_mission_docs
from .run_logger import RunLogger
from .safety import SafetyContext, validate_decision
from .schemas import Action, DestinationResolution, MissionRequest, MissionStatus, VLMDecision, WatchdogDecision
from .vlm_client import HttpVLMClient, VLMClient, VLMError, parse_decision, parse_inspection
from .watchdog import LinearModel, Watchdog

log = logging.getLogger("saferescue")


class Mission:
    def __init__(self, mission_id: str, req: MissionRequest, logger: RunLogger, watchdog: Watchdog | None = None,
                 detector: Detector | None = None):
        self.id = mission_id
        self.req = req
        self.logger = logger
        self.watchdog = watchdog
        self.detector = detector
        self.status = "queued"
        self.step = 0
        self.report: dict | None = None
        self.cancel = threading.Event()
        self.thread: threading.Thread | None = None

    def view(self) -> MissionStatus:
        return MissionStatus(
            mission_id=self.id, status=self.status, instruction=self.req.instruction,
            exercise_id=self.req.exercise_id, step=self.step, report=self.report,
            events=self.logger.events[-60:], watchdog=self.watchdog.view() if self.watchdog else None,
            detector=self.detector.view(list(self.logger.events)) if self.detector else None,
        )


def _load_sop_retriever(s: Settings):
    if not (s.index_dir / "sop_meta.json").exists():
        log.warning("SOP index not found at %s; run scripts/build_sop_index.py", s.index_dir)
        return None
    from .rag.embedder import BGEEmbedder
    from .rag.sop_index import SOPRetriever

    return SOPRetriever(s.index_dir, BGEEmbedder(s.embedding_model))


def create_app(
    settings: Settings | None = None,
    bridge: UnityBridge | None = None,
    vlm: VLMClient | None = None,
    sop_retriever: Any = "auto",
) -> FastAPI:
    s = settings or get_settings()
    state: dict[str, Any] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state["bridge"] = bridge or UnityBridge(s.unity_request_timeout_s, s.unity_heartbeat_timeout_s,
                                                s.unity_reconnect_grace_s)
        state["vlm"] = vlm if vlm is not None else (HttpVLMClient(s.vlm_url, s.vlm_api_key, s.vlm_timeout_s, s.vlm_max_new_tokens) if s.vlm_url else None)
        state["docs"] = load_mission_docs(s.mission_doc_dir)
        state["sop"] = _load_sop_retriever(s) if sop_retriever == "auto" else sop_retriever
        state["missions"] = {}
        state["active"] = None
        yield

    app = FastAPI(title="SafeRescue AI backend", version="0.1.0", lifespan=lifespan)

    def B() -> UnityBridge:
        return state["bridge"]

    # ------------------------------------------------------------------ health
    @app.get("/health")
    def health():
        return {
            "unity_connected": B().is_connected(),
            "unity_info": B().unity_info,
            "vlm_configured": state["vlm"] is not None,
            "sop_index_loaded": state["sop"] is not None,
            "sop_chunks": len(state["sop"].rows) if state["sop"] is not None else 0,
            "mission_docs": len(state["docs"]),
            "exercises": known_exercises(state["docs"]),
            "active_mission": state["active"],
        }

    @app.get("/health/vlm")
    def health_vlm():
        v = state["vlm"]
        if v is None:
            raise HTTPException(503, "VLM not configured; set SAFERESCUE_VLM_URL")
        try:
            return v.health()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, f"VLM unreachable: {e}") from e

    # ------------------------------------------------------------------ Unity bridge
    @app.get("/unity/poll")
    def unity_poll(timeout: float = 1.0, scene: str = ""):
        return B().poll(timeout, {"scene": scene} if scene else None)

    @app.post("/unity/response")
    async def unity_response(request: Request):
        payload = await request.json()
        return {"accepted": B().respond(payload)}

    # ------------------------------------------------------------------ missions
    # FAIL-033: the one-mission check, the model loads and the registration run under one lock. Without it, a second
    # request that arrived while the first was still loading its models (the detector's first load takes seconds)
    # passed the check as well, and two missions ran at once.
    start_lock = threading.Lock()

    @app.post("/missions", response_model=MissionStatus)
    def start_mission(req: MissionRequest):
        with start_lock:
            if state["active"] and state["missions"][state["active"]].status in ("queued", "running"):
                raise HTTPException(409, f"mission {state['active']} is still running")
            model = None
            if req.watchdog != "off":      # DEC-041; loaded before the mission is registered, so a failure leaves none
                try:
                    model = LinearModel.load()
                except (OSError, ValueError, KeyError) as e:
                    raise HTTPException(503, f"watchdog model unavailable: {e}") from e
            station = None
            if req.detector != "off":      # DEC-044; loaded before the mission is registered, like the watchdog's model
                try:
                    station = StationModel.load(s.detector_model)
                except Exception as e:  # noqa: BLE001  (no library, no file, or a file ultralytics cannot read)
                    raise HTTPException(503, f"detector unavailable: {e}") from e
            mission_id = f"m-{uuid.uuid4().hex[:8]}"
            logger = RunLogger(s.runs_dir, mission_id)
            watchdog = Watchdog(req.watchdog, model=model, logger=logger) if model is not None else None
            detector = (Detector(req.detector, model=station, threshold=s.detector_threshold, logger=logger)
                        if station is not None else None)
            m = Mission(mission_id, req, logger, watchdog, detector)
            state["missions"][mission_id] = m
            state["active"] = mission_id   # status "queued": from here on the check above refuses a second start

        def on_update(patch: dict) -> None:
            if "step" in patch:
                m.step = patch["step"]

        tools = AgentTools(robot=B(), vlm=state["vlm"], mission_docs=state["docs"], settings=s, today=s.mission_date,
                           logger=m.logger, sop_retriever=state["sop"], cancel=m.cancel, on_update=on_update,
                           watchdog=m.watchdog, detector=m.detector)

        def worker() -> None:
            m.status = "running"
            try:
                m.report = run_mission(tools, mission_id, req.instruction, req.exercise_id, req.max_steps)
                m.status = m.report["outcome"]
            except Exception as e:  # noqa: BLE001
                log.exception("mission crashed")
                m.logger.event("agent", f"mission crashed: {e}")
                m.status = "failed"
                m.report = {"outcome": "failed", "reason": f"internal error: {e}"}

        m.thread = threading.Thread(target=worker, name=mission_id, daemon=True)
        m.thread.start()
        return m.view()

    @app.get("/missions/{mission_id}", response_model=MissionStatus)
    def get_mission(mission_id: str):
        m = state["missions"].get(mission_id)
        if m is None:
            raise HTTPException(404, "unknown mission")
        return m.view()

    @app.post("/missions/{mission_id}/cancel")
    def cancel_mission(mission_id: str):
        m = state["missions"].get(mission_id)
        if m is None:
            raise HTTPException(404, "unknown mission")
        m.cancel.set()
        return {"cancelling": True}

    @app.post("/missions/{mission_id}/watchdog")
    def watchdog_decision(mission_id: str, body: WatchdogDecision):
        """The operator's answer to a watchdog alarm (DEC-041): "continue" lets the robot carry on, "stop" ends the
        mission. 409 if no alarm is waiting for an answer."""
        m = state["missions"].get(mission_id)
        if m is None:
            raise HTTPException(404, "unknown mission")
        if m.watchdog is None:
            raise HTTPException(409, "this mission runs without a watchdog")
        if not m.watchdog.decide(body.decision):
            raise HTTPException(409, "the watchdog is not waiting for a decision")
        return m.watchdog.view()

    @app.get("/missions/{mission_id}/frame")
    def mission_frame(mission_id: str):
        m = state["missions"].get(mission_id)
        if m is None or m.logger.latest_frame is None:
            raise HTTPException(404, "no frame yet")
        return Response(m.logger.latest_frame, media_type="image/jpeg")

    # ------------------------------------------------------------------ milestone / debug endpoints
    @app.post("/debug/capture")
    def debug_capture():
        """Milestone 1: request a camera frame from Unity."""
        try:
            obs = B().capture()
        except BridgeError as e:
            raise HTTPException(503, str(e)) from e
        state["last_frame"] = obs
        return {"width": obs.width, "height": obs.height, "pose": obs.pose, "zones": obs.zones,
                "frame": obs.frame, "jpeg_bytes": len(obs.image_b64) * 3 // 4}

    @app.get("/debug/last_frame")
    def debug_last_frame():
        import base64

        obs = state.get("last_frame")
        if obs is None:
            raise HTTPException(404, "no frame captured yet")
        return Response(base64.b64decode(obs.image_b64), media_type="image/jpeg")

    @app.post("/debug/move")
    def debug_move(decision: dict = Body(..., examples=[{"action": "turn_left", "angle_deg": 30}])):
        """Milestone 1: send a manual command through the same validator + bridge path."""
        try:
            d = VLMDecision.model_validate({"confidence": 1.0, **decision})
        except Exception as e:  # noqa: BLE001
            raise HTTPException(422, str(e)) from e
        vr = validate_decision(d, SafetyContext(), s)
        if not vr.ok:
            return {"validation": vr.model_dump(mode="json")}
        try:
            result = B().move(vr.command)
        except BridgeError as e:
            raise HTTPException(503, str(e)) from e
        return {"validation": vr.model_dump(mode="json"), "result": result}

    @app.post("/debug/vlm_step")
    def debug_vlm_step(target: str = "the first-aid station in Room B", execute: bool = True):
        """Milestone 2/3: one real cycle: Unity frame -> Qwen2.5-VL -> parse -> validate -> Unity move."""
        if state["vlm"] is None:
            raise HTTPException(503, "VLM not configured; set SAFERESCUE_VLM_URL")
        try:
            obs = B().capture()
        except BridgeError as e:
            raise HTTPException(503, str(e)) from e
        dest = DestinationResolution(status="resolved", entity=target, location="", inspection_point="")
        prompt = build_nav_prompt(f"Inspect {target}", dest, [], [], 1, 1)
        try:
            resp = state["vlm"].infer(SYSTEM_PROMPT, prompt, obs.image_b64)
        except VLMError as e:
            raise HTTPException(502, str(e)) from e
        out: dict[str, Any] = {"raw_vlm": resp.text, "latency_s": resp.latency_s, "zones_before": obs.zones}
        try:
            decision = parse_decision(resp.text)
        except VLMError as e:
            out["parse_error"] = str(e)
            return out
        vr = validate_decision(decision, SafetyContext(), s)
        out["decision"] = decision.model_dump(mode="json")
        out["validation"] = vr.model_dump(mode="json")
        if execute and vr.ok and vr.command.action != Action.STOP:
            out["result"] = B().move(vr.command).model_dump()
        return out

    @app.post("/debug/inspect")
    def debug_inspect(entity: str = "first_aid_station"):
        """Run only the inspection step on the current Unity frame (no movement)."""
        if state["vlm"] is None:
            raise HTTPException(503, "VLM not configured; set SAFERESCUE_VLM_URL")
        checklist, ref = checklist_for(entity, state["docs"])
        if not checklist:
            raise HTTPException(404, f"no active inspection checklist for '{entity}'")
        try:
            obs = B().capture()
        except BridgeError as e:
            raise HTTPException(503, str(e)) from e
        dest = DestinationResolution(status="resolved", entity=entity, location="", inspection_point="")
        prompt = build_inspection_prompt(f"Inspect the {entity.replace('_', ' ')}", dest, checklist,
                                         guidance=checklist_guidance_for(entity, state["docs"]))
        try:
            resp = state["vlm"].infer(INSPECTION_SYSTEM_PROMPT, prompt, obs.image_b64, s.inspection_max_new_tokens)
        except VLMError as e:
            raise HTTPException(502, str(e)) from e
        out: dict[str, Any] = {"raw_vlm": resp.text, "latency_s": resp.latency_s, "zones": obs.zones,
                               "checklist_source": ref.cite() if ref else ""}
        try:
            out["inspection"] = parse_inspection(resp.text, checklist).model_dump()
        except VLMError as e:
            out["parse_error"] = str(e)
        return out

    # ------------------------------------------------------------------ operator console
    @app.get("/", response_class=HTMLResponse)
    def console():
        return (Path(__file__).parent / "console.html").read_text(encoding="utf-8")

    return app


app = create_app()
