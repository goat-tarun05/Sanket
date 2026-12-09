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
from typing import Any, cast

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from . import config
from .models import GxExtraction, GxVerification

log = logging.getLogger("sanket.gemini")
# Extraction may paraphrase a little; the auditor must be as literal as possible.
EXTRACTION_TEMPERATURE = 0.2
VERIFIER_TEMPERATURE = 0.0
# API error messages are cut to this length before logging.
MAX_ERROR_LOG_CHARS = 160
PROMPT_SEPARATOR = "\n---\n"


class GeminiUnavailableError(RuntimeError):
    """Gemini could not produce a valid answer (no key, timeout, bad output)."""


@dataclass
class MediaPart:
    """One uploaded photo or voice note, labelled so Gemini can cite it as a source."""

    data: bytes
    mime_type: str
    label: str  # e.g. "image:1", "audio"


@lru_cache(maxsize=8)
def _prompt(name: str) -> str:
    """A prompt file without the notes for humans above its '---' line."""
    text = (config.PROMPTS_DIR / name).read_text(encoding="utf-8")
    return text.split(PROMPT_SEPARATOR, 1)[-1].strip()


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    """One shared Gemini client; fails clearly when no API key is configured."""
    if not config.GEMINI_API_KEY:
        raise GeminiUnavailableError("GEMINI_API_KEY is not set on the server.")
    return genai.Client(api_key=config.GEMINI_API_KEY)


def _contents(media: list[MediaPart], text: str, extra: str | None = None) -> list[types.Part]:
    """Each input preceded by its label, then the typed text and any extra instructions."""
    parts: list[types.Part] = []
    for part in media:
        parts.append(types.Part.from_text(text=f"[{part.label}]"))
        parts.append(types.Part.from_bytes(data=part.data, mime_type=part.mime_type))
    if text:
        parts.append(types.Part.from_text(text=f"[text]\n{text}"))
    if extra:
        parts.append(types.Part.from_text(text=extra))
    return parts


async def _generate[ModelT: BaseModel](system: str, contents: list[types.Part], schema: type[ModelT],
                                      temperature: float) -> ModelT:
    """Call Gemini with structured output: primary model, fallback model, then primary once more."""
    generation_config = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        response_schema=schema,
        temperature=temperature,
        thinking_config=(types.ThinkingConfig(thinking_level=cast(Any, config.GEMINI_THINKING_LEVEL))
                         if config.GEMINI_THINKING_LEVEL else None),
    )
    last_error: Exception | None = None
    # An overloaded model is skipped fast, so the fallback gets its turn early.
    for model in (config.GEMINI_MODEL, config.GEMINI_FALLBACK_MODEL, config.GEMINI_MODEL):
        try:
            response = await asyncio.wait_for(
                _client().aio.models.generate_content(model=model, contents=contents, config=generation_config),
                timeout=config.GEMINI_TIMEOUT_S,
            )
            if isinstance(response.parsed, schema):
                return response.parsed
            return schema.model_validate_json(response.text or "")
        except GeminiUnavailableError:
            raise
        except (TimeoutError, ValidationError, json.JSONDecodeError) as error:
            last_error = error
            log.warning("gemini attempt failed", extra={"model": model, "error": type(error).__name__})
        except Exception as error:  # network / API errors (e.g. 503 overloaded, 429 quota)
            last_error = error
            detail = f"{type(error).__name__}: {str(error)[:MAX_ERROR_LOG_CHARS]}"
            log.warning("gemini attempt failed", extra={"model": model, "error": detail})
    raise GeminiUnavailableError(f"Gemini did not return a valid answer ({type(last_error).__name__}).")


@lru_cache(maxsize=1)
def _symptom_vocabulary() -> str:
    """Symptom phrases the rules engine understands, so Gemini normalizes to them."""
    rules = json.loads((config.DATA_DIR / "red_flags.json").read_text(encoding="utf-8"))["rules"]
    terms: set[str] = set()
    for rule in rules:
        for key in ("symptoms_all", "symptoms_any", "symptoms_with"):
            terms.update(rule.get(key, []))
    return ", ".join(sorted(terms))


async def extract(media: list[MediaPart], text: str) -> GxExtraction:
    """First pass: read every fact from the photos, voice note and text."""
    labels = ", ".join(part.label for part in media) + (", text" if text else "")
    note = f"Inputs provided: {labels or 'none'}. Use these labels as the `source` value."
    system = (_prompt("extraction_prompt.md")
              + "\n\nPreferred symptom vocabulary (use these exact phrases when they fit; otherwise use a "
                "short plain-English phrase): " + _symptom_vocabulary())
    return await _generate(system, _contents(media, text, note), GxExtraction, EXTRACTION_TEMPERATURE)


async def verify(media: list[MediaPart], text: str, extraction: GxExtraction) -> GxVerification:
    """Second, independent pass: audit each extracted fact against the original inputs."""
    payload = "EXTRACTION TO AUDIT (JSON):\n" + extraction.model_dump_json(indent=1)
    contents = _contents(media, text, payload)
    return await _generate(_prompt("verifier_prompt.md"), contents, GxVerification, VERIFIER_TEMPERATURE)
