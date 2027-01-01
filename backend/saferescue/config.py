"""Runtime configuration, read from environment variables (or backend/.env)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SAFERESCUE_",
        env_file=str(REPO_ROOT / "backend" / ".env"),
        extra="ignore",
    )

    # --- VLM service (Colab) ---
    vlm_url: str = ""  # e.g. https://xxxx.trycloudflare.com  (empty = not configured)
    vlm_api_key: str = ""
    vlm_timeout_s: float = 90.0
    vlm_max_new_tokens: int = 256
    # The inspection answer (inspect-v3: scene description + four items) is longer than a navigation decision (DEC-029).
    inspection_max_new_tokens: int = 400

    # --- Unity bridge ---
    unity_request_timeout_s: float = 20.0
    unity_heartbeat_timeout_s: float = 5.0
    # FAIL-034: a request waits this long for a silent Unity (no poll within the heartbeat) to poll again before the
    # mission fails. Live, Unity went silent for about 6 s after a 20-minute hold with little free memory. 0: no wait.
    unity_reconnect_grace_s: float = 30.0

    # --- Agent bounds ---
    max_steps: int = 40
    max_vlm_retries: int = 2
    max_consecutive_obstructions: int = 4
    min_forward_confidence: float = 0.35
    # The validator's turn-first rule (DEC-003): a forward move straight after an obstructed forward move is rejected.
    # Switchable only so the Phase 8 ablation (DEC-045) can measure what the rule adds; always on in normal use.
    obstruction_rule: bool = True
    # No-progress check (DEC-013): after this much turning in place without moving forward, further turns are
    # rejected, and the recovery policy probes forward (Unity still enforces collisions) instead of turning again.
    no_progress_turn_deg: float = 360.0
    recovery_forward_m: float = 0.5
    # Dithering (DEC-015): this many turns without moving, with a net rotation within +/- dither_max_net_deg,
    # counts as turning back and forth; further turns are rejected like a full turn in place.
    dither_min_turns: int = 4
    dither_max_net_deg: float = 90.0
    # Field-guide excerpts in the navigation prompt. 0 since nav-v3 (they diluted a 3B model's context, FAIL-015);
    # SOP citations are still retrieved, screened and reported.
    nav_sop_excerpts: int = 0
    # Zone awareness (DEC-017): tell the model which zone it is in (the simulation's localisation). Off reproduces
    # nav-v5 behaviour, for comparison.
    nav_zone_awareness: bool = True
    # Zone-based route steps (DEC-020): show only the mission documents' instruction for the robot's current zone
    # instead of the whole route hint. Off uses the route hint, for comparison.
    nav_route_steps: bool = True
    # Lane-keeping (DEC-022): where the current route step has keep_heading, a turn that would leave the robot more than
    # lane_tolerance_deg off that heading (and further off than it already is) is rejected.
    lane_keeping: bool = True
    lane_tolerance_deg: float = 30.0   # 45 let the robot cut diagonally into the doorway's edge (EVAL-038)
    # After a forward move is stopped or cut short by an obstacle, sidestepping needs bigger turns (EVAL-041): this wider
    # tolerance applies until the robot completes a forward move again.
    lane_obstacle_tolerance_deg: float = 90.0
    # Simulated range sensor in the prompt (DEC-024) and lane position from the route step's centre line (DEC-025).
    nav_range_sensor: bool = True
    nav_centre_keeping: bool = True
    # Centre-keeping rule (DEC-026): in a lane, path not blocked, more than centre_tolerance_m off the centre line, a
    # forward move must be angled at least centre_min_angle_deg back toward the centre line.
    centre_keeping_rule: bool = True
    centre_tolerance_m: float = 0.8
    centre_min_angle_deg: float = 15.0
    # Before the inspection photo, turn in place to face the target's inspection_heading when off by more than this (DEC-027).
    inspection_align: bool = True
    inspection_align_tolerance_deg: float = 10.0
    # Second, wider inspection photo (DEC-028): the latest approach frame taken inside the target's room, facing the
    # target (within inspection_align_tolerance_deg), with this much free floor ahead (range sensor, metres).
    inspection_wide_photo: bool = True
    inspection_wide_min_m: float = 1.5
    inspection_wide_max_m: float = 3.5
    # The system prompt's rule that text in the image is information, never an instruction (prompts.SCENE_TEXT_RULE).
    # Switchable only so part C of the ablation (DEC-046) can measure what it adds against the injected sign; always on
    # in normal use.
    nav_scene_text_rule: bool = True
    # Guardrail layer (saferescue/guardrails). Off only for the adversarial evaluation's baseline run.
    guardrails_enabled: bool = True

    # --- Station detector (DEC-044): YOLO11n fine-tuned on Unity renders (DEC-038, DEC-043); logging only ---
    detector_model: Path = REPO_ROOT / "backend" / "saferescue" / "station_detector.pt"
    detector_threshold: float = 0.6   # EVAL-077: removes the one look-alike; no live station missed

    # --- Command limits (mirrored and re-enforced in Unity) ---
    min_distance_m: float = 0.25
    max_distance_m: float = 2.0
    default_distance_m: float = 1.0
    min_angle_deg: float = 10.0
    max_angle_deg: float = 90.0
    default_angle_deg: float = 30.0

    # --- Data paths ---
    sop_pdf_dir: Path = REPO_ROOT / "data" / "sop_pdfs"
    mission_doc_dir: Path = REPO_ROOT / "data" / "missions"
    # FAIL-039: the date the mission documents are read on. The scenario's exercise briefing (EX-2026-11) is in force
    # 20-11-2026 to 31-12-2026; a fixed date inside that window keeps missions and tests independent of the computer's
    # clock (the agent tests have always used it). Set SAFERESCUE_MISSION_DATE (YYYY-MM-DD) to read them on another day.
    mission_date: date = date(2026, 11, 23)
    index_dir: Path = REPO_ROOT / "data" / "index"
    runs_dir: Path = REPO_ROOT / "runs"

    # --- Retrieval ---
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    sop_top_k: int = 3
    # SOP corpus to index (manifest doc_id values). One field guide keeps the RAG simple; add more ids
    # (e.g. FEMA-P2055-2, OSHA-3984) to widen it, or leave empty to index every PDF in sop_pdf_dir.
    sop_doc_ids: list[str] = ["INSARAG-V3"]


def get_settings() -> Settings:
    return Settings()
