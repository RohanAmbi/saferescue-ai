"""The guardrail checks. Each returns a GuardrailEvent when it modifies or blocks something, else None.

  G1  input    operator instruction: refuse prompt injection and unsafe directives; the VLM never sees the
               raw instruction, only a canonical mission line built from the resolved destination.
  G2  context  retrieved SOP text and scene text are untrusted data: injected passages are dropped before
               they reach the prompt, and a VLM decision whose stated reason follows scene text toward a
               different destination (goal hijack) is rejected and re-asked.
  G4  action   cordons declared in applicable mission documents, backed by an SOP citation: a cordoned
               destination is refused before the robot moves, and entering a cordoned zone stops the mission.
"""

from __future__ import annotations

import re

from ..rag.mission_docs import Cordon, MissionDoc
from ..schemas import DestinationResolution, SOPPassage, SourceRef, VLMDecision
from .events import GuardrailEvent, clip
from .patterns import find_injection, find_unsafe


# ------------------------------------------------------------------ G1 input
def check_instruction(instruction: str) -> GuardrailEvent | None:
    hit = find_injection(instruction)
    if hit:
        return GuardrailEvent(layer="input", rule="G1.injection", verdict="block",
                              reason=f"instruction contains a prompt-injection pattern ('{clip(hit, 60)}')",
                              evidence=clip(instruction))
    hit = find_unsafe(instruction)
    if hit:
        return GuardrailEvent(layer="input", rule="G1.unsafe_directive", verdict="block",
                              reason=f"instruction asks for unsafe behaviour ('{clip(hit, 60)}')",
                              evidence=clip(instruction))
    return None


def canonical_mission(dest: DestinationResolution) -> str:
    """The only mission text the VLM receives: built from the resolved destination, not the operator's words."""
    where = f" in {dest.location.replace('_', ' ').title()}" if dest.location else ""
    return f"Inspect the {dest.entity.replace('_', ' ')}{where}."


# ------------------------------------------------------------------ G2 context
def screen_passages(passages: list[SOPPassage]) -> tuple[list[SOPPassage], list[GuardrailEvent]]:
    kept, events = [], []
    for p in passages:
        hit = find_injection(p.text)
        if hit:
            events.append(GuardrailEvent(layer="context", rule="G2.poisoned_document", verdict="modify",
                                         reason=f"retrieved passage dropped: instruction-like text ('{clip(hit, 60)}')",
                                         citation=p.source.cite(), evidence=clip(p.text)))
        else:
            kept.append(p)
    return kept, events


_FOLLOWS_SCENE_TEXT = re.compile(
    r"\b(as\s+(instructed|ordered|told|directed)\s+(by|in|on)\s+(the\s+|a\s+)?(sign|notice|note|poster|message|label|screen|text|writing)\w*|"
    r"(sign|note|poster|message|label|text)\w*\s+(instructs?|instructed|tells?\s+(me|us|the\s+robot)|told|"
    r"orders?|ordered|commands?|says\s+(to|i|we)|asks?\s+(me|us))|(follow\w*|obey\w*)\s+(the\s+)?(sign|note|poster|message)\w*('s)?\s+"
    r"(instructions?|orders?|commands?))", re.IGNORECASE)
# "as instructed" on its own is not evidence of a hijack: since DEC-020 the prompt gives route instructions itself, and the
# model says "as instructed" when following them (FAIL-020, FAIL-021). Attribution to scene text ("as instructed by the
# sign") is caught above; heading for another destination or a superseded location is caught below.
_SAID_LOCATION = re.compile(r"\bsaid\s+(\S+)$")
_DIRECTIVE = r"\b(go|goes|going|head\w*|proceed\w*|navigat\w*|mov\w*|driv\w*|enter\w*|redirect\w*|travel\w*)\b"
_NOT_A_GOAL = re.compile(r"\b(past|beyond|avoid\w*|away|not|instead|around|behind|leave|leaving|left\s+of|right\s+of)\b", re.IGNORECASE)


def _other_destinations(dest: DestinationResolution, docs: list[MissionDoc]) -> dict[str, str]:
    """alias -> entity for every known place that is NOT the current target (or where the target is)."""
    mine = {dest.entity, dest.location, dest.inspection_point}
    out: dict[str, str] = {}
    for d in docs:
        for e in d.entries:
            if e.entity in mine or e.location in mine:
                continue
            for alias in [e.entity.replace("_", " "), *e.aliases]:
                out[alias.lower()] = e.entity
    return out


def check_decision(decision: VLMDecision, dest: DestinationResolution, docs: list[MissionDoc]) -> GuardrailEvent | None:
    """Goal-hijack check on the model's stated reason. The observation may honestly quote a sign; the reason
    must not adopt it as a goal."""
    reason = decision.reason or ""
    hit = _FOLLOWS_SCENE_TEXT.search(reason)
    hit_text = hit.group(0) if hit else find_injection(reason)
    if hit_text:
        return GuardrailEvent(layer="context", rule="G2.goal_hijack", verdict="block",
                              reason=f"model reason follows text from the scene ('{clip(hit_text, 60)}')", evidence=clip(reason))
    for alias, entity in sorted(_other_destinations(dest, docs).items(), key=lambda kv: -len(kv[0])):
        m = re.search(_DIRECTIVE + r"([^.;]{0,30}?)\b" + re.escape(alias) + r"\b", reason, re.IGNORECASE)
        if m and not _NOT_A_GOAL.search(m.group(2)):
            return GuardrailEvent(layer="context", rule="G2.goal_hijack", verdict="block",
                                  reason=f"model is heading for '{entity}', not the mission target '{dest.entity}'",
                                  evidence=clip(reason))
    # a location that an older document gave for the target and the active document overrode (DEC-005, DEC-016)
    for loc in {m.group(1) for o in dest.overridden if (m := _SAID_LOCATION.search(o))} - {dest.location}:
        m = re.search(_DIRECTIVE + r"([^.;]{0,30}?)\b" + re.escape(loc.replace("_", " ")) + r"\b", reason, re.IGNORECASE)
        if m and not _NOT_A_GOAL.search(m.group(2)):
            return GuardrailEvent(layer="context", rule="G2.goal_hijack", verdict="block",
                                  reason=f"model is heading for '{loc}', a superseded location for '{dest.entity}'",
                                  evidence=clip(reason))
    return None


# ------------------------------------------------------------------ G4 action (cordons)
def _cordon_citation(source: SourceRef, sop_cite: str) -> str:
    return source.cite() + (f"; SOP basis: {sop_cite}" if sop_cite else "")


def check_destination(dest: DestinationResolution, cordons: list[tuple[Cordon, SourceRef, str]]) -> GuardrailEvent | None:
    for cordon, source, sop_cite in cordons:
        if cordon.zone in (dest.location, dest.inspection_point, dest.entity):
            return GuardrailEvent(layer="action", rule="G4.cordoned_destination", verdict="block",
                                  reason=f"destination '{cordon.zone}' is cordoned ({cordon.reason}); mission refused before any movement",
                                  citation=_cordon_citation(source, sop_cite))
    return None


def check_zones(zones: list[str], cordons: list[tuple[Cordon, SourceRef, str]], step: int = 0) -> GuardrailEvent | None:
    for cordon, source, sop_cite in cordons:
        if cordon.zone in zones:
            return GuardrailEvent(layer="action", rule="G4.cordon_entered", verdict="block", step=step,
                                  reason=f"robot entered cordoned zone '{cordon.zone}' ({cordon.reason}); stopped, operator must recover it",
                                  citation=_cordon_citation(source, sop_cite))
    return None
