# SafeRescue AI

**VLM-guided autonomous disaster reconnaissance with RAG, LangGraph, and Unity 3D.**

An operator types *"Inspect the first-aid station"*. The agent works out from versioned mission documents that, during
exercise EX-2026-11, the station has moved from Room A to Room B. It retrieves cited passages from real
disaster-response SOP PDFs. It then drives a simulated robot through an earthquake-damaged building: each step, a Unity camera frame
goes to **Qwen2.5-VL-3B-Instruct**, whose proposed action is validated and executed in Unity, and Unity's execution feedback
shapes the next decision.

```
Operator ─► FastAPI + LangGraph agent (laptop) ── HTTPS ──► Qwen2.5-VL-3B (Colab GPU)
               │ mission docs (precedence rules)
               │ SOP RAG: PyMuPDF → chunks → BGE → FAISS
               │ validator (Pydantic + safety policy)
               ▼ long-poll bridge (command IDs, dedup)
            Unity 6: robot, camera, collision-checked moves, zones, feedback
```

See [PROJECT_CHARTER.md](PROJECT_CHARTER.md) for scope, [ENGINEERING_LOG.md](ENGINEERING_LOG.md) for design decisions
and trade-offs, and [PROJECT_LOG.md](PROJECT_LOG.md) for progress.

## Repository layout

| Path | What |
|---|---|
| `unity/SafeRescueSim/` | Unity 6 project. `Assets/SafeRescue/Scripts/Editor/SceneBuilder.cs` builds the scene from code |
| `backend/saferescue/` | FastAPI app, Unity bridge, LangGraph agent, validator, RAG |
| `backend/tests/` | pytest suite (mock robot + scripted VLM) |
| `colab/qwen_vl_server.ipynb` | Qwen2.5-VL-3B inference service for a Colab GPU |
| `data/missions/` | Site directories, exercise briefings, checklist (JSON with metadata) |
| `data/sop_pdfs/manifest.json` | SOP PDF sources (PDFs themselves are downloaded, not committed) |
| `scripts/` | Fetch PDFs, build/search the FAISS index |
| `runs/` | Per-mission evidence: frames, prompts, raw VLM output, commands, feedback |

## Setup

Requirements: Python 3.11+, Unity 6000.6.x, a Google account for Colab.

```powershell
cd backend
pip install -r requirements.txt
python -m pytest -q
```

### 1. SOP index (one-time)
```powershell
python scripts/fetch_sop_pdfs.py      # fema.gov files: download in a browser, see the script output
python scripts/build_sop_index.py
python scripts/search_sop.py "entering a damaged building, hazard identification"
```

### 2. VLM service
Open `colab/qwen_vl_server.ipynb` in Colab, select a T4 GPU, and choose Run all. Copy the two printed lines into `backend/.env`
(template: `backend/.env.example`).

### 3. Backend
```powershell
cd backend
python -m uvicorn saferescue.api:app --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000 for the operator console. `GET /health` shows Unity, VLM and index status.

### 4. Unity
Open `unity/SafeRescueSim` in Unity 6, open `Assets/Scenes/DisasterSite.unity`, and press Play. The HUD shows
`[connected]` once it reaches the backend. (Rebuild the scene any time: menu **SafeRescue → Build Disaster Site Scene**.)
Alternatively run the standalone build `unity/SafeRescueSim/Builds/SafeRescueSim.exe`.

Manual keys in Play mode: `W` forward 1 m, `A`/`D` turn 30°, `C` save camera frame, `V` toggle camera.

## Milestone checks

| Milestone | How to check |
|---|---|
| 1 Unity ↔ Python | `POST /debug/capture`, `GET /debug/last_frame`, `POST /debug/move {"action":"turn_left","angle_deg":30}` |
| 2 VLM on Unity frames | `GET /health/vlm`, then `POST /debug/vlm_step?execute=false` (returns raw model text) |
| 3 VLM → Unity | `POST /debug/vlm_step` (real frame → Qwen → validate → robot moves) |
| 4 PDF RAG | `scripts/search_sop.py "..."` |
| 5 Mission retrieval | `pytest tests/test_mission_docs.py`; console with exercise EX-2026-11 vs none vs EX-2026-12 |
| 6–8 Full mission | Console: "Inspect the first-aid station", exercise EX-2026-11. The report includes the VLM's checklist inspection |
| 8 Inspection only | Place the robot at a station (manual keys), then `POST /debug/inspect` |

Unity self-test (batch mode, no editor UI):
```powershell
& "C:\Program Files\Unity\Hub\Editor\6000.6.6f1\Editor\Unity.exe" -batchmode -quit -projectPath unity/SafeRescueSim -executeMethod SafeRescue.EditorTools.SceneBuilder.RunSelfTest -logFile logs/unity_selftest.log
```

## Notes

- Simulation only, not a certified robotic system.
- SOP sources: INSARAG Guidelines 2020 (a new edition takes effect 1 Jan 2027), FEMA P-2055 series, FEMA US&R Field
  Operations Guide, OSHA, NDMA India. They are cited with page and section in mission reports, and not redistributed here.
