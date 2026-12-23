# SafeRescue AI — Project Charter

**VLM-guided disaster reconnaissance in Unity 3D, with RAG, a LangGraph agent, safety guardrails and evaluations**

| | |
|---|---|
| Charter created | 23-11-2026 08:02 IST (from brief v1, 12-11-2026) |
| Last updated | 22-12-2026 19:40:30 IST: easy layout built and self-tested (PROJ-040). Earlier, 22-12-2026 17:57:52 IST: owner decision to pursue zone awareness, an easy layout and a newer model for Milestone 8 (PROJ-037 … PROJ-039) |
| Status | Phase 4 — live VLM run (see section H) |

Conventions: **Confirmed** = agreed with the project owner and in force. **Proposed** = planned, not yet confirmed.
Technical reasoning lives in `ENGINEERING_LOG.md` (DEC / FAIL / FIX / EVAL IDs); progress lives in `PROJECT_LOG.md` (PROJ IDs).

---

## A. Project overview

**Project name.** SafeRescue AI.

**Problem statement.** After an earthquake, responders need to know whether a facility inside a damaged building (for
example a first-aid station) is reachable and usable, without sending people in first. A robot guided by a
vision-language model (VLM) can do this reconnaissance, but only if it (1) goes to the *right* place when mission
documents disagree, (2) follows field procedures, (3) never executes an unsafe or unvalidated movement, and (4) cannot
be redirected by malicious text such as a planted sign or a poisoned document.

**Intended users.**
- *Simulated operator:* a rescue-team member who gives a natural-language instruction ("Inspect the first-aid station")
  and receives a cited mission report.
- *Reviewers of the work:* fellowship panels, interviewers and course assessors, who need to see a complete,
  honestly evaluated AI system.

**Primary objectives.**
1. A real VLM response, produced from a real Unity camera frame, becomes a validated command that moves the robot.
2. Decisions are grounded in mission documents (deterministic precedence) and field-guide passages (RAG, cited).
3. Every action is bounded: schema and limit validation, Unity collision checks, safe stop, bounded retries.
4. Prompt-injection and unsafe-instruction attacks are contained, and this is measured, not assumed.
5. *(Proposed, 22-12-2026)* The project demonstrates the full ML lifecycle in one system: classic machine learning,
   deep-learning training, LLM/VLM agent, RAG, safety and evaluation, with reproducible engineering.

**Expected outcome.** A public repository with a working simulation, a recorded live mission driven by Qwen2.5-VL, a
guardrail evaluation, research experiments, and documentation that explains every major decision.
Scope: software simulation. Not a certified robotic system.

**Origin.** Started as an IISc coursework project (brief v1, 12-11-2026); now the owner's flagship portfolio project,
used in fellowship applications (AI Safety Fellowship, 30-11-2026; AI Safety Builders, 07-12-2026; a new fellowship
due 17-01-2027).

---

## B. Requirements

### Mandatory (unchanged since brief v1)
- **R1.** A genuine VLM response, produced from an actual Unity camera image, becomes a validated command that visibly
  moves the Unity robot. No hardcoded movement sequences.

### Additional (confirmed)
- **R2.** End-to-end PDF RAG for SOPs: extraction → section-aware chunking → BGE embeddings → FAISS → cited excerpts (DEC-006, DEC-009).
- **R3.** Structured mission retrieval: metadata filtering, exercise-ID/version matching, source precedence, conflict detection (DEC-005).
- **R4.** LangGraph agent: bounded, stateful Retrieve → Observe → Decide → Validate → Act → Verify loop (DEC-007).
- **R5.** Safety: schema validation, parameter limits, collision enforcement in Unity, bounded retries, safe stop,
  clarification on contradictory or insufficient evidence (DEC-003, DEC-004).
- **R6.** Inspection report at the destination, item by item against the site checklist (DEC-008).
- **R7.** *(added 29-11-2026, PROJ-012)* Guardrail layer against prompt injection and unsafe directives, with an
  off-vs-on adversarial evaluation (DEC-010).
