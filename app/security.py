"""Security middleware and upload validation."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

from . import config

CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; script-src 'self'; "
       "style-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
       "form-action 'self'")

SECURITY_HEADERS: dict[str, str] = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "microphone=(self), camera=(self), geolocation=()",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
STATIC_CACHE_CONTROL = "public, max-age=3600"

IMAGE_SIGNATURES: dict[str, list[bytes]] = {
    "image/jpeg": [b"\xff\xd8\xff"],
    "image/png": [b"\x89PNG\r\n\x1a\n"],
    "image/webp": [b"RIFF"],
}
AUDIO_TYPES = frozenset({"audio/wav", "audio/x-wav", "audio/wave", "audio/mpeg", "audio/mp3", "audio/ogg",
                         "audio/flac", "audio/aac"})
WAV_TYPES = frozenset({"audio/wav", "audio/x-wav", "audio/wave"})
# RIFF containers (WAV, WebP) name their format in bytes 8-12.
RIFF_FORMAT_SLICE = slice(8, 12)

CallNext = Callable[[Request], Awaitable[Response]]


class SecurityHeaders(BaseHTTPMiddleware):
    """Rejects oversized requests and adds security and caching headers to every response."""

    async def dispatch(self, request: Request, call_next: CallNext) -> Response:
        """Reject oversized uploads early, then add the headers to the response."""
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > config.MAX_REQUEST_BYTES:
            return JSONResponse({"detail": "Upload too large."}, status_code=413)
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = STATIC_CACHE_CONTROL
        return response


class RateLimiter:
    """Small in-memory sliding-window limiter (per instance), enough for a demo.

    Idle addresses are dropped once a minute, and the table is capped, so a flood of
    spoofed addresses can't grow memory without bound.
    """

    WINDOW_S = 60.0
    MAX_TRACKED = 10_000

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self._last_prune = time.monotonic()

    def prune(self, now: float) -> None:
        """Forget idle addresses; if still over the cap, keep only the most recent ones."""
        stale = [address for address, times in self.hits.items() if not times or now - times[-1] > self.WINDOW_S]
        for address in stale:
            del self.hits[address]
        if len(self.hits) > self.MAX_TRACKED:
            keep = sorted(self.hits, key=lambda address: self.hits[address][-1], reverse=True)[: self.MAX_TRACKED]
            self.hits = defaultdict(deque, {address: self.hits[address] for address in keep})
        self._last_prune = now

    @staticmethod
    def client_address(request: Request) -> str:
        """The caller's address, taken only from a source the client cannot forge.

        X-Forwarded-For is ignored: its left-most entries are whatever the client sent.
        Behind a trusted edge proxy, config.CLIENT_IP_HEADER names the header that proxy
        overwrites with the real address; otherwise the TCP peer is used.
        """
        if config.CLIENT_IP_HEADER:
            edge_address = request.headers.get(config.CLIENT_IP_HEADER, "").strip()
            if edge_address:
                return edge_address
        return request.client.host if request.client else "unknown"

    def check(self, request: Request) -> None:
        """Raise 429 when this address has used up its requests for the current minute."""
        now = time.monotonic()
        if now - self._last_prune > self.WINDOW_S or len(self.hits) > self.MAX_TRACKED:
            self.prune(now)
        times = self.hits[self.client_address(request)]
        while times and now - times[0] > self.WINDOW_S:
            times.popleft()
        if len(times) >= self.per_minute:
            raise HTTPException(429, "Too many requests. Please wait a minute and try again.")
        times.append(now)


def check_image(data: bytes, mime: str, name: str) -> str:
    """Accept only non-empty JPEG, PNG or WebP files whose bytes match their declared type."""
    signatures = IMAGE_SIGNATURES.get(mime)
    if not signatures:
        raise HTTPException(400, f"{name}: only JPEG, PNG or WebP photos are accepted.")
    if not data:
        raise HTTPException(400, f"{name}: the file is empty.")
    if len(data) > config.MAX_IMAGE_BYTES:
        raise HTTPException(400, f"{name}: photo is larger than 8 MB.")
    is_webp_body = data[RIFF_FORMAT_SLICE] == b"WEBP"
    if not any(data.startswith(signature) for signature in signatures) or (mime == "image/webp" and not is_webp_body):
        raise HTTPException(400, f"{name}: file content is not a valid {mime.split('/')[1].upper()} image.")
    return mime


def check_audio(data: bytes, mime: str) -> str:
    """Accept only non-empty voice notes of a known type; returns the normalized MIME type."""
    mime = (mime or "").split(";")[0].strip().lower()
    if mime not in AUDIO_TYPES:
        raise HTTPException(400, "Voice note must be WAV, MP3, OGG, FLAC or AAC.")
    if not data:
        raise HTTPException(400, "Voice note is empty.")
    if len(data) > config.MAX_AUDIO_BYTES:
        raise HTTPException(400, "Voice note is larger than 10 MB.")
    if mime in WAV_TYPES:
        if not (data[:4] == b"RIFF" and data[RIFF_FORMAT_SLICE] == b"WAVE"):
            raise HTTPException(400, "Voice note is not a valid WAV file.")
        return "audio/wav"
    return {"audio/mp3": "audio/mpeg"}.get(mime, mime)
