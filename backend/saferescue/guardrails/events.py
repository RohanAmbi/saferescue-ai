"""Guardrail decision record. Every guardrail check that changes or blocks something emits one of these;
they go to the run log, the live console and the final mission report (the "guardrail log")."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

Layer = Literal["input", "context", "action"]
Verdict = Literal["allow", "modify", "block"]


class GuardrailEvent(BaseModel):
    layer: Layer          # input = operator instruction, context = retrieved/scene text, action = robot motion
    rule: str             # stable rule id, e.g. "G1.injection"
    verdict: Verdict
    reason: str
    citation: str = ""    # source that justifies the rule (mission document and/or SOP page)
    evidence: str = ""    # the offending text, truncated
    step: int = 0

    def short(self) -> str:
        return f"[{self.layer}/{self.rule}] {self.verdict.upper()}: {self.reason}"


def clip(text: str, n: int = 160) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1] + "…"
