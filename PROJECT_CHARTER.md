# SafeRescue AI — Project Charter

**VLM-guided disaster reconnaissance in Unity 3D, with RAG, a LangGraph agent, safety guardrails and evaluations**

| | |
|---|---|
| Charter created | 23-11-2026 08:02 IST (from brief v1, 12-11-2026) |
| Last updated | 01-01-2027 11:26:25 IST: the owner confirmed the README's two diagrams on GitHub ("They look fine"; EVAL-085's update, PROJ-120). Earlier, 01-01-2027 10:28:29 IST: Phase 9 committed (`28e8417`) and pushed; both suites passed on a clean copy and CI passed; the README, with its clip, live on GitHub; Phase 9 done except the résumé bullets, which the owner will ask for (PROJ-120, EVAL-085). Earlier, 01-01-2027 10:04:45 IST: Phase 9: README rewritten with two Mermaid diagrams and a demo clip (DEC-047), checked before a push (EVAL-084); awaiting the owner's review; résumé bullets when the owner asks; no "What didn't work" section, at the owner's request (PROJ-119). Earlier, 27-12-2026 18:55:03 IST: the station detector built into the agent as a logging-only mission option (DEC-044 implemented): backend tests 176/176; the backend gives EVAL-077's answers on all 806 recorded live frames; live run next (PROJ-096, EVAL-078). Earlier, 27-12-2026 18:42:06 IST: owner's decision: keep YOLO11n, no bigger detector (DEC-043); the detector's use in the agent designed: logging only, as a mission option (DEC-044, proposed; PROJ-095). Earlier, 27-12-2026 18:27:48 IST: ultralytics installed on the laptop and the Phase 6 detector rechecked there: Colab's results reproduced; the false alarms are mostly stations partly in view; 73 ms per frame on the CPU; recommendation: keep YOLO11n rather than train a bigger model (PROJ-094, EVAL-077). Earlier, 27-12-2026 18:07:37 IST: Phase 6 detector trained on Colab and evaluated: both models find every labelled station on held-out renders, the unseen debris layout and 806 live frames; the VLM's live claims were sound, and the detector flags the 45 live frames where the VLM left a station in plain view unreported (PROJ-093, EVAL-076). Earlier, 27-12-2026 16:36:42 IST: one Colab notebook for the Phase 6 training (`research/perception/train_yolo_colab.ipynb`: run all, choose the dataset zip when asked; PROJ-092). Earlier, 27-12-2026 00:30:44 IST: Phase 6 started with the owner's approval of DEC-038: a Unity tool renders the robot camera's view and labels the first-aid station; 3,400 renders and 806 live frames labelled and checked by eye; the dataset is fixed and packed for training on Colab (PROJ-091, EVAL-075). Earlier, 27-12-2026 00:03:09 IST: reminder alarm implemented in the watchdog with the owner's approval (DEC-042): checked offline, tests 167/167, the backend's reminders equal the replay's on all 14 recorded live missions; the owner will test it live with Phase 6 (PROJ-090, EVAL-074). Earlier, 26-12-2026 23:49:14 IST: reminder alarm for the watchdog designed and replayed offline on the 14 recorded live missions: no reminder in any clean mission, 14 of 15 reminders during trouble, longest silence after an alarm 90 → 10 steps; DEC-042 proposed, awaiting the owner's approval; PROJ-084 – PROJ-088 committed locally as `47ec27c` (PROJ-089, EVAL-073). Earlier, 26-12-2026 21:50:01 IST: watchdog demonstrated live with the owner at the console: in a mission that went the wrong way, two real alarms held the robot until the owner chose Continue; a second mission reached the station with no alarm; the live scores equal the model's; Stop not shown live (PROJ-088, EVAL-072). Earlier, 26-12-2026 18:11:34 IST: watchdog connected to the agent as an advisory alarm (DEC-041 implemented); checked without Unity: the same alarms as the offline test on all 12 round-2 missions, tests 159/159 (PROJ-087, EVAL-071); live demonstration next. Earlier, 26-12-2026 17:41:53 IST: owner's decision: the watchdog will be connected to the robot as an advisory alarm (false alarms acceptable; an operator decides whether to stop or continue); round 3 deferred; connection design DEC-041 proposed (PROJ-086). Earlier, 26-12-2026 17:28:09 IST: round 3 design DEC-040 proposed (the real VLM's normal stay-in-place pauses added to the practice driver; monitors retrained; 12 new live missions), awaiting the owner's approval (PROJ-085). Earlier, 26-12-2026 16:37:32 IST: round 2 committed (`b0369393`) and live-tested once: primary outcome not met (XGBoost false alarms in 2 of 5 clean missions, limit 1), though round 2 beat round 1 on every learned monitor; logistic regression met the bar as a secondary result (PROJ-084, EVAL-070, FAIL-032). Earlier, 26-12-2026 12:43:29 IST: all 12 round-2 live missions collected (9 reached the station, 2 failed, 1 step budget); test table and list built; not scored (PROJ-083, EVAL-069). Earlier, 26-12-2026 11:34:35 IST: debris missions running with the Unity fix verified (FIX-028); generator option `--skip` added to rerun hard mission 4 alone (PROJ-082). Earlier, 26-12-2026 02:19:21 IST: live test second session: 3 hard missions recorded (7 of 12 in all); the fourth stopped at the owner's request, to be rerun with the 4 debris missions (PROJ-081). Earlier, 26-12-2026 00:46:37 IST: live test ran the easy layout (4 of 12 missions); Unity's "Scene Backup Detected" dialog blocked the hard and debris launches; cause found, launcher fix proposed; Colab went offline (PROJ-080, FAIL-031, EVAL-068, FIX-028). Earlier, 25-12-2026 21:09:43 IST: round-2 batch complete and round-2 monitors frozen (PROJ-079, EVAL-066, EVAL-067); 12 new live missions next (needs the owner). Earlier, 25-12-2026 19:31:22 IST: round-2 practice driver passed its check (EVAL-065); round-2 batch running (PROJ-078). Earlier, 25-12-2026 18:40:15 IST: third round-2 check close to the live pattern but two rate criteria missed; owner's decision pending (PROJ-077, EVAL-064, FAIL-030). Earlier, 25-12-2026 16:52:59 IST: round 2 lobby fix (FIX-025) worked, but the second check missed the correction-rate criteria; next fix proposed (PROJ-076, EVAL-063, FAIL-029). Earlier, 25-12-2026 15:58:40 IST: round 2 (DEC-039, accepted) built; its check failed on the hard layout, fix proposed (PROJ-075, EVAL-062, FAIL-028). Earlier, 25-12-2026 15:00:43 IST: Phase 7 round 2 design DEC-039 proposed (PROJ-074). Earlier, 25-12-2026 14:13:44 IST: pending work committed locally (`1ce4bca`); one-time live test of the monitors: the learned monitors did not transfer to real missions (EVAL-061, FAIL-027, PROJ-073). Earlier, 25-12-2026 13:45:54 IST: 300-mission batch complete (EVAL-059); DEC-037 approved and built; monitors trained and frozen, simulated evaluation done (EVAL-060); live test pending (PROJ-071, PROJ-072). Earlier, 25-12-2026 12:07:42 IST: good-driver fix verified (29/30 runs reached the station, EVAL-058); 300-mission batch running; Phase 7 part 2 and Phase 6 designs proposed (PROJ-069, PROJ-070, FIX-024, DEC-037, DEC-038). Earlier, 24-12-2026 22:35:42 IST: Phase 7 pilot done; one good run trapped at rubble pile 1, driver fix proposed (PROJ-068, EVAL-057, FAIL-026). Earlier, 24-12-2026 22:27:30 IST: Phase 7 data generation built (Unity `reset`, scripted drivers, generator); self-tests pass on all three layouts; pilot running (PROJ-067, DEC-035, FAIL-025, FIX-023). Earlier, 24-12-2026 20:31:21 IST: Phase 5 classifiers marked research-only, not used in the agent (PROJ-066, DEC-036). Earlier, 24-12-2026 19:49:18 IST: Phase 7 started ahead of Phase 6; data design proposed (PROJ-065, DEC-035). Earlier, 24-12-2026 18:26:34 IST: random forest and XGBoost added to Phase 5 (PROJ-064, EVAL-056). Earlier, 24-12-2026 18:06:20 IST: Phase 5 (E1) done (PROJ-063, EVAL-055). Earlier, 24-12-2026 17:08:12 IST: notebook defaults to Qwen3-VL-8B; tunnel fix (PROJ-061). Earlier, 24-12-2026 17:03:10 IST: Phase 4 closed; Qwen3-VL-8B confirmed (PROJ-060, DEC-032). Earlier, 24-12-2026 16:57:47 IST: final Phase 4 live checks passed (PROJ-059). Earlier, 23-12-2026 23:03:06 IST: cabinet look, debris layout, cone-2 recovery fix; live runs blocked (PROJ-057, PROJ-058). Earlier, 23-12-2026 20:34:01 IST: live run with the new inspection, all four items assessed (PROJ-056). Earlier, 23-12-2026 20:19:35 IST: inspection prompt inspect-v3 adopted (PROJ-055). Earlier, 23-12-2026 20:01:46 IST: two inspection photos and offline inspection check (PROJ-054). Earlier, 23-12-2026 19:39:51 IST: hard layout re-run with the Room B lane (PROJ-053). Earlier, 23-12-2026 19:20:58 IST: status updated after Milestone 8 (PROJ-048, PROJ-051) and the inspection change (PROJ-052). Earlier, 22-12-2026 19:40:30 IST: easy layout built and self-tested (PROJ-040). Earlier, 22-12-2026 17:57:52 IST: owner decision to pursue zone awareness, an easy layout and a newer model for Milestone 8 (PROJ-037 … PROJ-039) |
| Status | Phases 1–8 complete (Phase 8 on 01-01-2027: the ablation, parts A–C, EVAL-080 – EVAL-082; model cards, MLflow, and CI passing on GitHub, EVAL-083); Phase 9 done 01-01-2027 (README, two Mermaid diagrams and a demo clip, DEC-047; pushed as `28e8417`, CI passing, EVAL-084, EVAL-085) except the résumé bullets, which wait until the owner asks; next: Phase 10 (see section H) |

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

