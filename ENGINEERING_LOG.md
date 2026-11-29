# Engineering Log

Architecture decisions, alternatives, trade-offs, failures, and evidence. Timestamps in IST (UTC+05:30).

---

## ADR-001: VLM inference on Colab, everything else on the laptop
**2026-11-23 08:21 IST** · Status: accepted

**Context.** Dev laptop: Intel i3-1115G4, 8 GB RAM, Intel UHD graphics (no CUDA). Qwen2.5-VL-3B in fp16 needs about 7–8 GB of GPU memory.

| Option | Pros | Cons |
|---|---|---|
| **Colab T4 + thin FastAPI service + tunnel** (chosen) | Free GPU, real model, no laptop load | Session expiry, changing URL, network latency |
| Local CPU inference (4-bit / GGUF) | No network | 8 GB RAM is shared with Unity; tens of seconds per step |
| Hosted API (e.g. a cloud VLM endpoint) | Stable | Not the specified model, costs money |
| AWS GPU instance | Production-like | Out of scope (deferred), costs money |

**Decision.** Colab runs a *thin* service (`/infer`: image + prompt → text). Prompts, parsing and validation stay
in the repo, so they are versioned and unit-testable without a GPU, and the service could move to AWS unchanged.
The tunnel is a cloudflared quick tunnel (no account), protected by a per-session API key, because a public URL to a GPU must not be open.

**Validation.** `GET /health/vlm` from the backend. `/debug/vlm_step` sends one real Unity frame through the model.

---

## ADR-002: Unity polls the backend (Unity = HTTP client)
**2026-11-23 08:21 IST** · Status: accepted

**Options.** (a) HTTP server inside Unity (HttpListener). (b) WebSocket. (c) **Unity long-polls FastAPI** (chosen).

- (a) needs URL-ACL/firewall setup on Windows. Requests also arrive on a thread pool, and Unity scene APIs are main-thread only.
- (b) is the best for streaming, but it adds a dependency on both sides and gives no benefit at about 1 command per VLM call (seconds).
- (c) `UnityWebRequest` coroutines run on the main thread, need no extra packages, and keep the backend as the single hub
  that Unity, the agent and the operator UI all talk to.

**Design.** The agent calls `bridge.capture()` / `bridge.move(cmd)` synchronously. The bridge enqueues a request and blocks on a
per-request `Event`. Unity's `GET /unity/poll` (1 s long-poll) receives it and Unity executes it. Unity then sends `POST /unity/response`, which
sets the event. A heartbeat (time since last poll) detects a closed or paused simulation before a mission starts.

**Duplicate execution.** Every `MoveCommand` has a UUID `command_id`. Unity caches results by id (LRU 256) and
returns the cached result with `duplicate=true` if the same id is delivered twice (tested: `test_duplicate_command_id_executes_once`).

---

## ADR-003: Discrete action space with two independent validation layers
**2026-11-23 08:21 IST** · Status: accepted

The VLM chooses from `move_forward(distance_m)`, `turn_left/right(angle_deg)`, `stop`. Continuous velocity control
is not meaningful at roughly 2–5 s per VLM call. Discrete actions also make each step auditable.

1. **Python validator** (`safety.py`): Pydantic schema, then limits clamped (0.25–2.0 m, 10–90°, adjustments logged), then policy:
   - Forward moves with confidence < 0.35 are rejected. Turns are allowed, because rotating in place is safe and gathers evidence.
   - A forward move right after an *obstructed* forward move is rejected.
2. **Unity** (`RobotController.Plan`) re-enforces the same limits and capsule-casts the robot's body along the path.
   Results are `completed`, `limited` (stopped short of an obstacle or clamped), `obstructed`, or `rejected`.

The VLM can recommend; it cannot override Unity's collision constraints. Clamp vs reject: out-of-range numbers are
*clamped* (intent is clear, magnitude is unsafe). Unknown actions or low-confidence translations are *rejected* (intent unclear).

