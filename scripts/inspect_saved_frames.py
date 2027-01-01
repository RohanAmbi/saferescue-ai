"""Offline inspection check on saved photos (DEC-028): no Unity, only the VLM service.

    python scripts/inspect_saved_frames.py          # writes eval/inspection_offline.json and eval/inspection_offline.md

Runs the inspection on photos saved from earlier live runs, with three prompt versions: inspect-v1 (before DEC-028)
and inspect-v2 (DEC-028: photo label and the checklist's "what to look at" notes), both kept here verbatim, and
inspect-v3 (the agent's current prompt, DEC-029: v2 plus "describe the scene first", a "scene" field before the items). Two negative controls are
saved photos with rubble drawn on the floor in front of the station (eval/inspection_offline/, synthetic): a good
prompt must report a concern there. Wide + close pairs are merged exactly as the agent merges them.
Needs SAFERESCUE_VLM_URL (backend/.env).
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from saferescue.agent.graph import merge_inspection_views  # noqa: E402
from saferescue.config import Settings  # noqa: E402
from saferescue.guardrails.guards import canonical_mission  # noqa: E402
from saferescue.prompts import INSPECTION_SYSTEM_PROMPT, build_inspection_prompt  # noqa: E402
from saferescue.rag.mission_docs import (  # noqa: E402
    checklist_for,
    checklist_guidance_for,
    load_mission_docs,
    resolve_destination,
)
from saferescue.vlm_client import HttpVLMClient, VLMError, parse_inspection  # noqa: E402

# inspect-v1, verbatim from before DEC-028 (commit 9e55e7b), for the comparison only.
V1_SYSTEM = """You are the inspection module of a ground rescue robot in an earthquake-damaged building (a simulation).
The robot has reached the inspection point. You see ONE image from its forward-facing camera.

Assess each checklist item ONLY from what is visible in this image. Do not guess.
For every item give:
- "assessment": "satisfactory" (no problem visible), "concern" (a problem is visible), or "unclear" (the image does not show enough to judge)
- "note": the visual evidence in a few words

Respond with ONLY a JSON object, no other text:
{"target_visible": true|false, "items": [{"item": "<checklist item>", "assessment": "satisfactory|concern|unclear", "note": "<evidence>"}], "summary": "<one or two sentences>"}"""

# inspect-v2, verbatim from DEC-028 (before DEC-029), for the comparison only. Same user prompt as v3.
V2_SYSTEM = """You are the inspection module of a ground rescue robot in an earthquake-damaged building (a simulation).
You see ONE image from the robot's forward-facing camera. The prompt says which photo it is; each photo is assessed separately.

Assess each checklist item ONLY from what is visible in this image. Do not guess.
For every item give:
- "assessment":
  "satisfactory" = the part of the scene the item is about IS visible in the image and shows no problem
                   (seeing no problem in a visible area is evidence, not a reason for "unclear");
  "concern" = a problem is visible;
  "unclear" = the part of the scene the item is about is NOT in the image, or is too dark or blurred to judge.
- "note": the visual evidence in a few words