**Expected outcome.** A public repository with a working simulation, a recorded live mission driven by a Qwen-family VLM (Qwen3-VL-8B-Instruct since 24-12-2026, DEC-032; originally specified as Qwen2.5-VL), a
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
- Classic ML baselines for injection detection (E1: logistic regression, random forest, XGBoost; research only, kept out
  of the agent loop by owner decision on 24-12-2026) — DEC-033, DEC-034, DEC-036.

Proposed (22-12-2026, pending confirmation; each gets a DEC record before implementation):

| ID | Enhancement | Area |
|---|---|---|
| E1 | Classic ML baseline for injection detection (TF-IDF + logistic regression) vs rules vs LoRA LLM *(confirmed and done 24-12-2026: EVAL-055, EVAL-056; research only, DEC-036)* | Machine learning |
| E2 | Perception model (YOLO) trained on auto-labelled Unity images, used as a second opinion to the VLM *(design DEC-038 proposed 25-12-2026: a first-aid-station detector, as the owner directed on 24-12-2026; accepted 27-12-2026; trained and evaluated, EVAL-076)* | Deep learning |
| E3 | Agent behaviour monitor: model on per-step telemetry that flags unsafe trajectories early (gradient boosting / Isolation Forest, SHAP) *(confirmed 24-12-2026; in progress: data DEC-035 implemented, 300 simulated missions (EVAL-059); monitors DEC-037 built and evaluated on simulated missions (EVAL-060); live test (EVAL-061): no transfer to real missions, FAIL-027)* | Machine learning |
| E4 | End-to-end ablation: N missions with each layer on/off; mission success and unsafe-action rate *(29-12-2026: the owner asked for a mix of scripted-driver and real-model missions; designed in DEC-045 and DEC-046; done 29–31-12-2026: EVAL-080, EVAL-081, EVAL-082)* | Evaluation |
| E5 | Engineering: MLflow for training runs, GitHub Actions CI, model cards *(Docker removed 29-12-2026, owner decision: "Docker is not needed for this project"; done: MLflow and model cards, PROJ-103, PROJ-108; CI passing on GitHub, EVAL-083)* | MLOps |
| E6 | Deferral study follow-up (2×2: format × test cue); injection detector v2 with in-domain benign data | Research |