---

## ADR-004: Arrival verified by simulation zones, navigation by the VLM
**2026-11-23 08:21 IST** · Status: accepted

The agent needs a ground-truth "have we arrived?" signal, or it relies on the VLM's own claim. Unity reports the
trigger zones containing the robot (`room_b`, `ip_first_aid_b`, …), which is analogous to localisation on a real robot.
Zones are used **only for verification**. The robot never receives a path or a map: every movement comes from the VLM
(or from the logged recovery policy). A VLM `stop` outside the target zone is treated as *premature*. The model is told,
and two premature stops end the mission as `stopped`, not `succeeded`.

---

## ADR-005: Mission facts use deterministic metadata retrieval, not vector search
**2026-11-23 08:21 IST** · Status: accepted

"Where is the first-aid station?" has different answers in a superseded directory, the current directory, and
an exercise briefing, and the texts are nearly identical. Similarity search cannot tell which is authoritative.

**Rules.** Filter (status active, effective window, exercise ID global or matching), then rank (exercise_briefing >
mission_assignment > site_directory, then version), then decide (single location at top rank → resolved, recording overridden
facts; multiple → **conflict → operator clarification**). Tested in `test_mission_docs.py`: briefing override,
superseded ignored, expired briefing ignored, equal-authority conflict.

Objective parsing is a longest-alias match over the directory's bounded vocabulary. An LLM parser was rejected
for now: it adds latency and a failure mode, and gains nothing on a closed set of locations. It is an easy upgrade later.

---

## ADR-006: SOP RAG design
**2026-11-23 08:21 IST** · Status: accepted

- **Extraction: PyMuPDF** `get_text("dict")`, which gives font sizes and bold flags for heading detection. Running headers and footers are
  removed by repetition across pages.
- **Chunking: section-aware.** Paragraphs are grouped under the detected heading and split at about 1000 chars with a one-paragraph overlap. Chunks never
  cross a section, so every chunk has a meaningful `§ section` and page range for citations. Fixed-size chunking was
  rejected because it cuts procedures mid-step and loses the section label.
- **Embeddings: BAAI/bge-small-en-v1.5** (384-d, ~130 MB, CPU-fast). Queries use the BGE retrieval instruction prefix and
  vectors are L2-normalised. bge-base/large were rejected: they are 3–10× slower on an i3 for a small gain at this corpus size.
- **Index: FAISS IndexFlatIP** (exact cosine). IVF/HNSW pay off only at about 10^5+ vectors. The meta file records the embedding model,
  and the retriever refuses to query an index built with a different model.
- **Prompt use:** the top 2 SOP excerpts (truncated, with citations) go into the navigation prompt, and all citations go into the
  mission report. With a 3B VLM, long context dilutes the visual decision, so the SOP context is kept short on purpose.

**Corpus (verified 2026-11-23):** INSARAG Vol II Manual B and Vol III (2020), FEMA P-2055 and P-2055-2, US&R Field
Operations Guide (2003), OSHA 3984 and S&R fact sheet, NDMA Earthquake Guidelines (2007). The PDFs are not committed
(third-party documents). `data/sop_pdfs/manifest.json` and `scripts/fetch_sop_pdfs.py` reproduce the set.
Failure noted: fema.gov returns 403 to scripted clients (Akamai), so those two files are downloaded manually.

---

## ADR-007: Agent loop and termination guarantees (LangGraph)
**2026-11-23 08:21 IST** · Status: accepted

One `StateGraph`: understand → resolve → retrieve_sops → observe → decide → validate → act → verify → (observe | report).
Each node returns a `next` key, and conditional edges route on it, so the control flow is explicit and testable.

Termination is bounded by: the step budget (default 40), VLM call retries (2), parse/validation rejections (2), then the
**recovery policy** (a logged 45° turn, which cannot collide), 4 consecutive obstructions, 2 premature stops, operator cancel, and a
LangGraph `recursion_limit` as a backstop. On `failed`/`stopped` the report node sends a `stop` command (safe stop).

