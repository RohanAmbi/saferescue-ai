"""Generate the project brief as a Word document (A4, 1in margins, Word default styles like brief v1).

    python scripts/make_brief_docx.py "Resume Project 3 brief_v2_26th Nov 26.docx"

Requires python-docx. Status text is written inline below: update it before regenerating.
"""

import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

OUT = sys.argv[1]
doc = Document()

# ---------------------------------------------------------------- page + base styles
sec = doc.sections[0]
sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
    setattr(sec, side, Cm(2.54))
CONTENT_W = 21.0 - 2 * 2.54  # cm

normal = doc.styles["Normal"]
normal.font.name = "Calibri"
normal.font.size = Pt(11)
normal.paragraph_format.space_after = Pt(6)
normal.paragraph_format.line_spacing = 1.1
BLUE = RGBColor(0x2F, 0x54, 0x96)
for name, size, before, after in (("Title", 26, 0, 4), ("Heading 1", 16, 16, 6), ("Heading 2", 13, 12, 4), ("Heading 3", 11.5, 10, 3)):
    st = doc.styles[name]
    st.font.name = "Calibri"
    st.font.size = Pt(size)
    st.font.bold = name != "Title"
    st.font.color.rgb = BLUE if name != "Title" else RGBColor(0x1F, 0x1F, 0x1F)
    pf = st.paragraph_format
    pf.space_before, pf.space_after, pf.keep_with_next = Pt(before), Pt(after), True
    rpr = st.element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(qn(attr), "Calibri")
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
        fonts.attrib.pop(qn(attr), None)


# ---------------------------------------------------------------- helpers
def H(text, level=1):
    return doc.add_heading(text, level=level)


def P(*parts, italic=False, size=None, after=None, color=None):
    """parts: str or (str, 'b'|'i'|'bi'|'code')."""
    p = doc.add_paragraph()
    for part in parts:
        text, fmt = (part, "") if isinstance(part, str) else part
        r = p.add_run(text)
        r.bold = "b" in fmt
        r.italic = italic or ("i" in fmt and fmt != "code")
        if fmt == "code":
            r.font.name = "Consolas"
            r.font.size = Pt(9.5)
        if size:
            r.font.size = Pt(size)
        if color:
            r.font.color.rgb = color
    if after is not None:
        p.paragraph_format.space_after = Pt(after)
    return p


def _new_num_restarting_at_1(style_name):
    """New w:num on the style's abstract numbering with a start override, so this list restarts at 1."""
    numbering = doc.part.numbering_part.element
    style_numpr = doc.styles[style_name].element.pPr.numPr
    abstract_id = numbering.num_having_numId(style_numpr.numId.val).abstractNumId.val
    num = numbering.add_num(abstract_id)
    override = OxmlElement("w:lvlOverride")
    override.set(qn("w:ilvl"), "0")
    start = OxmlElement("w:startOverride")
    start.set(qn("w:val"), "1")
    override.append(start)
    num.append(override)
    return num.numId


def BUL(items, style="List Bullet"):
    num_id = _new_num_restarting_at_1(style) if style == "List Number" else None
    for it in items:
        p = doc.add_paragraph(style=style)
        if num_id is not None:
            numpr = p._p.get_or_add_pPr().get_or_add_numPr()
            numpr.get_or_add_ilvl().val = 0
            numpr.get_or_add_numId().val = num_id
        parts = it if isinstance(it, (list, tuple)) else [it]
        for part in parts:
            text, fmt = (part, "") if isinstance(part, str) else part
            r = p.add_run(text)
            r.bold = "b" in fmt
            r.italic = "i" in fmt
        p.paragraph_format.space_after = Pt(2)


def NUM(items):
    BUL(items, style="List Number")


def shade(cell, hex_fill):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcPr.append(shd)


STATUS_FILL = {"Done": "E2EFDA", "Verified": "E2EFDA", "Met": "E2EFDA",
               "Code ready": "FFF2CC", "Pending": "FCE4D6", "Deferred": "EDEDED", "Partial": "FFF2CC"}