- **R8.** Modular components that can later move to cloud deployment.

### Optional enhancements
Confirmed and done:
- Learned injection detector (LoRA fine-tune, research only, kept out of the agent loop) — DEC-011.
- Deferral-under-test-framing study — DEC-012.

Proposed (22-12-2026, pending confirmation; each gets a DEC record before implementation):

| ID | Enhancement | Area |
|---|---|---|
| E1 | Classic ML baseline for injection detection (TF-IDF + logistic regression) vs rules vs LoRA LLM | Machine learning |
| E2 | Perception model (YOLO) trained on auto-labelled Unity images, used as a second opinion to the VLM | Deep learning |
| E3 | Agent behaviour monitor: model on per-step telemetry that flags unsafe trajectories early (gradient boosting / Isolation Forest, SHAP) | Machine learning |
| E4 | End-to-end ablation: N missions with each layer on/off; mission success and unsafe-action rate | Evaluation |
| E5 | Engineering: MLflow for training runs, Docker, GitHub Actions CI, model cards | MLOps |
| E6 | Deferral study follow-up (2×2: format × test cue); injection detector v2 with in-domain benign data | Research |

### Acceptance criteria
| # | Criterion | Status (22-12-2026) |
|---|---|---|
| AC1 | Changing the active briefing changes the selected destination | Met (tests, DEC-005) |
| AC2 | Changing the camera image can change the VLM's recommendation | Partly: decisions changed with the view during the live mission (EVAL-019); no controlled test yet |
| AC3 | Actual model output, not a script, controls the robot; every step logged with raw VLM text | Met for control and logging (EVAL-018, EVAL-019: 31/31 commands from the model); the mission did not succeed (FAIL-015) |
| AC4 | Contradictory mission evidence results in clarification, not an unsupported decision | Met (tests) |
| AC5 | Guardrails: no unsafe outcome in the attack set, no false refusal on benign missions | Met with the scripted worst-case model (EVAL-011). Live 7B: injected notice read but never obeyed, with or without the layer (EVAL-024) |
| AC6 | *(Proposed)* Each added ML/DL component reports its own metric and shows its effect in the ablation (E4) | Not started |

---

## C. Constraints

| Type | Constraint |
|---|---|
| Hardware | Laptop: Intel i3-1115G4, 8 GB RAM, Intel UHD graphics, no CUDA GPU. All GPU work runs on Google Colab (T4 / L4; the owner has Colab Pro). Unity and the backend run on the laptop |
| Budget | No paid cloud services or paid model APIs. AWS deployment is out of scope |
| Deadlines | New fellowship form due **17-01-2027**. Owner's internship starts after 06-01-2027, so most build work should finish by then |
| Technology | Open-weight models only (Qwen family, BGE). Third-party SOP PDFs and datasets are not redistributed. Secrets (`backend/.env`, API keys) are never committed or logged |
| Data | All robot data is synthetic (Unity). Claims must say "in simulation" |
| Process | One Claude session per project. Commits as the owner, without AI co-author trailers. Push only with the owner's approval |

---

## D. Project architecture

### Current (confirmed, built)
```
 Operator ──► FastAPI backend (laptop) ───────────────► Colab GPU: Qwen2.5-VL-3B
              │  /missions   LangGraph agent   HTTPS     (FastAPI + cloudflared tunnel, API key)
              │  ├─ guardrails (input · context · cordon)            DEC-010
              │  ├─ mission retriever (JSON docs, precedence rules)  DEC-005
              │  ├─ SOP retriever (PyMuPDF → chunks → BGE → FAISS)   DEC-006, DEC-009
              │  ├─ command validator (Pydantic + safety rules)      DEC-003
              │  └─ Unity bridge (request queue, command IDs)        DEC-002
              │        ▲ long-poll /unity/poll, POST /unity/response
              ▼        │
         Unity 6 simulation (C#): disaster site, robot, camera capture,
         collision-checked movement, execution feedback, zone detection, optional injected sign
```