Feedback loop: each Unity result is summarised into `history`, and the last 5 entries go into the next prompt (e.g.
`move_forward 2.00 m [vlm] -> limited (stopped after 0.79 m: Rubble_1a ahead)`).

**Evidence.** `runs/<mission_id>/steps.jsonl` stores, per step, the camera frame, exact prompt, raw VLM text, validated
command, its source (`vlm` or `recovery_policy`), and Unity's result. `report.json` counts commands by source.

---

## ADR-008: VLM inspection report at the destination
**2026-11-23 16:02 IST** · Status: accepted

**Context.** Brief step 8 requires reporting "the mission outcome and relevant observations". Arrival alone does not
say what the robot found. The site's inspection checklist (`CHK-FIRST-AID`) defines what must be reported.

**Design.** A new `inspect` node runs after arrival (zone-verified). It captures a fresh frame and asks the VLM to assess
each checklist item as `satisfactory | concern | unclear`, with a short evidence note (prompt `inspect-v1`).

- **Alignment:** answers attach to checklist items *by position*, and the mission document's wording is kept. A 3B model often
  paraphrases item text, so matching on text would be brittle, and the report must quote the authoritative checklist.
- **Never assume fine:** a missing answer becomes `unclear` ("no answer from model"), never `satisfactory`.
  Synonyms (`ok`, `blocked`, …) are normalised. Unknown values become `unclear`.
- **Best-effort:** up to 3 attempts with the parse error fed back. After that the inspection is `unavailable`, but the
  mission outcome stays `succeeded`, because arrival was independently verified by Unity. Navigation and
  inspection are separate claims and are reported separately.
- **Traceability:** the report includes the evidence frame filename, the checklist source citation, the prompt version and `source: vlm`.

**Alternatives.**
- Free-text summary only: rejected, because it can't be checked item by item and the model might skip items.
- Re-using the navigation call: rejected, because it mixes two tasks in one prompt, and a 3B model degrades on both.
- Turning the robot toward the station before inspecting: deferred until real runs show whether arrival poses already frame the station.

**Validation.** 6 agent tests and 2 parser tests: completed / unavailable after retries / VLM outage / partial answers →
unclear / no checklist → `not_required` / failed mission → `not_reached`. `POST /debug/inspect` lets the step be
tested alone against a live Unity frame.

---

## Failure / fix log

| When (IST) | Issue | Resolution |
|---|---|---|
| 2026-11-23 08:21 | First scene build: floor rendered pure white in robot-camera frames (directional light 1.1 + ambient 0.55), so obstacles and floor tints were invisible to the VLM | Light 0.7, ambient 0.36, darker floor and room tints. Re-captured: Room B's green floor and the station are clearly visible |
| 2026-11-23 08:21 | Unity's default 3D-text material ignores depth, so signs would show through walls in the robot camera | Custom `SafeRescue/TextDepth` shader (depth-tested) plus `SignText` keeps it bound to the dynamic font texture |
| 2026-11-23 08:21 | Robot's own collider would block its capsule casts | Robot on the Ignore Raycast layer; casts mask that layer out |
| 2026-11-23 08:21 | fema.gov blocks scripted downloads (403) | Manifest flags `manual_download`; the fetch script prints browser instructions |

## Evidence

