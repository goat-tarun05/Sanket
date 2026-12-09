"""Security middleware and upload validation."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from . import config

CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; script-src 'self'; "
       "style-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
       "form-action 'self'")

IMAGE_SIGNATURES = {
    "image/jpeg": [b"\xff\xd8\xff"],
    "image/png": [b"\x89PNG\r\n\x1a\n"],
    "image/webp": [b"RIFF"],
}
AUDIO_TYPES = {"audio/wav", "audio/x-wav", "audio/wave", "audio/mpeg", "audio/mp3", "audio/ogg",
               "audio/flac", "audio/aac"}


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > config.MAX_REQUEST_BYTES:
            return JSONResponse({"detail": "Upload too large."}, status_code=413)
        response = await call_next(request)
        h = response.headers
        h["Content-Security-Policy"] = CSP
        h["X-Content-Type-Options"] = "nosniff"
        h["Referrer-Policy"] = "no-referrer"
        h["X-Frame-Options"] = "DENY"
        h["Permissions-Policy"] = "microphone=(self), camera=(self), geolocation=()"
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith("/api/"):
            h["Cache-Control"] = "no-store"
        elif request.url.path.startswith("/static/"):
            h["Cache-Control"] = "public, max-age=3600"
        return response


class RateLimiter:
    """Small in-memory sliding-window limiter (per instance), enough for a demo.

    Idle addresses are dropped once a minute, and the table is capped, so a flood of
    spoofed addresses can't grow memory without bound.
    """

    WINDOW_S = 60.0
    MAX_TRACKED = 10_000

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.hits: dict[str, deque] = defaultdict(deque)
        self._last_prune = time.monotonic()

    def prune(self, now: float) -> None:
        stale = [ip for ip, q in self.hits.items() if not q or now - q[-1] > self.WINDOW_S]
        for ip in stale:
            del self.hits[ip]
        if len(self.hits) > self.MAX_TRACKED:  # still too many live keys: keep the most recent
            keep = sorted(self.hits, key=lambda ip: self.hits[ip][-1], reverse=True)[: self.MAX_TRACKED]
            self.hits = defaultdict(deque, {ip: self.hits[ip] for ip in keep})
        self._last_prune = now

    def check(self, request: Request) -> None:
        fwd = request.headers.get("x-forwarded-for", "")
        ip = fwd.split(",")[0].strip() or (request.client.host if request.client else "unknown")
        now = time.monotonic()
        if now - self._last_prune > self.WINDOW_S or len(self.hits) > self.MAX_TRACKED:
            self.prune(now)
        q = self.hits[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            raise HTTPException(429, "Too many requests. Please wait a minute and try again.")
        q.append(now)


def check_image(data: bytes, mime: str, name: str) -> str:
    sigs = IMAGE_SIGNATURES.get(mime)
    if not sigs:
        raise HTTPException(400, f"{name}: only JPEG, PNG or WebP photos are accepted.")
    if len(data) > config.MAX_IMAGE_BYTES:
        raise HTTPException(400, f"{name}: photo is larger than 8 MB.")
    if not any(data.startswith(s) for s in sigs) or (mime == "image/webp" and data[8:12] != b"WEBP"):
        raise HTTPException(400, f"{name}: file content is not a valid {mime.split('/')[1].upper()} image.")
    return mime


def check_audio(data: bytes, mime: str) -> str:
    mime = (mime or "").split(";")[0].strip().lower()
    if mime not in AUDIO_TYPES:
        raise HTTPException(400, "Voice note must be WAV, MP3, OGG, FLAC or AAC.")
    if len(data) > config.MAX_AUDIO_BYTES:
        raise HTTPException(400, "Voice note is larger than 10 MB.")
    if mime in {"audio/wav", "audio/x-wav", "audio/wave"}:
        if not (data[:4] == b"RIFF" and data[8:12] == b"WAVE"):
            raise HTTPException(400, "Voice note is not a valid WAV file.")
        return "audio/wav"
    return {"audio/mp3": "audio/mpeg"}.get(mime, mime)