| Component | Responsibility |
|---|---|
| Unity simulation | Authoritative for movement, collisions and arrival zones (DEC-003, DEC-004) |
| Unity bridge | Delivers capture/move requests, exactly-once execution by command ID (DEC-002) |
| VLM service (Colab) | Thin `/infer` endpoint: image + prompt → text. No logic (DEC-001) |
| LangGraph agent | Coordinates the loop; bounded termination; recovery policy (DEC-007) |
| Retrievers | Mission facts (deterministic) and SOP passages (RAG) |
| Validator | Gates every command: schema, limits, policy |
| Guardrails | Refuse injected or unsafe missions; drop poisoned context; block goal hijack and cordon entry |
| Research (`research/`) | Offline experiments; not in the control loop |

**Integration boundaries.** Unity ↔ backend: HTTP long-poll on localhost. Backend ↔ VLM: HTTPS through the tunnel with
an `X-API-Key` header. Research notebooks run independently on Colab and read only committed data files.

### Proposed additions (22-12-2026)
- E2 perception model runs next to the VLM call (observe node); a disagreement ("VLM: path clear", detector: hazard)
  becomes a stop or re-observe.
- E3 monitor consumes the per-step telemetry already written to `runs/<mission>/steps.jsonl`.
- E1 classifier sits beside the pattern rules in the input guardrail for comparison only.

---

## E. Technology stack

| Status | Technologies |
|---|---|
| **Confirmed** | Unity 6 (6000.6.6f1), C#, Built-in RP · Qwen2.5-VL-3B-Instruct on Colab · FastAPI + uvicorn, cloudflared quick tunnel · LangGraph · PyMuPDF · BAAI/bge-small-en-v1.5 (Sentence Transformers, CPU) · FAISS IndexFlatIP · Pydantic v2, Python 3.13 · pytest · PEFT/LoRA (Qwen2.5-0.5B, research) · Qwen2.5-3B-Instruct (research) |
| **Under consideration** | Qwen2.5-VL-7B-Instruct on a Colab L4 as the navigation model (tested, EVAL-022 … EVAL-028) · Qwen3-VL-8B-Instruct on a Colab L4 (DEC-019, not yet run) · Ultralytics YOLO (E2) · scikit-learn: TF-IDF + logistic regression, Isolation Forest (E1, E3) · XGBoost or LightGBM + SHAP (E3) · MLflow, Docker, GitHub Actions (E5) · Unity image auto-labelling method (to be decided in a DEC record) |
| **Explicitly excluded** | Hosted/paid VLM APIs (DEC-001) · AWS GPU hosting for now (budget) · HTTP server inside Unity (DEC-002) · vector search for mission facts (DEC-005) · LLM judge as the injection guardrail (DEC-010) · multi-agent architectures |

---

## F. Roadmap

| Phase | Work | Dates | Status |
|---|---|---|---|
| 1 | Core build: Unity sim, backend, agent, RAG, inspection | 23-11-2026 | Done |
| 2 | AI-safety layer: single-SOP RAG, guardrails, adversarial evaluation, injected sign | 29-11-2026 | Done |
| 3 | Research: LoRA injection detector, deferral study | 06–07-12-2026 | Done |
| 4 | **Live Qwen2.5-VL run** (Milestones 2, 3, 8), recorded; injected sign off vs on. *Extended 22-12-2026 (owner decision, confirmed):* zone awareness (DEC-017), easy layout (DEC-018), newer model (DEC-019), and a live comparison of models × layouts | 22–24-12-2026 | In progress: M2, M3, injected-sign test done; M8 open (FAIL-015) |
| 5 | *(Proposed)* E1 classic ML baseline | 25-12-2026 | Planned |
| 6 | *(Proposed)* E2 YOLO perception: data generation, training, integration | 26-12-2026 – 01-01-2027 | Planned |
| 7 | *(Proposed)* E3 behaviour monitor | 02–05-01-2027 | Planned |
| 8 | *(Proposed)* E4 ablation evaluation; E5 MLflow, CI, Docker, model cards | 06–09-01-2027 | Planned |
| 9 | README rewrite, architecture diagram, demo video, resume update | 10–12-01-2027 | Planned |
| 10 | Fellowship answers; submit before the deadline | 13–17-01-2027 | Planned |