| When (IST) | Check | Result |
|---|---|---|
| 2026-11-23 08:21 | Unity batch self-test (`SceneBuilder.RunSelfTest`) | 9/9 pass: wiring, start zone, clear move, wall obstruction, distance clamp, invalid action + angle clamp, inspection zone, rubble limits motion, camera capture |
| 2026-11-23 08:21 | Backend pytest (mock robot + scripted VLM) | 39/39 pass |
| 2026-11-23 08:24 | **Live Milestone 1**: Unity Play Mode ↔ FastAPI over HTTP | Real 640×480 capture (14 KB JPEG). `move_forward 1.5` completed. `9 m` clamped to 2 m by the validator. Turn 90° completed. Driving east: `limited` 1.42 m (Wall_East), then `obstructed`. `jump` rejected with 422. Frames in `logs/live_m1_*.jpg` |
| 2026-11-23 08:35 | SOP index (5 PDFs, BGE-small, FAISS FlatIP) | 428 chunks, median 758 chars, max 1454. Spot-check of 5 agent-style queries: **marking** → INSARAG Vol II-B §6.1–6.3 (top 3 all correct). **Debris corridors** → OSHA S&R fact sheet (correct). **Hazard/structural assessment** and **secondary collapse** → mostly generic NDMA policy text: weak. Cause: the documents best suited to these topics (FEMA P-2055 series) are not yet indexed, and OSHA 3984 is a 1-page alert (2 chunks). Next: add the FEMA PDFs. If precision is still low, add BM25 hybrid retrieval or a cross-encoder reranker |
| 2026-11-23 16:02 | Backend pytest after adding inspection | 52/52 pass |
| 2026-11-23 15:50 | SOP index (all 8 PDFs) | 1317 chunks, median 788 chars. Same 5 queries, top hit: **hazard/structural assessment** → FEMA P-2055 §3.1 (0.784; was generic NDMA). **Debris corridors** → FEMA P-2055 §4.4.11 Debris. **Marking** → US&R FOG marking boxes per room/hallway, plus INSARAG §6.2. **Secondary collapse** → partial (FEMA §6.8 re-evaluation, US&R hazard mitigation). **First-aid station inspection** → still generic: no source covers it directly, which is expected; the agent relies on the mission documents for that |
| 2026-11-23 08:25 | Live mission without VLM | understand → resolve (room_b, EX-2026-11) → observe (real frame `step_001.jpg`) → failed safely: "VLM service not configured", stop sent |

| When (IST) | Issue | Resolution |
|---|---|---|
| 2026-11-23 08:23 | Standalone Windows player: first build failed (no `win64_player_nondevelopment_mono`). The development build then exited on start: "Unable to load mono library … mono-2.0-bdwgc.dll" | Local Windows Build Support module is incomplete. Workaround: `PlayModeHarness` runs the scene in Editor Play Mode from the command line. Proper fix: reinstall Windows Build Support (Mono) in Unity Hub |
| 2026-11-23 08:31 | First SOP index had 69 junk chunks: INSARAG table of contents (13), NDMA contributor roster (13), roman page numbers detected as headings ("xviii") | Chunker now skips front-matter sections by title, drops TOC-style and near-zero-prose chunks, rejects roman/arabic page numbers as headings, and caps overlap so chunks stay ≤ max size. Regression test `test_front_matter_toc_and_rosters_are_dropped` |
| 2026-11-23 15:45 | FEMA chapter-specific running headers ("FEMA P-2055 5: Pre-disaster Program Management 5-13") became section labels and prefixed chunk text. They change per chapter, so the repetition filter missed them | Drop short blocks in the top/bottom 7.5% of the page (position-based). Skip Notice/Disclaimer/References sections. FEMA P-2055 section labels went from 205 to 159, and 0 chunks now start with a header. Regression test `test_chapter_specific_headers_and_footers_dropped_by_position` |
| 2026-11-23 15:40 | Blocked PDFs (fema.gov, dco.uscg.mil) | Not worked around: opened in the built-in browser as a normal download; the owner confirmed the save dialogs |
| 2026-11-23 08:29 | dco.uscg.mil returned 403 to urllib and to curl with a browser user agent | US&R FOG marked `manual_download` in the manifest |
| 2026-11-23 08:24 | Unity log shows `ArgumentOutOfRangeException` in `UnityEditor.Search.SearchDatabase` at startup | Unity's internal search indexer, unrelated to project code; no action |
