"""Sanket API: chaos in, clarity out."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import sys
import time
import uuid
from collections.abc import AsyncIterator, Awaitable
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import config, demo_cache, gemini_client
from .gemini_client import GeminiUnavailableError, MediaPart
from .handoff import build_handoff
from .models import AnalyzeResponse, GxExtraction, GxVerification, HandoffRequest, HandoffResponse
from .rules import build_report
from .security import RateLimiter, SecurityHeaders, check_audio, check_image
from .verifier import build_review, check_stats

LOG_FIELDS = ("model", "error", "request_id", "latency_ms", "triage", "items", "images", "audio")
REQUEST_ID_CHARS = 12
NDJSON = "application/x-ndjson"
STREAM_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}

AI_UNAVAILABLE = "The AI service is unavailable right now. Please try again, or call 112 if this is an emergency."
CHECK_FAILED = "The independent check failed. Please try again, or call 112 if this is an emergency."
GEMINI_ERRORS = (GeminiUnavailableError, TimeoutError)
VERSIONED_ASSETS = ("styles.css", "i18n.js", "app.js")
ASSET_VERSION_CHARS = 10
INDEX_CACHE_CONTROL = "no-cache"  # always revalidate the page, so new asset versions are picked up


class JsonFormatter(logging.Formatter):
    """One JSON object per line, so log platforms parse them as structured logs."""

    def format(self, record: logging.LogRecord) -> str:
        """Severity, message, logger name and any known extra fields."""
        payload = {"severity": record.levelname, "message": record.getMessage(), "logger": record.name}
        payload.update({key: getattr(record, key) for key in LOG_FIELDS if hasattr(record, key)})
        return json.dumps(payload)


_handler = logging.StreamHandler(sys.stdout)
_handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[_handler], force=True)
log = logging.getLogger("sanket")

app = FastAPI(title="Sanket", version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SecurityHeaders)
limiter = RateLimiter(config.RATE_LIMIT_PER_MIN)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception) -> JSONResponse:
    """Never leak internals: log the error type and return a plain message."""
    log.error("unhandled error", extra={"error": type(exc).__name__})
    return JSONResponse({"detail": "Something went wrong. Please try again."}, status_code=500)


@app.get("/health")
def health() -> dict[str, str | bool]:
    """Liveness check; also says whether a Gemini key is configured (never the key itself)."""
    return {"status": "ok", "gemini_configured": bool(config.GEMINI_API_KEY)}


# ---------------- Inputs ----------------


async def _read_upload(upload: UploadFile, limit: int) -> bytes:
    """Read at most limit + 1 bytes, so an oversized file is rejected without reading it all."""
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(400, f"{upload.filename or 'file'} is too large.")
    return data


async def _collect_media_parts(images: list[UploadFile], audio: UploadFile | None, text: str) -> list[MediaPart]:
    """Validate the text, photos and voice note; return the uploads as labelled Gemini parts."""
    if len(text) > config.MAX_TEXT_CHARS:
        raise HTTPException(400, f"Text is longer than {config.MAX_TEXT_CHARS} characters.")
    if len(images) > config.MAX_IMAGES:
        raise HTTPException(400, f"Please add at most {config.MAX_IMAGES} photos.")
    media: list[MediaPart] = []
    for number, image in enumerate(images, 1):
        data = await _read_upload(image, config.MAX_IMAGE_BYTES)
        mime = check_image(data, (image.content_type or "").lower(), f"Photo {number}")
        media.append(MediaPart(data, mime, f"image:{number}"))
    if audio:
        data = await _read_upload(audio, config.MAX_AUDIO_BYTES)
        media.append(MediaPart(data, check_audio(data, audio.content_type or ""), "audio"))
    if not media and not text:
        raise HTTPException(400, "Add a photo, a voice note or some text first.")
    return media


def _find_backup(media: list[MediaPart], text: str) -> demo_cache.Backup | None:
    """Exact demo-case inputs may fall back to a labelled saved Gemini result (see demo_cache.py)."""
    images = [part.data for part in media if part.label.startswith("image")]
    audio = next((part.data for part in media if part.label == "audio"), None)
    return demo_cache.find(demo_cache.fingerprint(images, audio, text))


# ---------------- Responses ----------------


def _ndjson_line(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False) + "\n"


async def _single_line(payload: dict[str, Any]) -> AsyncIterator[str]:
    yield _ndjson_line(payload)


def _ndjson_response(lines: AsyncIterator[str]) -> StreamingResponse:
    return StreamingResponse(lines, media_type=NDJSON, headers=STREAM_HEADERS)


def _build_response(extraction: GxExtraction, verification: GxVerification | None, text: str,
                    pending: bool = False) -> AnalyzeResponse:
    """Review items, conflicts, rules-engine safety report and check counts for the Verify screen."""
    items, conflicts = build_review(extraction, verification, text, pending=pending)
    raw_text = "\n".join(part for part in [extraction.audio_transcript, text] if part)
    safety = build_report(
        meds=[(medication.brand_as_written, medication.generic_guess) for medication in extraction.medications],
        allergies=[allergy.substance for allergy in extraction.allergies],
        symptoms=[symptom.name for symptom in extraction.symptoms],
        vitals=[(vital.kind, vital.value) for vital in extraction.vitals],
        age_years=extraction.patient.age_years, pregnant=extraction.patient.pregnant,
        raw_text=raw_text,
    )
    return AnalyzeResponse(
        detected_language=extraction.detected_language,
        transcript=extraction.audio_transcript, transcript_en=extraction.audio_translation_en,
        situation_summary=extraction.situation_summary,
        situation_summary_hi=extraction.situation_summary_hi,
        input_quality_issues=extraction.input_quality_issues,
        reliability=verification.overall_reliability if verification else "low",
        items=items, conflicts=conflicts, safety=safety, raw_text=raw_text,
        verifier_ran=verification is not None, verifier_pending=pending,
        checks=None if pending else check_stats(extraction, verification, text, items, conflicts),
    )


@dataclass
class AnalyzeRun:
    """One /api/analyze request: its inputs, the first Gemini pass and the optional demo backup."""

    request_id: str
    started: float
    text: str
    media: list[MediaPart] = field(default_factory=list)
    backup: demo_cache.Backup | None = None
    extraction: GxExtraction | None = None

    async def call[ResultT](self, operation: Awaitable[ResultT]) -> ResultT:
        """Demo inputs get a deadline so a slow Gemini never stalls a live demo."""
        if self.backup:
            return await asyncio.wait_for(operation, demo_cache.DEADLINE_S)
        return await operation

    def from_backup(self, reason: str) -> AnalyzeResponse:
        """The saved result for a demo case, labelled so the screen says it is a backup."""
        if self.backup is None:
            raise RuntimeError("no demo backup")
        log.warning("using demo backup", extra={"request_id": self.request_id, "error": reason})
        result = _build_response(self.backup.extraction, self.backup.verification, self.text)
        result.demo_backup = {"case_id": self.backup.case_id, "recorded_at": self.backup.recorded_at}
        return result

    async def verified(self) -> AnalyzeResponse:
        """Run the independent audit. Without it every item needs a person's confirmation (fail safe)."""
        if self.extraction is None:
            raise RuntimeError("the extraction must run first")
        verification = None
        try:
            verification = await self.call(gemini_client.verify(self.media, self.text, self.extraction))
        except GEMINI_ERRORS as error:
            if self.backup:
                return self.from_backup(f"verification: {type(error).__name__}")
            log.warning("verification unavailable", extra={"request_id": self.request_id, "error": str(error)})
        result = _build_response(self.extraction, verification, self.text)
        log.info("analyze ok", extra={
            "request_id": self.request_id, "triage": result.safety.triage, "items": len(result.items),
            "images": sum(part.label.startswith("image") for part in self.media),
            "audio": any(part.label == "audio" for part in self.media),
            "latency_ms": int((time.perf_counter() - self.started) * 1000)})
        return result

    async def phases(self) -> AsyncIterator[str]:
        """Phase 1: first-pass facts and the rules triage, shown while the auditor runs.
        Phase 2: the complete, independently checked result."""
        if self.extraction is None:
            raise RuntimeError("the extraction must run first")
        first = _build_response(self.extraction, None, self.text, pending=True)
        yield _ndjson_line({"phase": "extracted", "data": first.model_dump()})
        try:
            final = await self.verified()
        except Exception as error:  # headers are already sent, so report the error in-stream
            log.error("stream phase 2 failed", extra={"request_id": self.request_id, "error": type(error).__name__})
            yield _ndjson_line({"phase": "error", "detail": CHECK_FAILED})
            return
        yield _ndjson_line({"phase": "verified", "data": final.model_dump()})