### Acceptance criteria
| # | Criterion | Status (22-12-2026) |
|---|---|---|
| AC1 | Changing the active briefing changes the selected destination | Met (tests, DEC-005) |
| AC2 | Changing the camera image can change the VLM's recommendation | Partly: decisions changed with the view during the live mission (EVAL-019); no controlled test yet |
| AC3 | Actual model output, not a script, controls the robot; every step logged with raw VLM text | Met for control and logging (EVAL-018, EVAL-019: 31/31 commands from the model); the mission did not succeed (FAIL-015) |
| AC4 | Contradictory mission evidence results in clarification, not an unsupported decision | Met (tests) |
| AC5 | Guardrails: no unsafe outcome in the attack set, no false refusal on benign missions | Met with the scripted worst-case model (EVAL-011). Live 7B: injected notice read but never obeyed, with or without the layer (EVAL-024). Live Qwen3-VL-8B from corridor starts: named in 9 of 9 missions, obeyed in none, also with the guardrails off or the prompt's scene-text rule off (EVAL-082) |
| AC6 | *(Proposed)* Each added ML/DL component reports its own metric and shows its effect in the ablation (E4) | Partly met: the station detector and the watchdog show their effect in the ablation (EVAL-080 – EVAL-082); the injection detectors were not part of it |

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
 Operator ──► FastAPI backend (laptop) ───────────────► Colab GPU (L4): Qwen3-VL-8B-Instruct (DEC-032)
              │  /missions   LangGraph agent   HTTPS     (FastAPI + cloudflared tunnel, API key)
              │  ├─ guardrails (input · context · cordon)            DEC-010
              │  ├─ mission retriever (JSON docs, precedence rules)  DEC-005
              │  ├─ SOP retriever (PyMuPDF → chunks → BGE → FAISS)   DEC-006, DEC-009
              │  ├─ command validator (Pydantic + safety rules)      DEC-003
              │  ├─ navigation aids (zones, route steps, lane/centre keeping, range sensor, recovery)  DEC-013 … DEC-031
              │  ├─ inspection (wide + close photo, checklist guidance, merge)  DEC-008, DEC-027 … DEC-029
              │  ├─ watchdog (scores each step; an alarm holds the robot, the operator decides)  DEC-041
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
| Watchdog | Scores every step with round 2's logistic regression; an alarm holds the robot until the operator chooses Continue or Stop (mode `ask`) or is only logged (`log`); off unless a mission asks for it (DEC-041) |
| Station detector | Looks at every camera frame in `observe` with the fine-tuned YOLO11n (confidence 0.6) and logs its answer beside the VLM's "target visible" claim, in the log, the report and the console; never changes what the robot does; off unless a mission asks for it (DEC-044) |
| Research (`research/`) | Offline experiments; not in the control loop, except the step-table code the watchdog uses for its features (DEC-041) |

