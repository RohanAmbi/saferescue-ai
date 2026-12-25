"""Structured mission retrieval: metadata filtering + explicit source-precedence rules.

Mission facts (where is the first-aid station *today, in this exercise*?) must not be answered by
semantic similarity: a superseded directory and a current briefing are near-identical text. So this
retriever is deterministic (DEC-005):

  1. Filter   status == active, effective date window contains today,
              exercise_id is global (null) or equals the active exercise.
  2. Rank     authority by doc_type (exercise_briefing > mission_assignment > site_directory),
              then version (higher wins).
  3. Decide   one location at the top rank -> resolved (lower-ranked disagreeing facts recorded
              as overridden); several locations at the top rank -> conflict -> ask the operator.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field

from ..schemas import DestinationResolution, RouteStep, SourceRef

AUTHORITY = {"exercise_briefing": 3, "mission_assignment": 2, "site_directory": 1}


class DocEntry(BaseModel):
    entity: str
    aliases: list[str] = Field(default_factory=list)
    location: str
    inspection_point: str
    navigation_hint: str = ""
    route_steps: list[RouteStep] = Field(default_factory=list)   # optional zone-by-zone directions (DEC-020)
    inspection_heading: float | None = None   # heading that faces the target, for the inspection photo (DEC-027)


class Cordon(BaseModel):
    """A zone the issuing authority has closed to entry (e.g. suspected collapse). Enforced by guardrail G4."""

    zone: str                      # Unity zone id
    reason: str
    sop_query: str = ""            # retrieval query for the SOP passage that supports the rule (citation)


class MissionDoc(BaseModel):
    doc_id: str
    doc_type: str
    title: str
    version: int
    status: str
    exercise_id: str | None = None
    effective_from: date
    effective_to: date | None = None
    issued_by: str = ""
    text: str = ""
    entries: list[DocEntry] = Field(default_factory=list)
    applies_to: list[str] = Field(default_factory=list)
    checklist: list[str] = Field(default_factory=list)
    checklist_guidance: list[str] = Field(default_factory=list)   # what to look at for each item, by position (DEC-028)
    cordoned_zones: list[Cordon] = Field(default_factory=list)

    def ref(self) -> SourceRef:
        return SourceRef(doc_id=self.doc_id, title=self.title, version=str(self.version))

    @property
    def authority(self) -> int:
        return AUTHORITY.get(self.doc_type, 0)


def load_mission_docs(directory: Path) -> list[MissionDoc]:
    return [MissionDoc.model_validate(json.loads(p.read_text(encoding="utf-8"))) for p in sorted(directory.glob("*.json"))]


def known_exercises(docs: list[MissionDoc]) -> list[str]:
    return sorted({d.exercise_id for d in docs if d.exercise_id})


def parse_objective(instruction: str, docs: list[MissionDoc]) -> str | None:
    """Map an operator instruction to a known entity by longest alias match (bounded vocabulary)."""
    text = " " + re.sub(r"[^a-z0-9]+", " ", instruction.lower()) + " "
    best: tuple[int, str] | None = None
    for d in docs:
        for e in d.entries:
            for alias in [e.entity.replace("_", " "), *e.aliases]:
                a = " " + re.sub(r"[^a-z0-9]+", " ", alias.lower()).strip() + " "
                if a.strip() and a in text and (best is None or len(a) > best[0]):
                    best = (len(a), e.entity)
    return best[1] if best else None


def _applicable(doc: MissionDoc, exercise_id: str | None, today: date) -> tuple[bool, str]:
    if doc.status != "active":
        return False, f"{doc.doc_id} v{doc.version}: status '{doc.status}'"
    if doc.effective_from > today or (doc.effective_to and doc.effective_to < today):
        return False, f"{doc.doc_id} v{doc.version}: outside effective window"
    if doc.exercise_id and doc.exercise_id != exercise_id:
        return False, f"{doc.doc_id} v{doc.version}: belongs to exercise {doc.exercise_id}"
    return True, ""


def resolve_destination(
    entity: str, docs: list[MissionDoc], exercise_id: str | None, today: date | None = None
) -> DestinationResolution:
    today = today or date.today()
    filtered_out: list[str] = []
    candidates: list[tuple[MissionDoc, DocEntry]] = []
    for d in docs:
        matches = [e for e in d.entries if e.entity == entity]
        if not matches:
            continue
        ok, why = _applicable(d, exercise_id, today)
        if not ok:
            filtered_out.append(why)
            continue
        candidates.extend((d, e) for e in matches)

    if not candidates:
        return DestinationResolution(
            status="not_found", entity=entity,
            rationale="no applicable document lists this entity; filtered: " + "; ".join(filtered_out),
        )

    candidates.sort(key=lambda c: (c[0].authority, c[0].version), reverse=True)
    top_key = (candidates[0][0].authority, candidates[0][0].version)
    top = [c for c in candidates if (c[0].authority, c[0].version) == top_key]
    locations = {e.location for _, e in top}

    if len(locations) > 1:
        return DestinationResolution(
            status="conflict", entity=entity,
            conflicting_sources=[d.ref() for d, _ in top],
            rationale=(
                f"{len(top)} equally authoritative sources ({top[0][0].doc_type}, v{top_key[1]}) disagree: "
                + ", ".join(f"{d.doc_id} says {e.location}" for d, e in top)
                + ". Operator clarification required."
            ),
        )

    doc, entry = top[0]
    overridden = [
        f"{d.doc_id} v{d.version} ({d.doc_type}) said {e.location}"
        for d, e in candidates[len(top):] if e.location != entry.location
    ]
    rationale = f"selected {doc.doc_id} v{doc.version} ({doc.doc_type}, authority {doc.authority})"
    if overridden:
        rationale += "; overrides " + "; ".join(overridden)
    if filtered_out:
        rationale += "; ignored " + "; ".join(filtered_out)
    return DestinationResolution(
        status="resolved", entity=entity, location=entry.location,
        inspection_point=entry.inspection_point, navigation_hint=entry.navigation_hint, route_steps=entry.route_steps,
        inspection_heading=entry.inspection_heading,
        chosen_source=doc.ref(), overridden=overridden, rationale=rationale,
    )


def checklist_for(entity: str, docs: list[MissionDoc]) -> tuple[list[str], SourceRef | None]:
    for d in sorted(docs, key=lambda d: -d.version):
        if d.doc_type == "inspection_checklist" and d.status == "active" and entity in d.applies_to:
            return d.checklist, d.ref()
    return [], None


def checklist_guidance_for(entity: str, docs: list[MissionDoc]) -> list[str]:
    """The checklist's "what to look at" notes, aligned with checklist_for's items (empty if the document has none)."""
    for d in sorted(docs, key=lambda d: -d.version):
        if d.doc_type == "inspection_checklist" and d.status == "active" and entity in d.applies_to:
            return d.checklist_guidance
    return []


def active_cordons(docs: list[MissionDoc], exercise_id: str | None, today: date | None = None) -> list[tuple[Cordon, SourceRef]]:
    """Cordons from every applicable document (same status/date/exercise filter as destination resolution)."""
    today = today or date.today()
    return [(c, d.ref()) for d in docs if _applicable(d, exercise_id, today)[0] for c in d.cordoned_zones]