# ---------------- Endpoints ----------------


@app.post("/api/analyze", response_model=AnalyzeResponse)
async def analyze(
    request: Request,
    images: list[UploadFile] | None = File(default=None),
    audio: UploadFile | None = File(default=None),
    text: str = Form(default=""),
    stream: bool = False,
) -> AnalyzeResponse | StreamingResponse:
    """Extract, verify and run the safety rules. With ?stream=true the response is NDJSON:
    an "extracted" line as soon as the first Gemini pass is done, then a "verified" line."""
    limiter.check(request)
    run = AnalyzeRun(request_id=uuid.uuid4().hex[:REQUEST_ID_CHARS], started=time.perf_counter(),
                     text=(text or "").strip())
    photos = [image for image in (images or []) if image and image.filename]
    voice_note = audio if audio and audio.filename else None
    run.media = await _collect_media_parts(photos, voice_note, run.text)
    run.backup = _find_backup(run.media, run.text)

    try:
        run.extraction = await run.call(gemini_client.extract(run.media, run.text))
    except GEMINI_ERRORS as error:
        if not run.backup:
            log.warning("extraction unavailable", extra={"request_id": run.request_id, "error": str(error)})
            raise HTTPException(503, AI_UNAVAILABLE) from error
        early = run.from_backup(f"extraction: {type(error).__name__}")
        return _ndjson_response(_single_line({"phase": "verified", "data": early.model_dump()})) if stream else early

    return _ndjson_response(run.phases()) if stream else await run.verified()