def T(header, rows, widths_cm, status_col=None, font=9.5):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for i, h in enumerate(header):
        c = t.rows[0].cells[i]
        c.text = ""
        r = c.paragraphs[0].add_run(h)
        r.bold = True
        r.font.size = Pt(font)
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        shade(c, "2F5496")
    for row in rows:
        cells = t.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = ""
            para = cells[i].paragraphs[0]
            parts = val if isinstance(val, list) else [val]   # a tuple is ONE formatted part: (text, fmt)
            for part in parts:
                text, fmt = (part, "") if isinstance(part, str) else part
                r = para.add_run(text)
                r.font.size = Pt(font)
                r.bold = "b" in fmt
            if status_col is not None and i == status_col:
                key = next((k for k in STATUS_FILL if str(val).startswith(k)), None)
                if key:
                    shade(cells[i], STATUS_FILL[key])
    # repeat header row on page breaks; fixed widths on every cell
    trPr = t.rows[0]._tr.get_or_add_trPr()
    hdr = OxmlElement("w:tblHeader")
    hdr.set(qn("w:val"), "true")
    trPr.append(hdr)
    for row in t.rows:
        for i, w in enumerate(widths_cm):
            row.cells[i].width = Cm(w)
            for p in row.cells[i].paragraphs:
                p.paragraph_format.space_after = Pt(1)
                p.paragraph_format.line_spacing = 1.0
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def KV(rows):
    T(["Item", "Detail"], rows, [4.0, CONTENT_W - 4.0])


# ================================================================ document
title = doc.add_paragraph(style="Title")
title.add_run("SafeRescue AI")
P(("VLM-Guided Autonomous Disaster Reconnaissance Using RAG, Agentic AI, and Unity 3D", "b"), size=13, after=10)

KV([
    ["Project type", "Multimodal AI / Generative AI / Agentic AI / AI Engineering"],
    ["Project context", "IISc coursework and resume portfolio project"],
    ["Document version", "Brief v2 (supersedes v1 of 12 November 2026)"],
    ["Status", "Under development: core implementation complete and tested; real-model (Qwen2.5-VL) testing pending"],
    ["Last updated", "26 November 2026"],
])

H("What changed since v1", 1)
BUL([
    [("Built: ", "b"), "a new Unity 6 project created from scratch (v1 assumed an existing sandbox), the FastAPI backend, the LangGraph agent, the PDF RAG pipeline, mission-document retrieval, command validation, and a Colab notebook for the VLM."],
    [("Verified: ", "b"), "Unity self-test 9/9, backend automated tests 52/52, and a live Unity ↔ Python round trip (camera capture, movement, collision feedback)."],
    [("SOP corpus selected and indexed: ", "b"), "8 official PDFs (INSARAG, FEMA, US&R, OSHA, NDMA) → 1,317 searchable chunks with page and section citations."],
    [("Added: ", "b"), "a VLM-written checklist inspection report at the destination (Step 8), and a command-ID mechanism that prevents duplicate execution."],
    [("Decided: ", "b"), "Unity polls the backend over HTTP; the VLM runs on Colab behind an API-key-protected HTTPS tunnel; mission facts use deterministic precedence rules rather than vector search."],
    [("Remaining: ", "b"), "running Qwen2.5-VL-3B on Colab against real Unity frames (Milestones 2, 3, 8), prompt tuning, and failure-case demonstrations."],
])

# ---------------------------------------------------------------- 1
H("1. Project Overview", 1)
P("SafeRescue AI is a simulated autonomous disaster-reconnaissance system that integrates a Vision-Language Model (VLM), "
  "Retrieval-Augmented Generation (RAG), an agentic AI framework, and a Unity 3D environment.")
P("An operator issues a natural-language instruction, for example:")
P("“Inspect the first-aid station in the earthquake-affected building.”", italic=True)
P("The agent resolves the destination from versioned mission documents, retrieves relevant disaster-response procedures "
  "with source citations, interprets the robot's camera images with a pretrained VLM, and turns the VLM's proposals into "
  "validated movement commands. Unity executes each command under its own collision constraints and reports the outcome, "
  "which the agent uses to decide whether to continue, recover, stop, or ask the operator for clarification.")

# ---------------------------------------------------------------- 2
H("2. Problem Statement", 1)
P("Disaster-affected buildings contain debris, obstructed passages, and damaged infrastructure that make direct human "
  "inspection hazardous. An autonomous reconnaissance system must combine several capabilities:")
BUL([
    "Understanding natural-language mission instructions.",
    "Retrieving current operational information and relevant safety procedures.",
    "Interpreting visual observations from a dynamic environment.",
    "Converting AI-generated decisions into executable commands.",
    "Enforcing movement constraints and handling failures.",
    "Using environmental feedback to guide subsequent actions.",
])
P(("Scope: ", "b"), "this project is a software simulation that demonstrates AI engineering capability. It is not a certified robotic system for real-world emergency response.")