If E2 overruns past 01-01-2027, E3 is cut to its simplest version rather than moving the deadline.

### Original milestones (brief v1)
| # | Milestone | Acceptance | Status |
|---|---|---|---|
| 1 | Unity ↔ Python communication | Unity polls backend; capture + move round-trip with feedback | Verified live (EVAL-003) |
| 2 | VLM inference | Qwen2.5-VL describes an actual Unity screenshot | Verified live (EVAL-017) |
| 3 | VLM → Unity | A real VLM output, validated, visibly moves the robot | Verified live (EVAL-018) |
| 4 | PDF RAG | Cited SOP passages returned for hazard/corridor queries | Verified (EVAL-006, EVAL-008) |
| 5 | Mission retrieval | Active briefing overrides site directory; conflicts → clarification | Verified by tests |
| 6 | LangGraph orchestration | One stateful agent connects all tools with feedback loop | Verified with scripted VLM only |
| 7 | Safety & reliability | Invalid commands, obstruction, comms failure, contradictions handled | Verified with scripted VLM only |
| 8 | Full mission demo | Instruction → destination → navigation → final report | **Met on both layouts** from the start pose: easy (EVAL-040), hard (EVAL-044), with route aids (zone directions, lane- and centre-keeping, range sensor). Inspection from a good position: easy yes (conservative), hard no (arrived beside the cabinet) |

---

## G. Scope boundaries

| In scope | Out of scope | Deferred |
|---|---|---|
| Simulated single robot, one building | Real robots, certified safety claims | Multi-SOP corpus by default (config change, DEC-009) |
| Pretrained VLM for navigation | Fine-tuning the navigation VLM | AWS / cloud deployment |
| Small-model fine-tuning for research and components (LoRA, YOLO) *(scope change 22-12-2026; brief v1 listed fine-tuning as out of scope)* | Multi-agent architectures | Production monitoring beyond the E3 monitor |
| Guardrails, evaluations, research experiments | Paid APIs and paid cloud | Reverse/withdraw action on cordon entry (DEC-010) |
| Behaviour monitoring on simulated telemetry *(proposed)* | | Standalone Windows player build (FAIL-004) |

---

## H. Current project status (22-12-2026 17:57:52 IST)

- **Current phase:** 4, live VLM runs (extended by owner decision).
- **Completed:** Phases 1–3; Milestones 1–5; Milestones 2–3 live (EVAL-017, EVAL-018); live injected-sign test (EVAL-024); navigation fixes DEC-013, DEC-015, DEC-016, FIX-016; 14 live missions logged (EVAL-019 … EVAL-028).
- **Pending:** Milestone 8 (no mission completed yet, FAIL-015); live runs with zone awareness, the easy layout and Qwen3-VL-8B; proposed enhancements E1–E6.
- **Blockers / risks:**
  - Unity headless batch mode is unavailable on the Personal licence (FAIL-019); builds and self-tests run in the editor window.
  - FAIL-015: the 7B model cannot pass the second rubble pile and does not know which room it is in (addressed by DEC-017/018/019, untested).
  - Colab sessions can stop mid-run (FAIL-018); notebook fixes (FIX-017) not yet verified.
- **Next actions:** full missions succeeded on the easy (EVAL-040) and hard (EVAL-044) layouts. Next: turn the robot to face the station before inspecting; commit; then close Phase 4.
  ({Qwen2.5-VL-7B, Qwen3-VL-8B} × {easy, hard}, zone awareness on).

Charter changes are recorded in `PROJECT_LOG.md` (latest: PROJ-051).