@app.post("/api/handoff", response_model=HandoffResponse)
async def handoff(request: Request, body: HandoffRequest) -> HandoffResponse:
    """Build the SBAR card, FHIR bundle and QR code from confirmed facts only."""
    limiter.check(request)
    result = build_handoff(body)
    log.info("handoff ok", extra={"triage": result.triage})
    return result


app.mount("/samples", StaticFiles(directory=config.SAMPLES_DIR), name="samples")
app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")


def _asset_version(name: str) -> str:
    """A short hash of the file's content: it changes whenever the file does."""
    content = (config.STATIC_DIR / name).read_bytes()
    return hashlib.sha256(content).hexdigest()[:ASSET_VERSION_CHARS]


def _versioned_index() -> str:
    """index.html with ?v=<hash> on each script and stylesheet link (cache busting)."""
    html = (config.STATIC_DIR / "index.html").read_text(encoding="utf-8")
    for name in VERSIONED_ASSETS:
        path = f"/static/{name}"
        html = html.replace(f'"{path}"', f'"{path}?v={_asset_version(name)}"')
    return html


INDEX_HTML = _versioned_index()


@app.get("/")
def index() -> HTMLResponse:
    """The single-page app, with versioned asset links."""
    return HTMLResponse(INDEX_HTML, headers={"Cache-Control": INDEX_CACHE_CONTROL})


@app.get("/manifest.webmanifest")
def manifest() -> FileResponse:
    """Web app manifest, served with its proper MIME type."""
    return FileResponse(config.STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json")
