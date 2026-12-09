"""Sanket API: chaos in, clarity out."""
from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, gemini_client
from .gemini_client import GeminiUnavailable, MediaPart
from .handoff import build_handoff
from .models import AnalyzeResponse, HandoffRequest, HandoffResponse
from .rules import build_report
from .security import RateLimiter, SecurityHeaders, check_audio, check_image
from .verifier import build_review, check_stats


class JsonFormatter(logging.Formatter):
    """One JSON object per line: Cloud Logging parses these into structured logs."""

    def format(self, record):
        payload = {"severity": record.levelname, "message": record.getMessage(), "logger": record.name}
        for k in ("model", "error", "request_id", "latency_ms", "triage", "items", "images", "audio"):
            if hasattr(record, k):
                payload[k] = getattr(record, k)
        return json.dumps(payload)


_handler = logging.StreamHandler(sys.stdout)
_handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[_handler], force=True)
log = logging.getLogger("sanket")

app = FastAPI(title="Sanket", version="1.0.0", docs_url=None, redoc_url=None)
app.add_middleware(SecurityHeaders)
limiter = RateLimiter(config.RATE_LIMIT_PER_MIN)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.error("unhandled error", extra={"error": type(exc).__name__})
    return JSONResponse({"detail": "Something went wrong. Please try again."}, status_code=500)


@app.get("/health")
def health():
    return {"status": "ok", "gemini_configured": bool(config.GEMINI_API_KEY)}


async def _read(upload: UploadFile, limit: int) -> bytes:
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(400, f"{upload.filename or 'file'} is too large.")
    return data


@app.post("/api/analyze", response_model=AnalyzeResponse)
async def analyze(
    request: Request,
    images: Optional[list[UploadFile]] = File(default=None),
    audio: Optional[UploadFile] = File(default=None),
    text: str = Form(default=""),
):
    limiter.check(request)
    started = time.perf_counter()
    rid = uuid.uuid4().hex[:12]
    text = (text or "").strip()
    if len(text) > config.MAX_TEXT_CHARS:
        raise HTTPException(400, f"Text is longer than {config.MAX_TEXT_CHARS} characters.")
    images = [i for i in (images or []) if i and i.filename]
    if len(images) > config.MAX_IMAGES:
        raise HTTPException(400, f"Please add at most {config.MAX_IMAGES} photos.")

    media: list[MediaPart] = []
    for n, img in enumerate(images, 1):
        data = await _read(img, config.MAX_IMAGE_BYTES)
        media.append(MediaPart(data, check_image(data, (img.content_type or "").lower(), f"Photo {n}"), f"image:{n}"))
    if audio and audio.filename:
        data = await _read(audio, config.MAX_AUDIO_BYTES)
        media.append(MediaPart(data, check_audio(data, audio.content_type or ""), "audio"))
    if not media and not text:
        raise HTTPException(400, "Add a photo, a voice note or some text first.")

    try:
        extraction = await gemini_client.extract(media, text)
    except GeminiUnavailable as e:
        log.warning("extraction unavailable", extra={"request_id": rid, "error": str(e)})
        raise HTTPException(503, "The AI service is unavailable right now. Please try again, "
                                 "or call 112 if this is an emergency.")
    verification = None
    try:
        verification = await gemini_client.verify(media, text, extraction)
    except GeminiUnavailable as e:
        # Fail safe: every item will require human confirmation.
        log.warning("verification unavailable", extra={"request_id": rid, "error": str(e)})

    items, conflicts = build_review(extraction, verification, text)
    raw_text = "\n".join(x for x in [extraction.audio_transcript, text] if x)
    safety = build_report(
        meds=[(m.brand_as_written, m.generic_guess) for m in extraction.medications],
        allergies=[a.substance for a in extraction.allergies],
        symptoms=[s.name for s in extraction.symptoms],
        vitals=[(v.kind, v.value) for v in extraction.vitals],
        age_years=extraction.patient.age_years, pregnant=extraction.patient.pregnant,
        raw_text=raw_text,
    )
    log.info("analyze ok", extra={"request_id": rid, "triage": safety.triage, "items": len(items),
                                  "images": len(images), "audio": bool(audio and audio.filename),
                                  "latency_ms": int((time.perf_counter() - started) * 1000)})
    return AnalyzeResponse(
        detected_language=extraction.detected_language,
        transcript=extraction.audio_transcript, transcript_en=extraction.audio_translation_en,
        situation_summary=extraction.situation_summary,
        situation_summary_hi=extraction.situation_summary_hi,
        input_quality_issues=extraction.input_quality_issues,
        reliability=verification.overall_reliability if verification else "low",
        items=items, conflicts=conflicts, safety=safety, raw_text=raw_text,
        verifier_ran=verification is not None,
        checks=check_stats(extraction, verification, text, items, conflicts),
    )


@app.post("/api/handoff", response_model=HandoffResponse)
async def handoff(request: Request, body: HandoffRequest):
    limiter.check(request)
    result = build_handoff(body)
    log.info("handoff ok", extra={"triage": result.triage})
    return result


app.mount("/samples", StaticFiles(directory=config.SAMPLES_DIR), name="samples")
app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(config.STATIC_DIR / "index.html")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(config.STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json")
