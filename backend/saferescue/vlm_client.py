"""Client for the Qwen2.5-VL inference service running on Colab (colab/qwen_vl_server.ipynb).

The Colab service is deliberately thin: it receives (system prompt, user prompt, image) and returns
raw generated text. Prompt construction, JSON parsing and validation stay in this repo so they are
versioned and testable without a GPU.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

import httpx
from pydantic import ValidationError

from .schemas import InspectionItem, InspectionReport, VLMDecision


class VLMError(RuntimeError):
    pass


# FAIL-038: Cloudflare's error pages, and some network errors, name the tunnel's address, which must never reach a
# mission record or a log (the repository is public). Errors keep the HTTP status or the error's kind, never the page,
# and any address left in a network error's text is replaced.
_ADDRESS = re.compile(r"https?://\S+|\b[\w.-]+\.trycloudflare\.com\b", re.IGNORECASE)


def _without_address(text: str, base_url: str) -> str:
    host = urlsplit(base_url).hostname or ""
    if host:
        text = re.sub(re.escape(host), "<vlm-host>", text, flags=re.IGNORECASE)
    return _ADDRESS.sub("<vlm-host>", text)


@dataclass
class VLMResponse:
    text: str
    latency_s: float
    model: str = ""


class VLMClient(Protocol):
    def infer(self, system: str, prompt: str, image_b64: str, max_new_tokens: int | None = None) -> VLMResponse: ...


class HttpVLMClient:
    def __init__(self, base_url: str, api_key: str = "", timeout_s: float = 90.0, max_new_tokens: int = 256):
        if not base_url:
            raise VLMError(
                "VLM URL not configured. Start colab/qwen_vl_server.ipynb and set SAFERESCUE_VLM_URL."
            )
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.max_new_tokens = max_new_tokens

    def _headers(self) -> dict[str, str]:
        return {"X-API-Key": self.api_key} if self.api_key else {}

    def _failed(self, what: str, e: Exception) -> str:
        return f"{what}: {type(e).__name__}: {_without_address(str(e), self.base_url)}"

    def health(self) -> dict:
        try:
            r = httpx.get(f"{self.base_url}/health", headers=self._headers(), timeout=15)
        except httpx.HTTPError as e:
            raise VLMError(self._failed("VLM health check failed", e)) from None
        if r.status_code != 200:
            raise VLMError(f"VLM health check returned HTTP {r.status_code}")
        return r.json()

    def infer(self, system: str, prompt: str, image_b64: str, max_new_tokens: int | None = None) -> VLMResponse:
        t0 = time.perf_counter()
        try:
            r = httpx.post(
                f"{self.base_url}/infer",
                headers=self._headers(),
                json={
                    "system": system,
                    "prompt": prompt,
                    "image_b64": image_b64,
                    "max_new_tokens": max_new_tokens or self.max_new_tokens,
                },
                timeout=self.timeout_s,
            )
        except httpx.HTTPError as e:
            raise VLMError(self._failed("VLM request failed", e)) from None
        if r.status_code != 200:
            raise VLMError(f"VLM returned HTTP {r.status_code}")
        data = r.json()
        return VLMResponse(
            text=data.get("text", ""),
            latency_s=data.get("latency_s", time.perf_counter() - t0),
            model=data.get("model", ""),
        )


_JSON_OBJ = re.compile(r"\{.*\}", re.DOTALL)
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def _extract_json(text: str) -> dict:
    """Extract the first JSON object from model output, tolerating fences, prose, trailing commas and single quotes."""
    candidate = text.strip()
    fence = _FENCE.search(candidate)
    if fence:
        candidate = fence.group(1).strip()
    m = _JSON_OBJ.search(candidate)
    if not m:
        raise VLMError("no JSON object found in model output")
    raw = m.group(0)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # common small-model slips: trailing commas, single quotes
        repaired = re.sub(r",\s*([}\]])", r"\1", raw).replace("'", '"')
        try:
            data = json.loads(repaired)
        except json.JSONDecodeError as e:
            raise VLMError(f"invalid JSON in model output: {e}") from e
    if not isinstance(data, dict):
        raise VLMError("model output JSON is not an object")
    return data


def parse_decision(text: str) -> VLMDecision:
    """Extract and validate the navigation decision in the model output.

    Raises VLMError with a precise message on failure, so the agent can re-prompt with the error.
    """
    data = _extract_json(text)
    if isinstance(data.get("action"), str):
        data["action"] = data["action"].strip().lower().replace(" ", "_").replace("-", "_")
    try:
        return VLMDecision.model_validate(data)
    except ValidationError as e:
        raise VLMError(f"model JSON failed schema validation: {e.errors()[0]['msg']} at {e.errors()[0]['loc']}") from e


_SATISFACTORY = {"satisfactory", "ok", "okay", "yes", "good", "pass", "passed", "fine", "intact", "clear", "visible", "true"}
_CONCERN = {"concern", "issue", "problem", "no", "fail", "failed", "damaged", "obstructed", "blocked", "hazard", "false"}


def _norm_assessment(value) -> str:
    v = str(value).strip().lower().replace("_", " ")
    if v in _SATISFACTORY:
        return "satisfactory"
    if v in _CONCERN:
        return "concern"
    return "unclear"


def parse_inspection(text: str, checklist: list[str]) -> InspectionReport:
    """Parse the inspection JSON and align it to the canonical checklist (by position).

    The model may paraphrase item text, so the checklist wording from the mission document is kept and
    the model's i-th answer is attached to the i-th item. Missing answers become "unclear" (never assumed fine).
    """
    data = _extract_json(text)
    answers = data.get("items")
    if not isinstance(answers, list) or not any(isinstance(a, dict) for a in answers):
        raise VLMError('inspection JSON must contain a non-empty "items" list of objects')
    items = []
    for i, item_text in enumerate(checklist):
        a = answers[i] if i < len(answers) and isinstance(answers[i], dict) else {}
        items.append(InspectionItem(
            item=item_text,
            assessment=_norm_assessment(a.get("assessment", "unclear")),
            note=str(a.get("note", "") or ("no answer from model" if not a else ""))[:300],
        ))
    return InspectionReport(
        status="completed",
        items=items,
        scene=str(data.get("scene", ""))[:600],
        summary=str(data.get("summary", ""))[:600],
        target_visible=bool(data.get("target_visible", False)),
    )