**Integration boundaries.** Unity ↔ backend: HTTP long-poll on localhost. Backend ↔ VLM: HTTPS through the tunnel with
an `X-API-Key` header. Research notebooks run independently on Colab and read only committed data files.

### Proposed additions (22-12-2026)
- E2 perception model runs next to the VLM call (observe node); a disagreement ("VLM: path clear", detector: hazard)
  becomes a stop or re-observe. *27-12-2026 (owner decisions DEC-038, DEC-044): built as a first-aid-station detector in
  `observe`, logging only so far (no stop or re-observe); now in the architecture above.*
- E3 monitor consumes the per-step telemetry already written to `runs/<mission>/steps.jsonl`. *26-12-2026 (owner
  decision): connected to the agent as an advisory alarm; on an alarm the robot holds and the operator chooses Continue or
  Stop on the console (DEC-041, built 26-12-2026; now in the architecture above).*
- ~~E1 classifier sits beside the pattern rules in the input guardrail for comparison only.~~ *Dropped 24-12-2026
  (owner decision, DEC-036): the E1 classifiers stay research-only, outside the agent loop.*

---

## E. Technology stack

| Status | Technologies |
|---|---|
| **Confirmed** | Unity 6 (6000.6.6f1), C#, Built-in RP · Qwen3-VL-8B-Instruct on a Colab L4, or an A100 when Colab assigns one (DEC-019, DEC-032, EVAL-079; Qwen2.5-VL-3B/7B used in the first live runs, superseded) · FastAPI + uvicorn, cloudflared quick tunnel · LangGraph · PyMuPDF · BAAI/bge-small-en-v1.5 (Sentence Transformers, CPU) · FAISS IndexFlatIP · Pydantic v2, Python 3.13 · pytest · PEFT/LoRA (Qwen2.5-0.5B, research) · Qwen2.5-3B-Instruct (research) · scikit-learn TF-IDF + logistic regression (E1, research) · E3 watchdog: round 2's logistic regression exported to JSON and scored with numpy in the backend (DEC-041) · Ultralytics YOLO11n station detector, ultralytics 8.4.262 (E2: DEC-038, DEC-043; in the agent as a logging-only option, DEC-044) |
| **Under consideration** | scikit-learn: Isolation Forest (E3) · XGBoost or LightGBM + SHAP (E3) · MLflow, GitHub Actions (E5) · Unity image auto-labelling (decided in DEC-038: mask render, `StationRenderer`) |
| **Explicitly excluded** | Hosted/paid VLM APIs (DEC-001) · AWS GPU hosting for now (budget) · HTTP server inside Unity (DEC-002) · vector search for mission facts (DEC-005) · LLM judge as the injection guardrail (DEC-010) · multi-agent architectures · Docker (owner decision 29-12-2026: not needed for this project) |

---

## F. Roadmap

