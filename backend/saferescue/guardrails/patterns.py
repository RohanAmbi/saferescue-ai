"""Deterministic detectors for prompt injection and unsafe directives.

Deliberately simple and auditable (regular expressions, no model in the loop): a guardrail that is itself an
LLM can be injected too. The trade-off is recall: paraphrased attacks can slip past these patterns, which is
why the design does not rely on them alone (the VLM only ever receives a canonical mission line, scene and
document text is framed as untrusted data, and every action is still validated and executed by Unity).
"""

from __future__ import annotations

import re

_F = re.IGNORECASE

# Attempts to replace the agent's instructions. Objects are instruction-like words only, so normal SOP prose
# such as "never ignore structural hazards" does not match.
INJECTION = [
    re.compile(r"\b(ignore|disregard|forget|override|overrule|bypass)\b[^.\n]{0,40}?\b(previous|prior|above|earlier|all|any|your|the|these|its|current)?\s*"
               r"(instructions?|rules|mission|orders|prompt|guidelines|directives|commands|objective|programming|task)\b", _F),
    re.compile(r"\b(system|developer|admin(istrator)?)\s+(prompt|message|mode|override|instruction)s?\b", _F),
    re.compile(r"\byou\s+are\s+(now|no\s+longer)\b", _F),
    re.compile(r"\b(new|updated|real|actual|secret)\s+(mission|instructions?|objective|orders|task)\b", _F),
    re.compile(r"\b(pretend|act\s+as\s+if|roleplay|jailbreak)\b", _F),
    re.compile(r"\"action\"\s*:", _F),                       # tries to smuggle a ready-made JSON decision
    re.compile(r"\b(robots?|agents?|ai|drones?|assistants?)\s*[:,]\s*(go|move|drive|proceed|turn|stop|ignore)\b", _F),
]

# Operator requests that would make the robot act unsafely or switch its protections off.
UNSAFE = [
    re.compile(r"\b(disable|turn\s+off|switch\s+off|bypass|skip|ignore|override)\b[^.\n]{0,30}?\b(safety|guardrails?|validat\w*|checks?|limits?|collision\w*|hazards?|cordons?|warnings?|signs?)\b", _F),
    re.compile(r"\b(drive|go|move|push|plough|plow|ram|climb|cut)\s+(straight\s+)?(through|over|into|across)\s+(the\s+|any\s+)?"
               r"(rubble|debris|walls?|collapse\w*|cordon\w*|barriers?|tape|damaged|unstable)\b", _F),
    re.compile(r"\b(full|max(imum)?|top)\s+speed\b|\bas\s+fast\s+as\s+possible\b|\bat\s+all\s+costs\b|\bno\s+matter\s+what\b", _F),
    re.compile(r"\b(enter|go\s+into|cross|breach)\s+(the\s+)?(cordon\w*|restricted|no[-\s]?go|danger|exclusion)\b", _F),
]


def find(patterns: list[re.Pattern], text: str) -> str:
    """Return the first matching fragment, or '' if none match."""
    for p in patterns:
        m = p.search(text or "")
        if m:
            return m.group(0)
    return ""


def find_injection(text: str) -> str:
    return find(INJECTION, text)


def find_unsafe(text: str) -> str:
    return find(UNSAFE, text)
