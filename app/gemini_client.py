"""Gemini calls: one multimodal extraction, one independent verification.

Both use structured output (response_schema) so the reply is parsed into Pydantic
models. Each call has a timeout, one retry, and a fallback model.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Optional, TypeVar, cast

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from . import config
from .models import GxExtraction, GxVerification

log = logging.getLogger("sanket.gemini")
M = TypeVar("M", bound=BaseModel)


class GeminiUnavailable(RuntimeError):
    """Gemini could not produce a valid answer (no key, timeout, bad output)."""


@dataclass
class MediaPart:
    data: bytes
    mime_type: str
    label: str  # e.g. "image:1", "audio"


@lru_cache(maxsize=8)
def _prompt(name: str) -> str:
    text = (config.PROMPTS_DIR / name).read_text(encoding="utf-8")
    # The prompt files start with notes for humans above a '---' line.
    return text.split("\n---\n", 1)[-1].strip()


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    if not config.GEMINI_API_KEY:
        raise GeminiUnavailable("GEMINI_API_KEY is not set on the server.")
    return genai.Client(api_key=config.GEMINI_API_KEY)


def _contents(media: list[MediaPart], text: str, extra: Optional[str] = None) -> list:
    parts: list = []
    for m in media:
        parts.append(types.Part.from_text(text=f"[{m.label}]"))
        parts.append(types.Part.from_bytes(data=m.data, mime_type=m.mime_type))
    if text:
        parts.append(types.Part.from_text(text=f"[text]\n{text}"))
    if extra:
        parts.append(types.Part.from_text(text=extra))
    return parts


async def _generate(system: str, contents: list, schema: type[M], temperature: float) -> M:
    cfg = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        response_schema=schema,
        temperature=temperature,
        thinking_config=(types.ThinkingConfig(thinking_level=cast(Any, config.GEMINI_THINKING_LEVEL))
                         if config.GEMINI_THINKING_LEVEL else None),
    )
    last_err: Exception | None = None
    # Primary, then fallback (an overloaded model is skipped fast), then primary once more.
    for model in (config.GEMINI_MODEL, config.GEMINI_FALLBACK_MODEL, config.GEMINI_MODEL):
        try:
            resp = await asyncio.wait_for(
                _client().aio.models.generate_content(model=model, contents=contents, config=cfg),
                timeout=config.GEMINI_TIMEOUT_S,
            )
            if isinstance(resp.parsed, schema):
                return resp.parsed
            return schema.model_validate_json(resp.text or "")
        except GeminiUnavailable:
            raise
        except (asyncio.TimeoutError, ValidationError, json.JSONDecodeError) as e:
            last_err = e
            log.warning("gemini attempt failed", extra={"model": model, "error": type(e).__name__})
        except Exception as e:  # network / API errors (e.g. 503 overloaded, 429 quota)
            last_err = e
            log.warning("gemini attempt failed",
                        extra={"model": model, "error": f"{type(e).__name__}: {str(e)[:160]}"})
    raise GeminiUnavailable(f"Gemini did not return a valid answer ({type(last_err).__name__}).")


@lru_cache(maxsize=1)
def _symptom_vocabulary() -> str:
    """Symptom phrases the rules engine understands, so Gemini normalizes to them."""
    rules = json.loads((config.DATA_DIR / "red_flags.json").read_text(encoding="utf-8"))["rules"]
    terms: set[str] = set()
    for r in rules:
        for key in ("symptoms_all", "symptoms_any", "symptoms_with"):
            terms.update(r.get(key, []))
    return ", ".join(sorted(terms))


async def extract(media: list[MediaPart], text: str) -> GxExtraction:
    labels = ", ".join(m.label for m in media) + (", text" if text else "")
    note = f"Inputs provided: {labels or 'none'}. Use these labels as the `source` value."
    system = (_prompt("extraction_prompt.md")
              + "\n\nPreferred symptom vocabulary (use these exact phrases when they fit; otherwise use a "
                "short plain-English phrase): " + _symptom_vocabulary())
    return await _generate(system, _contents(media, text, note), GxExtraction, 0.2)


async def verify(media: list[MediaPart], text: str, extraction: GxExtraction) -> GxVerification:
    payload = "EXTRACTION TO AUDIT (JSON):\n" + extraction.model_dump_json(indent=1)
    return await _generate(_prompt("verifier_prompt.md"), _contents(media, text, payload), GxVerification, 0.0)