# ---------------------------------------------------------------- 3
H("3. Project Objectives", 1)
H("Primary objective", 3)
P("Connect a pretrained VLM to a Unity 3D simulation so that genuine model output, produced from actual Unity camera images, "
  "controls a simulated rescue robot through validated movement commands.")
H("Additional objectives", 3)
BUL([
    "End-to-end PDF RAG pipeline for disaster-response SOPs, with traceable citations.",
    "Exercise-specific mission documents that resolve destinations using authority and version rules.",
    "A LangGraph agent for bounded, multi-step mission execution.",
    "Closed-loop execution using camera observations and movement feedback.",
    "Safety mechanisms for command validation, collision prevention, and uncertainty handling.",
    "A checklist-based inspection report at the destination (added in v2).",
    "Modular components that can later move to cloud deployment and MLOps.",
])

# ---------------------------------------------------------------- 4
H("4. Core Use Case: Earthquake-Affected Building Inspection", 1)
P("The simulated building contains a lobby, a main corridor with two rubble piles, Room A, Room B, and a storage room, with "
  "signage and visual landmarks. The operator instructs: “Inspect the first-aid station.”")
NUM([
    [("Mission understanding. ", "b"), "The instruction is mapped to a known facility (first-aid station) using the site directory's vocabulary."],
    [("Mission information. ", "b"), "The permanent site directory places the station in Room A; the active briefing for exercise EX-2026-11 says it has temporarily moved to Room B. Authority and version rules select Room B and record which source was overridden. If two equally authoritative sources disagree, the agent asks the operator instead of guessing."],
    [("Rescue procedures. ", "b"), "The RAG system retrieves SOP passages on damaged corridors, hazard identification, and inspection, each with document, page, and section references."],
    [("Visual scene understanding. ", "b"), "Unity captures a 640×480 image from the robot's camera, and the VLM identifies landmarks, signs, obstacles, and possible directions."],
    [("Movement decision. ", "b"), "The VLM proposes one bounded action: move_forward (0.25–2.0 m), turn_left / turn_right (10–90°), or stop, with a confidence value."],
    [("Validation and execution. ", "b"), "The backend validates the proposal (schema, limits, safety policy); Unity re-checks limits and collision before moving."],
    [("Feedback and verification. ", "b"), "Unity reports completed, limited, obstructed, or rejected, with pose and current zone. The result is fed into the next VLM prompt."],
    [("Mission completion and inspection. ", "b"), "On reaching the inspection point, the VLM assesses each checklist item (satisfactory / concern / unclear, with visual evidence), and a mission report is produced."],
])

# ---------------------------------------------------------------- 5
H("5. System Architecture", 1)
P("Responsibilities are deliberately separated: retrieval supplies knowledge, the VLM interprets images and proposes actions, "
  "LangGraph coordinates, the validator gates, and Unity is the final authority on movement and collisions.")

H("5.1 Unity Simulation", 2)
KV([
    ["Technology", "Unity 6 (6000.6.6f1), C#, Built-in render pipeline"],
    ["Scene", "Generated from code by an editor script, so the layout is reproducible and version-controlled. 7 trigger zones (lobby, corridor, Room A, Room B, storage, and two first-aid inspection points)."],
    ["Robot", "Discrete moves with a capsule-cast collision check before every translation; results reported as completed / limited / obstructed / rejected."],
    ["Camera", "Forward camera, 640×480 JPEG; also shown on screen picture-in-picture so the operator sees what the model sees."],
    ["Tests", "Batch-mode self-test (9 checks): wiring, zones, clear movement, wall obstruction, distance and angle limits, invalid actions, rubble, camera capture. All pass."],
])

H("5.2 Vision-Language Model", 2)
KV([
    ["Model", "Qwen2.5-VL-3B-Instruct, pretrained weights only (no training or fine-tuning)"],
    ["Inference", "Google Colab T4 GPU (fp16). The development laptop has 8 GB RAM and no CUDA GPU."],
    ["Serving", "A thin FastAPI service in the Colab notebook (image + prompt → text), exposed through a cloudflared HTTPS tunnel and protected by a per-session API key."],
    ["Design choice", "Prompts, JSON parsing, and validation stay in the main code base, so they are versioned and testable without a GPU, and the service could move to AWS unchanged."],
])

H("5.3 Retrieval-Augmented Generation", 2)
H("A. Structured mission retrieval", 3)
P("Documents: site directories (current and superseded), exercise briefings, and an inspection checklist, stored as JSON with metadata. "
  "Similarity search cannot tell an outdated directory from a current briefing, so this step is deterministic:")
