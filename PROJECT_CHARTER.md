# SafeRescue AI — Project Charter

**VLM-Guided Autonomous Disaster Reconnaissance Using RAG, Agentic AI, and Unity 3D**

| | |
|---|---|
| Project type | Multimodal AI / Generative AI / Agentic AI / AI Engineering |
| Context | IISc coursework and resume portfolio project |
| Status | Under development |
| Charter created | 2026-11-23 08:02 IST (from brief v1, 12 Nov 2026) |

## 1. Purpose

A simulated rescue robot inspects an earthquake-damaged building in Unity 3D. An operator gives a
natural-language instruction ("Inspect the first-aid station"). The system:

1. resolves the destination from mission documents (with version/authority rules),
2. retrieves relevant SOP passages from real disaster-response PDFs (RAG, with citations),
3. sends the robot's camera frame to a pretrained VLM (Qwen2.5-VL-3B-Instruct),
4. validates the VLM's proposed movement and executes it in Unity,
5. reads Unity's execution feedback and decides to continue, recover, stop, or ask for clarification.

Scope: software simulation to demonstrate AI engineering. Not a certified robotic system.

## 2. Resume claims this project must substantiate

- Agent integrating **Qwen2.5-VL-3B** with **Unity 3D**, translating visual observations into
  **validated movement commands** via **FastAPI** with **closed-loop execution feedback**.
- **PDF-based RAG** pipeline (**PyMuPDF**, **BGE embeddings**, **FAISS**), with **LangGraph**
  orchestrating mission retrieval, source-grounded decisions, safety validation, and failure recovery.

## 3. Requirements

### Primary (professor's requirement)
- A genuine VLM response, produced from an actual Unity camera image, becomes a validated command
  that visibly moves the Unity robot. No hardcoded movement sequences.

### Additional
- End-to-end PDF RAG for SOPs: extraction → section-aware chunking → BGE embeddings → FAISS → cited excerpts.
- Structured mission retrieval: metadata filtering, exercise-ID/version matching, source precedence, conflict detection.
- LangGraph agent: bounded, stateful Retrieve → Observe → Decide → Validate → Act → Verify loop.
- Safety: schema validation, parameter limits, collision enforcement in Unity, bounded retries,
  safe stop on failure, clarification on contradictory/insufficient evidence.
- Modular components that can later move to cloud deployment / MLOps.

### Out of scope (deferred)
AWS-hosted inference, full MLOps, production monitoring, multi-agent architectures, fine-tuning.

## 4. Architecture

```
 Operator ──► FastAPI backend (laptop) ───────────────► Colab GPU: Qwen2.5-VL-3B
              │  /missions   LangGraph agent   HTTPS     (FastAPI + cloudflared tunnel)
              │  ├─ mission retriever (JSON docs, precedence rules)
              │  ├─ SOP retriever (PyMuPDF → chunks → BGE → FAISS)
              │  ├─ command validator (Pydantic + safety rules)
              │  └─ Unity bridge (request queue, command IDs)
              │        ▲ long-poll /unity/poll, POST /unity/response
              ▼        │
         Unity 6 simulation (C#): disaster site, robot, camera capture,
         collision-checked movement, execution feedback, zone detection
```

Responsibilities are separated: retrieval supplies knowledge, the VLM interprets images and proposes
actions, LangGraph coordinates, the validator gates, and **Unity is authoritative for movement and collisions**.

## 5. Technology stack

| Component | Technology |
|---|---|
| Simulation | Unity 6 (6000.6.6f1), C#, Built-in render pipeline |
| VLM | Qwen2.5-VL-3B-Instruct, fp16 on Google Colab GPU (T4) |
| VLM serving | FastAPI + uvicorn inside Colab, exposed via cloudflared quick tunnel, API-key protected |
| Agent | LangGraph |
| PDF processing | PyMuPDF |
| Embeddings | BAAI/bge-small-en-v1.5 via Sentence Transformers (CPU) |
| Vector index | FAISS (IndexFlatIP, cosine on normalized vectors) |
| Metadata | JSON / JSONL |
| Backend | FastAPI, Pydantic v2, Python 3.13 |
| Tests | pytest (mock Unity + mock VLM for CI-style tests) |

Developer machine: 8 GB RAM, Intel UHD graphics (no CUDA GPU), so the VLM runs on Colab only.

## 6. Milestones

| # | Milestone | Acceptance |
|---|---|---|
| 1 | Unity ↔ Python communication | Unity polls backend; capture + move round-trip with feedback |
| 2 | VLM inference | Qwen2.5-VL describes an actual Unity screenshot |
| 3 | VLM → Unity | A real VLM output, validated, visibly moves the robot |
| 4 | PDF RAG | Cited SOP passages returned for hazard/corridor queries |
| 5 | Mission retrieval | Active briefing overrides site directory; conflicts → clarification |
| 6 | LangGraph orchestration | One stateful agent connects all tools with feedback loop |
| 7 | Safety & reliability | Invalid commands, obstruction, comms failure, contradictions handled |
| 8 | Full mission demo | Instruction → destination → navigation → final report |

## 7. Acceptance tests (from brief)

- Changing the active briefing changes the selected destination.
- Changing the camera image can change the VLM's recommendation.
- Actual model output, not a script, controls the robot (every step logged with raw VLM text).
- Contradictory mission evidence results in clarification, not an unsupported decision.

## 8. Documentation

- `PROJECT_CHARTER.md` — this file.
- `PROJECT_LOG.md` — chronological progress (IST).
- `ENGINEERING_LOG.md` — decisions, alternatives, trade-offs, failures, evidence (IST).