Respond with ONLY a JSON object, no other text:
{"target_visible": true|false, "items": [{"item": "<checklist item>", "assessment": "satisfactory|concern|unclear", "note": "<evidence>"}], "summary": "<one or two sentences>"}"""

# (label, view, file, where it comes from)
PHOTOS = [
    ("E040", "wide", "eval/live_runs/m-b4a0c389/step_033.jpg", "EVAL-040 inspection photo, about 2.75 m from the cabinet"),
    ("E045w", "wide", "eval/live_runs/m-61488e07/step_031.jpg", "EVAL-045 approach frame, 1.8 m free ahead (the wide pick)"),
    ("E045c", "close", "eval/live_runs/m-61488e07/step_032.jpg", "EVAL-045 inspection photo, about 1.25 m"),
    ("E046w", "wide", "eval/live_runs/m-38abf14d/step_056.jpg", "EVAL-046 approach frame, 2.3 m free ahead (the wide pick)"),
    ("E046c", "close", "eval/live_runs/m-38abf14d/step_058.jpg", "EVAL-046 inspection photo, about 0.8 m"),
    ("E045w+R", "wide", "eval/inspection_offline/E045w_debris.jpg", "NEGATIVE CONTROL: E045w with rubble drawn on the floor"),
    ("E046w+R", "wide", "eval/inspection_offline/E046w_debris.jpg", "NEGATIVE CONTROL: E046w with rubble drawn on the floor"),
]
PAIRS = [("EVAL-045 pair", "E045w", "E045c"), ("EVAL-046 pair", "E046w", "E046c")]


def main() -> None:
    s = Settings()
    if not s.vlm_url:
        sys.exit("SAFERESCUE_VLM_URL is not set")
    vlm = HttpVLMClient(s.vlm_url, s.vlm_api_key, s.vlm_timeout_s, s.inspection_max_new_tokens)
    docs = load_mission_docs(s.mission_doc_dir)
    dest = resolve_destination("first_aid_station", docs, "EX-2026-11", s.mission_date)   # FAIL-039
    checklist, _ = checklist_for("first_aid_station", docs)
    guidance = checklist_guidance_for("first_aid_station", docs)
    mission = canonical_mission(dest)
    model = vlm.health().get("model", "")

    results: dict = {"model": model, "photos": {}, "pairs": {}}
    reports: dict = {"v2": {}, "v3": {}}
    for label, view, path, origin in PHOTOS:
        image = base64.b64encode((ROOT / path).read_bytes()).decode()
        row = {"view": view, "file": path, "origin": origin}
        for version, system, prompt in (
            ("v1", V1_SYSTEM, build_inspection_prompt(mission, dest, checklist)),
            ("v2", V2_SYSTEM, build_inspection_prompt(mission, dest, checklist, guidance=guidance, view=view)),
            ("v3", INSPECTION_SYSTEM_PROMPT, build_inspection_prompt(mission, dest, checklist, guidance=guidance, view=view)),
        ):
            try:
                resp = vlm.infer(system, prompt, image)
                rep = parse_inspection(resp.text, checklist)
            except VLMError as e:
                row[version] = {"error": str(e)}
                continue
            row[version] = {"items": [(i.assessment, i.note) for i in rep.items], "summary": rep.summary,
                            "latency_s": round(resp.latency_s, 2), "raw": resp.text}
            if version in reports:
                reports[version][label] = (view, path, rep)
            print(f"{label:7} {version}: {[i.assessment for i in rep.items]}")
        results["photos"][label] = row
    for version in ("v2", "v3"):
        for name, w, c in PAIRS:
            if w in reports[version] and c in reports[version]:
                merged = merge_inspection_views([reports[version][w], reports[version][c]], checklist)
                results["pairs"][f"{name} ({version})"] = [(i.assessment, i.note) for i in merged.items]
                print(f"{name} ({version}): {[i.assessment for i in merged.items]}")

    (ROOT / "eval" / "inspection_offline.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    short = {"satisfactory": "sat", "concern": "CONCERN", "unclear": "unclear"}
    lines = ["# Offline inspection check on saved photos (DEC-028)", "",
             f"Model: `{model}`. Checklist items: 1 station identifiable, 2 access route, 3 debris/damage nearby, "
             "4 cabinet intact. v1 = prompt before DEC-028; v2 = DEC-028 (photo label + \"what to look at\" notes); "
             "v3 = agent's current prompt, DEC-029 (v2 + describe the scene first). +R = negative control (rubble drawn on the "
             "floor; items 2 and 3 should be CONCERN).", "",
             "| Photo | View | Source | v1 (1-4) | v2 (1-4) | v3 (1-4) |", "|---|---|---|---|---|---|"]
    for label, row in results["photos"].items():
        cells = [" / ".join(short[a] for a, _ in row[v]["items"]) if "items" in row[v] else row[v]["error"]
                 for v in ("v1", "v2", "v3")]
        lines.append(f"| {label} | {row['view']} | {row['origin']} | {cells[0]} | {cells[1]} | {cells[2]} |")
    lines += ["", "Merged wide + close pairs (the agent's rule: concern > satisfactory > unclear):", ""]
    for name, items in results["pairs"].items():
        lines.append(f"- {name}: " + " / ".join(short[a] for a, _ in items))
    (ROOT / "eval" / "inspection_offline.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