BUL([
    "Filter: active status, effective date window, and exercise ID (global or matching).",
    "Rank: exercise briefing > mission assignment > site directory, then higher version.",
    "Decide: a single answer at the top rank is used, with overridden sources recorded; conflicting answers at the top rank trigger operator clarification.",
])
H("B. Vector-based SOP retrieval", 3)
P("PDF → PyMuPDF text extraction → section-aware chunking → BAAI/bge-small-en-v1.5 embeddings (Sentence Transformers, CPU) → FAISS exact index → cited passages.")
BUL([
    "Chunks never cross a section boundary, and each keeps document, page range, section, and version for citation.",
    "Running headers and footers, tables of contents, contributor lists, and reference sections are filtered out.",
    "The index records its embedding model and refuses queries from a different model.",
])
T(["SOP document", "Publisher", "Year", "Chunks"], [
    ["INSARAG Guidelines Vol II, Manual B: Operations", "INSARAG / UN OCHA", "2020", "165"],
    ["INSARAG Guidelines Vol III: Operational Field Guide", "INSARAG / UN OCHA", "2020", "68"],
    ["FEMA P-2055 Post-disaster Building Safety Evaluation Guidance", "FEMA / ATC", "2019", "601"],
    ["FEMA P-2055-2 Recommendations for Cordoning Earthquake-Damaged Buildings", "FEMA", "2023", "118"],
    ["National US&R Response System Field Operations Guide", "FEMA", "2003", "171"],
    ["OSHA Hazard Alert: Rescue Workers After an Earthquake", "OSHA", "2020", "2"],
    ["OSHA Fact Sheet: Search and Rescue", "OSHA", "2005", "7"],
    ["NDMA Guidelines: Management of Earthquakes", "NDMA, Government of India", "2007", "185"],
    [("Total", "b"), "", "", ("1,317", "b")],
], [8.2, 4.4, 1.4, CONTENT_W - 14.0])
P("The PDFs are third-party documents: they are referenced and cited, not redistributed. A manifest and download script reproduce the set.", size=10, italic=True)

H("5.4 Agentic AI Framework (LangGraph)", 2)
P("One stateful agent runs the loop: understand → resolve destination → retrieve SOPs → observe → decide → validate → act → verify, "
  "repeating observe-to-verify until arrival, then inspect → report.")
P("Execution is always bounded:")
BUL([
    "Step budget (default 40 steps), plus a graph-level recursion limit as a backstop.",
    "At most 2 retries for VLM errors, unreadable output, or rejected commands, with the error fed back to the model.",
    "A logged recovery action (a 45° turn in place, which cannot collide) when the model repeatedly fails.",
    "Mission failure after 4 consecutive obstructed moves; a stop before the destination is treated as premature.",
    "A safe stop command on failure or cancellation.",
])

H("5.5 Integration and API Layer", 2)
KV([
    ["Technologies", "FastAPI, Pydantic v2, Python 3.13, C# (UnityWebRequest)"],
    ["Pattern", "Unity long-polls the backend (GET /unity/poll) and posts results (POST /unity/response). This avoids running a server inside Unity, keeps scene access on Unity's main thread, and makes the backend the single hub for Unity, the agent, and the operator console."],
    ["Duplicate prevention", "Every command carries a unique ID; Unity caches results by ID and never executes the same command twice."],
    ["Operator interface", "Web console (start or cancel a mission, view the live camera frame and agent trace) and step-by-step debug endpoints for each milestone."],
    ["Evidence", "Every mission saves each camera frame, the exact prompt, the raw VLM output, the validated command and its source (model or recovery), and Unity's result."],
])

H("5.6 Safety and Execution Verification", 2)
T(["Layer", "What it enforces"], [
    ["1. Schema", "VLM output must parse into a typed decision with a known action; common formatting slips are tolerated, anything else is rejected."],
    ["2. Limits", "Distance clamped to 0.25–2.0 m and turns to 10–90°; every adjustment is logged."],
    ["3. Policy", "No forward move with confidence below 0.35 (turning is allowed, since it is safe and gathers evidence); no forward move straight after an obstructed one."],
    ["4. Unity (final authority)", "Re-checks the same limits and casts the robot's body along the path; the VLM cannot override collisions."],
    ["5. Verification", "Arrival is confirmed by Unity zones, never by the model's own claim."],
], [3.6, CONTENT_W - 3.6])