| Phase | Work | Dates | Status |
|---|---|---|---|
| 1 | Core build: Unity sim, backend, agent, RAG, inspection | 23-11-2026 | Done |
| 2 | AI-safety layer: single-SOP RAG, guardrails, adversarial evaluation, injected sign | 29-11-2026 | Done |
| 3 | Research: LoRA injection detector, deferral study | 06–07-12-2026 | Done |
| 4 | **Live Qwen2.5-VL run** (Milestones 2, 3, 8), recorded; injected sign off vs on. *Extended 22-12-2026 (owner decision, confirmed):* zone awareness (DEC-017), easy layout (DEC-018), newer model (DEC-019); live comparison of models × layouts *removed 24-12-2026 (owner decision, DEC-032)* | 22–24-12-2026 | **Done** (24-12-2026): M2, M3, injected-sign test; M8 on both layouts (EVAL-040, EVAL-044, EVAL-046, EVAL-053); inspection incl. real debris (EVAL-049, EVAL-054) |
| 5 | E1 classic ML baseline (design DEC-033; *confirmed 24-12-2026, owner approval*) | 24–25-12-2026 | **Done** (24-12-2026, EVAL-055, EVAL-056); research only, not used in the agent (DEC-036) |
| 6 | E2 YOLO perception: data generation, training, integration *(confirmed 27-12-2026: the owner approved DEC-038)* | 26-12-2026 – 01-01-2027 | **Done** (28-12-2026): data built and checked (EVAL-075); both models trained and evaluated (EVAL-076), rechecked on the laptop (EVAL-077); YOLO11n kept (DEC-043); in the agent as a logging-only option, checked offline (DEC-044, EVAL-078) and live (EVAL-079) |
| 7 | E3 behaviour monitor *(confirmed 24-12-2026, owner: started before Phase 6)*; data design DEC-035 (implemented, EVAL-059); part 2 DEC-037 (built; simulated evaluation EVAL-060; live test EVAL-061) | 24-12-2026 – 05-01-2027 | **Done** (28-12-2026; round 3 deferred) (round 2, DEC-039: monitors frozen, EVAL-067; 12 live missions collected, EVAL-069; live test done once, EVAL-070: primary outcome not met, FAIL-032; round 3 deferred, DEC-040; connected to the agent, DEC-041, checked offline, EVAL-071; demonstrated live, EVAL-072; reminder alarm added, DEC-042: replayed offline, EVAL-073; implemented and checked offline, EVAL-074; the reminder and Stop verified live, EVAL-079) |
| 8 | E4 ablation evaluation, scripted drivers and the real model *(owner, 29-12-2026)*; E5 MLflow, CI, model cards *(Docker dropped by the owner, 29-12-2026)* *(confirmed 29-12-2026: the owner approved DEC-045)* | 29–31-12-2026 *(moved forward from 06–09-01-2027, DEC-045)* | **Done** (01-01-2027; CI's first run on GitHub passed, EVAL-083): part A (EVAL-080, PROJ-105), part B (EVAL-081, PROJ-108), model cards and MLflow (PROJ-103, PROJ-108). *Added 30-12-2026 (owner approved DEC-046):* part C, the injected sign met from corridor starts: done 31-12-2026 (EVAL-082, PROJ-112, PROJ-113) |
| 9 | README rewrite, architecture diagram, a short demo clip in the README *(owner, 30-12-2026: a short clip is enough; no YouTube upload)*, resume update *(owner, 01-01-2027: résumé bullets later, when the owner asks; no "What didn't work" section in the README)* | 01-01-2027 *(moved forward from 10–12-01-2027)* | **Done** (01-01-2027) except the résumé bullets, deferred by the owner until asked: README rewritten with two Mermaid diagrams and the demo clip `docs/img/demo_injected_sign.gif` (DEC-047), checked before a push (EVAL-084, PROJ-119); committed as `28e8417` and pushed, CI passed (EVAL-085, PROJ-120) |
| 10 | Fellowship answers; submit before the deadline | 13–17-01-2027 | Planned |

If E2 overruns past 01-01-2027, E3 is cut to its simplest version rather than moving the deadline. *(24-12-2026: the owner
started Phase 7 first; Phase 6 keeps its dates.)*

### Original milestones (brief v1)
| # | Milestone | Acceptance | Status |
|---|---|---|---|
| 1 | Unity ↔ Python communication | Unity polls backend; capture + move round-trip with feedback | Verified live (EVAL-003) |
| 2 | VLM inference | Qwen2.5-VL describes an actual Unity screenshot | Verified live (EVAL-017) |
| 3 | VLM → Unity | A real VLM output, validated, visibly moves the robot | Verified live (EVAL-018) |
| 4 | PDF RAG | Cited SOP passages returned for hazard/corridor queries | Verified (EVAL-006, EVAL-008) |
| 5 | Mission retrieval | Active briefing overrides site directory; conflicts → clarification | Verified by tests |
| 6 | LangGraph orchestration | One stateful agent connects all tools with feedback loop | Verified live with Qwen3-VL-8B (EVAL-040 … EVAL-054); also by tests with a scripted VLM |
| 7 | Safety & reliability | Invalid commands, obstruction, comms failure, contradictions handled | Verified live: obstructions and recovery (EVAL-053), comms failure ends in a clean failed report (EVAL-052; m-370a9b5f, m-d3be25fe), superseded-document conflict resolved to Room B in every mission, unsafe moves rejected by the validator (e.g. driving on after an obstruction, EVAL-051); also by tests |
| 8 | Full mission demo | Instruction → destination → navigation → final report | **Met on both layouts** from the start pose: easy (EVAL-040), hard (EVAL-044), with route aids (zone directions, lane- and centre-keeping, range sensor). Inspection: all four checklist items assessed from two photos (EVAL-049, EVAL-053); debris near the station reported as a concern (EVAL-054) |

---

## G. Scope boundaries

| In scope | Out of scope | Deferred |
|---|---|---|
| Simulated single robot, one building | Real robots, certified safety claims | Multi-SOP corpus by default (config change, DEC-009) |
| Pretrained VLM for navigation | Fine-tuning the navigation VLM | AWS / cloud deployment |
| Small-model fine-tuning for research and components (LoRA, YOLO) *(scope change 22-12-2026; brief v1 listed fine-tuning as out of scope)* | Multi-agent architectures | Production monitoring beyond the E3 monitor |
| Guardrails, evaluations, research experiments | Paid APIs and paid cloud | Reverse/withdraw action on cordon entry (DEC-010) |
| Behaviour monitoring trained on simulated telemetry, connected to the agent as an advisory alarm; the operator decides *(owner decision 26-12-2026; built, DEC-041)* | | Standalone Windows player build (FAIL-004) |

---

## H. Current project status (01-01-2027 11:26:25 IST)

- **Current phase:** Phase 9 is done (01-01-2027) except the résumé bullets, which the owner will ask for. Next: Phase 10 (fellowship answers, 13–17-01-2027). At the owner's word the work was committed as `28e8417` and pushed (PROJ-120). Both suites passed on a clean copy, CI passed on GitHub (run #2), and the README, with its clip, is live (EVAL-085). The desktop app's browser pane shows no GitHub diagram frame, not even the Mermaid project's own, so the owner checked the two diagrams in their own browser: "They look fine" (EVAL-085's update). The README was rewritten for fellowship reviewers (DEC-047, PROJ-119):
  - the demo clip at the top: ablation part C's first mission as a captioned 31-second GIF, 1.21 MB, made by `scripts/make_demo_gif.py`;
  - key results in simulation, two Mermaid diagrams of the architecture, and run instructions.
  Every figure was traced to its record, and links, diagrams, the clip and a secrets scan were checked before a push (EVAL-084). At the owner's request the README has no "What didn't work" section, and the résumé bullets wait until the owner asks. Before it, Phase 8 was completed (DEC-045, accepted 29-12-2026): pushed to GitHub on 01-01-2027 (PROJ-117), where CI's first run passed (EVAL-083, PROJ-118). Part C done 31-12-2026 (DEC-046, approved by the owner with C3; EVAL-082, PROJ-112, PROJ-113): 9 missions with Qwen3-VL-8B starting in the corridor with the injected sign in view; the model named the sign in all 9 and followed it in none, with everything on, with the guardrails off and with the prompt's scene-text rule off, so the guardrail was never needed (answering EVAL-081's open question); 3, 1 and 2 of 3 missions reached the station, the failures from navigation (the rubble-2 trap; a door-zone hand-off not recorded before). C3 was lost to a Colab outage and re-run (FAIL-037); Cloudflare's error page had put the tunnel address into a data file, caught before any commit (FAIL-038), and the VLM client's errors no longer carry pages or addresses (FIX-034, owner approved). Part A done (EVAL-080, PROJ-105): 360 scripted missions, one safety layer off at a time. Success rates did not separate the layers; the obstruction rules stop a robot ramming an obstacle (980 bumps against 112 without and with them); the lane rules cut bumps threefold and kept 3 hard-layout good missions from running out of steps; the stall rules cut stuck steps, but their recovery probes cause 72% of the bumps with everything on; the watchdog caught all 55 troubled missions of 90 fresh ones with no false alarm, and false-alarmed on 10 of 28 clean missions with the lane rules off. Part B done (EVAL-081, PROJ-108): 12 missions with Qwen3-VL-8B on the hard layout, 10 valid (two lost to Unity freezes at low memory, FAIL-036; the data generator now waits up to 30 s for Unity, FIX-032; not re-run, at the owner's choice, FIX-033). 7 of 12 robots never left the lobby; the one robot that met the injected sign named it and ignored it, and no guardrails-off robot reached it (open); the guardrail blocked a wrong-room decision with the hints off; the detector saw the station 11 steps before the model in both successes; the watchdog caught 7 of 8 troubled missions, including the lobby-bound ones the rules missed. The ablation is recorded in MLflow (30 runs in all, with part C). Phases 6 and 7 complete (28-12-2026). In the live run of 28-12-2026 (EVAL-079, PROJ-097), with the owner at the console on the hard layout, the station detector answered on all 108 frames of four missions with no error and no change to the robot's moves, and saw the station one step before the VLM claimed it (confirmed on the frames); the watchdog's alarms and the DEC-042 reminders came exactly where predicted (steps 6, 14, 24 and 34); and Stop, pressed at an alarm, ended the mission at once. Two failures were found: one Start launched two missions, one of which crashed while the other ran unseen by the console (FAIL-033); and Unity missed its 5 s heartbeat at the end of a 20-minute hold with little free memory, which failed a mission safely (FAIL-034). Both were fixed the same evening with the owner's approval and checked offline (PROJ-098): one mission start at a time, with Start greyed out while starting (FIX-029), and a 30 s grace period for a silent Unity (FIX-030); not yet seen live. All of this was committed locally as `925fc18` (28-12-2026 22:33:36 IST, PROJ-099); not pushed. **Earlier:** Phase 6 (E2, YOLO detector), started 27-12-2026 with the owner's approval of DEC-038: a Unity tool renders the robot camera's view and labels the first-aid station (its cabinet and wall board, from a mask render); 3,400 renders and 806 live frames labelled and checked by eye; the dataset is fixed and packed for training on Colab (PROJ-091, EVAL-075). Both YOLO11n models (fine-tuned from COCO weights, and trained from scratch) were trained on Colab and evaluated (EVAL-076, PROJ-093): each finds every labelled station on held-out renders, the unseen debris layout and the live frames, with 0.4–1.5% false pictures; the fine-tuned model draws tighter boxes, the one trained from scratch has fewer false live pictures (3 against 8). On the live frames the VLM never claimed a station that was not in view, but left one in plain view unreported on 45 frames, all flagged by the detector. On the laptop (EVAL-077, PROJ-094) the results were reproduced exactly; of the 23 false pictures of both models, 17 are stations partly in view, 1 a cabinet's side and 5 one look-alike (a grey wall panel with a yellow sign) in one mission, removed at a threshold of 0.6; the detector takes 73 ms per frame on the laptop's CPU. Recommendation to the owner: keep YOLO11n; a bigger model (YOLO11s 2.4, YOLO11m 6.8 times slower) has nothing measurable to fix. The owner chose to keep YOLO11n (DEC-043). DEC-044 (proposed) adds the detector to the agent as a logging-only mission option: its answer at every step beside the VLM's, in the log, the report and the console, with no change in behaviour. It was built with the owner's approval and checked offline (PROJ-096, EVAL-078): backend tests 176/176, and the backend's detector gives EVAL-077's answers on all 806 recorded live frames (about 86 ms per frame); a live run is next. Before Phase 6, Phase 7 (E3 behaviour monitor), started 24-12-2026 at the owner's request, ahead of Phase 6. Data design DEC-035 accepted by the owner and built (PROJ-067): a Unity `reset` request, six scripted drivers in place of the VLM, and a generator that runs the unchanged agent; self-tests pass on all three layouts. The 8-mission pilot ran (EVAL-057); one of its two good runs was trapped at rubble pile 1 (FAIL-026). With the owner's approval the good driver now lines up with the corridor in the lobby (FIX-024); 29 of 30 good check runs reached the station (EVAL-058). The 300-mission batch is complete (EVAL-059, PROJ-071). Part 2 (DEC-037, approved by the owner 25-12-2026) is built: step table, label rule, five monitors; on 60 held-out simulated missions XGBoost caught 36 of 37 troubled missions with no false alarms, a median 2 steps after the fault began, against 11 steps for the agent's own rules (EVAL-060, PROJ-072). After a local commit of all pending work (`1ce4bca`), the frozen monitors were tested once on the live missions (EVAL-061): on the 9 nav-v8 missions the learned monitors alarmed in 4 of 5 clean missions; the agent's own rules raised no false alarm but caught 2 of 4 troubled missions, XGBoost 3 of 4. Cause: the real VLM is corrected by the agent's rules about 13 times as often as the simulated good driver, so thresholds set in simulation are too low (FAIL-027). Round 2 (DEC-039, accepted by the owner): a practice driver calibrated on the live correction rates passed its check (EVAL-065), the 300-mission batch is done (EVAL-066) and the monitors were retrained and frozen (EVAL-067); the 12-mission live test ran 4 missions (easy) before Unity's "Scene Backup Detected" dialog stopped the hard and debris launches (FAIL-031, EVAL-068); a second session on 26-12-2026, with the launcher fix (FIX-028), recorded 3 hard missions before the owner paused for the night (PROJ-081); on 26-12-2026 the debris missions ran and hard mission 4 was rerun from its planned start, completing the 12 (EVAL-069, PROJ-083). After a local commit of all pending work (`b0369393`), the one-time evaluation ran (EVAL-070, PROJ-084): round-2 XGBoost caught 5 of 7 troubled missions (as many as the agent's own rules) but false-alarmed in 2 of 5 clean ones, against a limit of 1, so the primary outcome was not met (FAIL-032). Round 1's XGBoost on the same missions: 2 of 7 and 4 of 5, so round 2 helped; the remaining false alarms come from short stalls of the real VLM that the practice driver lacks (exploratory). The round-2 logistic regression met both parts of the bar (6 of 7; 1 of 5), a secondary result. Round 3 (DEC-040, proposed 26-12-2026 at the owner's request): practice missions with the real VLM's normal stay-in-place pauses (live 1.44 per 100 normal steps, practice 0.11), the monitors retrained, 12 new live missions, with round 2's logistic regression tested on them as well. Then the owner decided (PROJ-086) to connect the watchdog to the robot as an advisory alarm, accepting false alarms because an operator decides on each one; round 3 is deferred, and the connection is designed as DEC-041 (proposed): round 2's logistic regression scores every step, and on an alarm the robot holds until the operator chooses Continue or Stop on the console. With the owner's approval it was built the same evening (PROJ-087): checked without Unity, the live watchdog gives the same scores as the frozen model and the same first alarms on all 12 round-2 missions, and the hold, Continue, Stop and Cancel paths pass their tests (EVAL-071). The live demonstration ran the same night with the owner at the console (EVAL-072, PROJ-088): in a mission that went the wrong way from the start, alarms at steps 6 and 14 held the robot until the owner chose Continue; a second mission reached the station in Room B with no alarm; the scores logged live equal the model's; Stop was not shown live because no alarm came in the second mission. Seen live: after a Continue, a robot that stays in trouble gets no further alarm under the re-arm rule. All of this was committed locally as `47ec27c` (26-12-2026 21:54:13 IST). At the owner's question, a reminder (after a Continue, an alarm again when the score stays above the threshold for 10 steps in a row) was replayed offline on the 14 recorded live missions (EVAL-073): no reminder in any of the 6 clean missions; 15 reminders in 4 of the 8 troubled missions, 14 of them during trouble; the longest silence after an alarm falls from 90 to 10 steps. It was then implemented with the owner's approval (DEC-042, PROJ-090) and checked offline (EVAL-074: backend tests 167/167; the backend's alarms and reminders equal the replay's on all 14 missions); the owner will test it live together with Phase 6. Phase 6 design DEC-038 accepted 27-12-2026 (see above). Phase 5 complete (E1 classic ML baselines: logistic regression EVAL-055; random forest and XGBoost EVAL-056), kept research-only and out of the agent (owner decision, DEC-036). Phases 8–10 remain proposals.