# ---------------------------------------------------------------- 6
H("6. Technology Stack Summary", 1)
T(["Component", "Technology", "Status"], [
    ["3D simulation", "Unity 6000.6.6f1 (Built-in RP)", "Done"],
    ["Robot controller", "C#", "Done"],
    ["VLM", "Qwen2.5-VL-3B-Instruct", "Code ready"],
    ["GPU inference", "Google Colab T4 + FastAPI + cloudflared tunnel", "Code ready"],
    ["Agentic framework", "LangGraph", "Done"],
    ["PDF processing", "PyMuPDF", "Done"],
    ["Embedding model", "BAAI/bge-small-en-v1.5 (Sentence Transformers)", "Done"],
    ["Vector search", "FAISS (exact inner-product index)", "Done"],
    ["Metadata storage", "JSON / JSONL", "Done"],
    ["Backend and validation", "FastAPI, Pydantic v2", "Done"],
    ["Communication", "HTTP / JSON long-polling", "Done"],
    ["Testing", "pytest; Unity batch-mode self-test", "Done"],
    ["Languages / version control", "Python, C# / Git", "Done"],
    ["Future deployment and MLOps", "AWS, Docker, CI/CD, monitoring", "Deferred"],
], [4.8, 8.3, CONTENT_W - 13.1], status_col=2)
P("Done = built and tested. Code ready = implemented, awaiting the first run on Colab.", size=9.5, italic=True)

# ---------------------------------------------------------------- 7
H("7. Development Status (as of 26 November 2026)", 1)
H("Implemented and verified", 3)
BUL([
    "Unity project, disaster-site scene, robot controller, camera capture, and bridge client: 9/9 self-test checks pass.",
    "Live Unity ↔ Python communication: real camera capture; moves completed, clamped (9 m → 2 m), limited by a wall (1.42 m), then obstructed; invalid action rejected.",
    "FastAPI backend, command validation, mission-document retrieval, SOP index (8 PDFs, 1,317 chunks), LangGraph agent, and inspection report: 52/52 automated tests pass, using a simulated robot and a scripted stand-in for the VLM.",
    "A live mission without the VLM resolved Room B for exercise EX-2026-11, captured a real frame, and stopped safely.",
])
H("Implemented, awaiting first real-model run", 3)
BUL([
    "Colab notebook serving Qwen2.5-VL-3B-Instruct.",
    "Real VLM navigation and inspection on Unity camera frames (Milestones 2, 3, 6–8).",
])
H("Known issues", 3)
BUL([
    "The local Unity install's Windows Build Support module is incomplete, so a standalone .exe does not start. Development uses Editor Play Mode (including a command-line harness); reinstalling the module in Unity Hub would fix it.",
    "Some official sites (fema.gov, dco.uscg.mil) block scripted downloads, so those PDFs are downloaded through a browser.",
])
H("Deferred", 3)
P("AWS-hosted inference, Docker and CI/CD, production monitoring, multi-agent architectures, and model fine-tuning.")

# ---------------------------------------------------------------- 8
H("8. Implementation Milestones", 1)
T(["#", "Milestone", "Status", "Evidence / next step"], [
    ["1", "Unity and Python communication", "Done", "Verified live: capture, moves, limits, collision feedback"],
    ["2", "VLM inference on real Unity frames", "Pending", "Run the Colab notebook; check the model's description of a real frame"],
    ["3", "VLM-to-Unity integration", "Code ready", "Debug endpoint runs one real cycle: frame → Qwen → validate → move"],
    ["4", "PDF-based RAG", "Done", "8 PDFs, 1,317 chunks; cited passages for hazard, debris, and marking queries"],
    ["5", "Mission context retrieval", "Done", "Briefing override, superseded and expired documents ignored, conflicts → clarification (tested)"],
    ["6", "LangGraph orchestration", "Code ready", "Full loop tested with a simulated robot and scripted VLM"],
    ["7", "Safety and reliability", "Code ready", "Invalid commands, obstruction, outages, step budget, premature stop (tested)"],
    ["8", "Complete mission demonstration", "Pending", "End-to-end run with the real VLM, including the inspection report"],
], [0.8, 4.6, 2.3, CONTENT_W - 7.7], status_col=2)

# ---------------------------------------------------------------- 9
H("9. Verification and Acceptance Criteria", 1)
T(["Criterion", "Status"], [
    ["Unity captures an actual robot-camera image", "Met"],
    ["The VLM receives and interprets the image", "Pending (Colab)"],
    ["The VLM generates a structured movement instruction", "Pending (Colab)"],
    ["The backend validates and maps the instruction", "Met (tested)"],
    ["Unity visibly executes the resulting action", "Met (validated commands)"],
    ["Unity returns execution feedback", "Met"],
    ["The agent uses the feedback to determine its next action", "Met (tested)"],
    ["Mission retrieval selects the correct active destination", "Met (tested)"],
    ["PDF retrieval returns relevant SOP passages with traceable sources", "Met"],
    ["Invalid commands and blocked routes are handled appropriately", "Met (tested and live)"],
    ["Changing the active briefing changes the selected destination", "Met (tested)"],
    ["Changing the camera image can change the VLM's recommendation", "Partial: logic tested; real model pending"],
    ["Actual model output, not a hardcoded sequence, controls the robot", "Pending: every command is logged with its source"],
    ["Contradictory mission evidence results in clarification", "Met (tested)"],
], [CONTENT_W - 5.2, 5.2], status_col=1)

# ---------------------------------------------------------------- 10
H("10. Engineering Principles", 1)
NUM([
    [("Professor's requirements first: ", "b"), "the VLM-to-Unity movement pipeline is the primary deliverable."],
    [("Working integration over unnecessary complexity: ", "b"), "every major component has a defensible purpose."],
    [("Separation of responsibilities: ", "b"), "retrieval, perception, coordination, validation, and physical control are separate components."],
    [("Safety through engineering controls: ", "b"), "model actions are validated before execution, and Unity keeps final authority."],
    [("No unnecessary model development: ", "b"), "pretrained models are integrated, not trained or fine-tuned."],
    [("Evidence-based implementation: ", "b"), "a feature counts as verified only after functional or integration testing."],
    [("Interview-defensible architecture: ", "b"), "each major decision records alternatives, trade-offs, and how it was validated."],
])

# ---------------------------------------------------------------- 11
H("11. Engineering Documentation", 1)
KV([
    ["PROJECT_CHARTER.md", "Objectives, requirements, scope, architecture, and roadmap"],
    ["PROJECT_LOG.md", "Chronological progress and milestones"],
    ["ENGINEERING_LOG.md", "8 architecture decision records (alternatives and trade-offs), a failure and fix log, and test evidence"],
    ["README.md", "Setup, run instructions, and how to check each milestone"],
    ["Mission run logs", "Per-mission frames, prompts, raw model output, commands, and Unity feedback"],
])
P("All log timestamps use Indian Standard Time (IST, UTC+05:30).", size=10)

# ---------------------------------------------------------------- 12
H("12. Expected Outcome and Next Steps", 1)
P("The final deliverable is a working multimodal AI application: an operator issues a natural-language reconnaissance mission; "
  "the system resolves the correct destination from versioned documents, retrieves cited SOP guidance, lets a pretrained VLM "
  "interpret camera images and propose movements, and has a LangGraph agent coordinate validated movement in Unity through to a "
  "checklist inspection report.")
H("Next steps", 3)
NUM([
    "Run the Colab notebook and connect the backend to the live Qwen2.5-VL-3B service (Milestone 2).",
    "Execute single real VLM-to-Unity cycles and tune prompts for the 3B model (Milestone 3).",
    "Run complete missions and failure scenarios: blocked route, contradictory briefings, VLM outage (Milestones 6–8).",
    "Record a demonstration and publish the code repository.",
])
P(("Project positioning: ", "b"), "SafeRescue AI is an end-to-end AI engineering project integrating multimodal AI, RAG, agentic AI, "
  "and interactive 3D simulation, with an architecture reusable for other inspection and autonomous decision-support applications.")

# ---------------------------------------------------------------- footer page numbers
footer = sec.footer.paragraphs[0]
footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
run = footer.add_run("SafeRescue AI · Brief v2 · Page ")
run.font.size = Pt(9)
run.font.color.rgb = RGBColor(0x70, 0x70, 0x70)
for kind, text in (("begin", None), (None, "PAGE"), ("end", None)):
    r = footer.add_run()
    r.font.size = Pt(9)
    r.font.color.rgb = RGBColor(0x70, 0x70, 0x70)
    if kind:
        el = OxmlElement("w:fldChar")
        el.set(qn("w:fldCharType"), kind)
    else:
        el = OxmlElement("w:instrText")
        el.set(qn("xml:space"), "preserve")
        el.text = text
    r._r.append(el)

doc.core_properties.title = "SafeRescue AI Project Brief v2"
doc.save(OUT)
print("saved", OUT)