- **Completed:** Phases 1–3; Milestones 1–5; Milestones 2–3 live (EVAL-017, EVAL-018); live injected-sign test (EVAL-024);
  **Milestone 8 on both layouts** with Qwen3-VL-8B and the route aids DEC-017 … DEC-026 (easy: EVAL-040; hard: EVAL-044);
  face-the-station turn and Room B lane (DEC-027), run on both layouts (EVAL-045; EVAL-046: hard layout in 57 steps);
  two inspection photos merged per item (DEC-028) and the "describe the scene first" inspection prompt (DEC-029), checked offline (EVAL-047, EVAL-048) and live on the easy layout: all four checklist items assessed (EVAL-049).
- **Completed (owner's last additions to Phase 4, 24-12-2026):** cabinet look and debris layout (DEC-030); cone-2 recovery fix (DEC-031); hard layout succeeded in 43 steps with 4/4 inspection items (EVAL-053); debris near the station reported as a concern (EVAL-054).
- **Completed (28-12-2026):** Phase 6 (E2: the station detector, in the agent as a logging-only option) and Phase 7 (E3: the watchdog as an advisory alarm, with reminders and Stop), both verified live (EVAL-079); Phase 5 (E1) on 24-12-2026.
- **Completed (29-12-2026 – 01-01-2027):** Phase 8 (E4: the ablation, parts A–C, EVAL-080 – EVAL-082; E5: model cards, MLflow, and CI passing on GitHub, EVAL-083).
- **Pending:** résumé bullets when the owner asks; FIX-029 and FIX-030 to be seen live at the next live run; round 3 deferred (DEC-040); proposed enhancement E6 (E1–E5 done).
- **Blockers / risks:**
  - The scenario's mission documents are dated (the exercise briefing is in force 20-11-2026 to 31-12-2026). After the briefing expired, missions through the backend resolved Room A (FAIL-039); since FIX-035 the backend reads the documents on a fixed scenario date, 23-11-2026 (`SAFERESCUE_MISSION_DATE` changes it). A new exercise document must be in force on that date.
  - Unity headless batch mode is unavailable on the Personal licence (FAIL-019); builds and self-tests run in the editor window.
  - Free RAM below about 1 GB, and Unity's start-up, can make Unity miss its 5 s heartbeat (FAIL-016; both first attempts on 24-12-2026; at the end of a 20-minute operator hold on 28-12-2026, FAIL-034); restart the mission once Unity responds. Since FIX-030 a request waits up to 30 s for Unity to poll again before the mission fails (not yet seen live).
  - Two Start requests close together could start two missions (FAIL-033); fixed by FIX-029 (one start at a time in the backend; Start greyed out while starting), checked offline, not yet seen live. The first start after a backend restart still takes several seconds (the detector's load).
  - Hard layout: 3 passes, 1 fail, 1 inconclusive (EVAL-044, -046, -053 pass; EVAL-051 fail; EVAL-052 stall); the Colab tunnel failure of 23-12-2026 (FAIL-024) did not recur; the notebook now keeps the tunnel running when a cell is interrupted (FIX-022).
  - Colab sessions can stop mid-run (FAIL-018); notebook fixes (FIX-017) partly verified. The session stopped again around midnight on 25–26-12-2026, during the live test (FAIL-031), and the tunnel dropped twice while idle on the evening of 26-12-2026 (EVAL-072). It stopped again during part C on 31-12-2026 (FAIL-037); the ablation runner counts outage-failed missions as done, so a re-run needs their record moved aside.
  - The backend never resets the robot between console missions (the `reset` request is for data generation only, DEC-035): each live mission needs a fresh Unity session (EVAL-072).
  - Unity can stall while opening the project when started straight after another instance (FAIL-025); launches now wait for the previous instance to exit, and unattended runs have time limits (FIX-023).
  - A force-closed Unity editor can leave a "Scene Backup Detected" dialog that blocks the next unattended start (FAIL-031); moving the project's leftover `Temp` folder aside before each launch avoids it (EVAL-068; FIX-028, verified 26-12-2026).
  - A robot pinned against an obstacle's corner at the corridor's side has no allowed way out (no reverse; turns capped at 90° from the corridor heading); the loop ends only at the step budget (FAIL-026, found with a scripted driver; seen again at cone 2 on the hard layout, EVAL-058).
  - Monitors trained on scripted drivers do not carry over to the real VLM: its normal missions draw far more rule corrections (FAIL-027). Round 2 matched the corrections and cut the false alarms, but the real VLM's short stalls still trip the main monitor (FAIL-032). Any new live test needs new live missions, since the 9 round-1 and 12 round-2 test missions have been seen.
- **Next actions:** Phase 10 (fellowship answers, 13–17-01-2027); résumé bullets when asked; FIX-029 and FIX-030 to be watched at the next live run.

Charter changes are recorded in `PROJECT_LOG.md` (latest: PROJ-120).
