"""Gemini retry/fallback order, upload checks, size limit, caching headers and rate-limiter memory."""
import asyncio
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.requests import Request

from app import config, gemini_client, main
from app.gemini_client import GeminiUnavailableError
from app.security import RateLimiter, check_audio, check_image


class Answer(BaseModel):
    ok: bool


class FakeModels:
    """Plays a script of outcomes per call: an Exception, "slow", "garbage", or a good answer."""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[str] = []

    async def generate_content(self, model, contents, config):
        self.calls.append(model)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        if step == "slow":
            await asyncio.sleep(1)
        if step == "garbage":
            return SimpleNamespace(parsed=None, text="not json")
        return SimpleNamespace(parsed=Answer(ok=True), text='{"ok": true}')


@pytest.fixture
def fake_gemini(monkeypatch):
    def install(*script):
        models = FakeModels(script)
        monkeypatch.setattr(gemini_client, "_client", lambda: SimpleNamespace(aio=SimpleNamespace(models=models)))
        monkeypatch.setattr(config, "GEMINI_MODEL", "primary")
        monkeypatch.setattr(config, "GEMINI_FALLBACK_MODEL", "fallback")
        monkeypatch.setattr(config, "GEMINI_TIMEOUT_S", 0.05)
        return models
    return install


def run(coro):
    return asyncio.run(coro)


def test_primary_success_makes_one_call(fake_gemini):
    models = fake_gemini("good")
    assert run(gemini_client._generate("sys", [], Answer, 0.0)).ok
    assert models.calls == ["primary"]


def test_api_error_falls_back_to_second_model(fake_gemini):
    models = fake_gemini(RuntimeError("503 overloaded"), "good")
    assert run(gemini_client._generate("sys", [], Answer, 0.0)).ok
    assert models.calls == ["primary", "fallback"]


def test_timeout_falls_back_to_second_model(fake_gemini):
    models = fake_gemini("slow", "good")
    assert run(gemini_client._generate("sys", [], Answer, 0.0)).ok
    assert models.calls == ["primary", "fallback"]


def test_invalid_json_is_retried(fake_gemini):
    models = fake_gemini("garbage", "good")
    assert run(gemini_client._generate("sys", [], Answer, 0.0)).ok
    assert models.calls == ["primary", "fallback"]


def test_all_attempts_fail_raises_unavailable(fake_gemini):
    models = fake_gemini(RuntimeError("429"), "slow", "garbage")
    with pytest.raises(GeminiUnavailableError):
        run(gemini_client._generate("sys", [], Answer, 0.0))
    assert models.calls == ["primary", "fallback", "primary"]


def test_missing_key_is_not_retried(monkeypatch):
    def no_key():
        raise GeminiUnavailableError("GEMINI_API_KEY is not set on the server.")
    monkeypatch.setattr(gemini_client, "_client", no_key)
    with pytest.raises(GeminiUnavailableError, match="not set"):
        run(gemini_client._generate("sys", [], Answer, 0.0))


# ---------- upload checks ----------

def test_webp_needs_the_webp_marker():
    assert check_image(b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp", "photo") == "image/webp"
    with pytest.raises(HTTPException) as e:
        check_image(b"RIFF\x00\x00\x00\x00WAVEfmt ", "image/webp", "photo")   # a WAV renamed .webp
    assert e.value.status_code == 400


def test_png_named_as_jpeg_is_rejected():
    with pytest.raises(HTTPException):
        check_image(b"\x89PNG\r\n\x1a\n....", "image/jpeg", "photo")


def test_invalid_wav_header_is_rejected():
    with pytest.raises(HTTPException, match="not a valid WAV"):
        check_audio(b"RIFF\x00\x00\x00\x00AVI LIST", "audio/wav")
    assert check_audio(b"RIFF\x00\x00\x00\x00WAVEfmt ", "audio/x-wav; codecs=1") == "audio/wav"


def test_unsupported_audio_type_is_rejected():
    with pytest.raises(HTTPException):
        check_audio(b"\x00" * 10, "video/mp4")


@pytest.mark.parametrize("mime", ["image/jpeg", "image/png", "image/webp"])
def test_empty_image_is_rejected(mime):
    with pytest.raises(HTTPException, match="empty") as error:
        check_image(b"", mime, "Photo 1")
    assert error.value.status_code == 400


@pytest.mark.parametrize("mime", ["audio/wav", "audio/mpeg", "audio/ogg"])
def test_empty_audio_is_rejected(mime):
    with pytest.raises(HTTPException, match="empty") as error:
        check_audio(b"", mime)
    assert error.value.status_code == 400


def test_empty_uploads_are_rejected_by_the_api():
    client = TestClient(main.app)
    main.limiter.hits.clear()
    photo = client.post("/api/analyze", files={"images": ("x.png", b"", "image/png")})
    assert photo.status_code == 400 and "empty" in photo.json()["detail"]
    voice = client.post("/api/analyze", files={"audio": ("v.wav", b"", "audio/wav")})
    assert voice.status_code == 400 and "empty" in voice.json()["detail"]


def test_cross_origin_isolation_headers():
    headers = TestClient(main.app).get("/").headers
    assert headers["cross-origin-opener-policy"] == "same-origin"
    assert headers["cross-origin-resource-policy"] == "same-origin"
    assert headers["permissions-policy"].startswith("microphone=(self)")


# ---------- middleware ----------

def test_oversized_request_gets_413(monkeypatch):
    monkeypatch.setattr(config, "MAX_REQUEST_BYTES", 10)
    r = TestClient(main.app).post("/api/analyze", content=b"x" * 100)
    assert r.status_code == 413


def test_cache_headers_and_no_api_schema():
    c = TestClient(main.app)
    assert c.get("/static/app.js").headers["cache-control"] == "public, max-age=3600"
    assert c.get("/samples/index.json").headers.get("cache-control") != "public, max-age=3600"
    assert c.get("/openapi.json").status_code == 404
    assert c.get("/docs").status_code == 404


# ---------- rate limiter ----------

def request_from(ip: str, headers: dict[str, str] | None = None) -> Request:
    raw = [(name.encode(), value.encode()) for name, value in (headers or {}).items()]
    return Request({"type": "http", "headers": raw, "client": (ip, 1)})


def test_spoofed_forwarded_for_cannot_dodge_the_limit(monkeypatch):
    monkeypatch.setattr(config, "CLIENT_IP_HEADER", "")
    rl = RateLimiter(per_minute=2)
    for fake in ("1.1.1.1", "2.2.2.2", "3.3.3.3"):
        if fake == "3.3.3.3":
            with pytest.raises(HTTPException):
                rl.check(request_from("10.0.0.1", {"x-forwarded-for": fake}))
        else:
            rl.check(request_from("10.0.0.1", {"x-forwarded-for": fake}))
    assert list(rl.hits) == ["10.0.0.1"]


def test_edge_proxy_header_is_used_when_configured(monkeypatch):
    monkeypatch.setattr(config, "CLIENT_IP_HEADER", "cf-connecting-ip")
    request = request_from("10.0.0.1", {"cf-connecting-ip": "203.0.113.7", "x-forwarded-for": "6.6.6.6"})
    assert RateLimiter.client_address(request) == "203.0.113.7"
    assert RateLimiter.client_address(request_from("10.0.0.1")) == "10.0.0.1"   # header missing: TCP peer


def test_edge_proxy_header_is_ignored_when_not_configured(monkeypatch):
    monkeypatch.setattr(config, "CLIENT_IP_HEADER", "")
    assert RateLimiter.client_address(request_from("10.0.0.1", {"cf-connecting-ip": "203.0.113.7"})) == "10.0.0.1"


def test_docker_image_trusts_only_the_edge_header():
    dockerfile = (config.STATIC_DIR.parent / "Dockerfile").read_text(encoding="utf-8")
    assert "CLIENT_IP_HEADER=cf-connecting-ip" in dockerfile
    assert "forwarded-allow-ips" not in dockerfile


def test_rate_limiter_blocks_after_limit():
    rl = RateLimiter(per_minute=2)
    rl.check(request_from("1.1.1.1"))
    rl.check(request_from("1.1.1.1"))
    with pytest.raises(HTTPException) as e:
        rl.check(request_from("1.1.1.1"))
    assert e.value.status_code == 429
    rl.check(request_from("2.2.2.2"))   # other addresses are unaffected


def test_rate_limiter_drops_idle_addresses():
    rl = RateLimiter(per_minute=5)
    now = time.monotonic()
    for i in range(50):
        rl.hits[f"9.9.9.{i}"].append(now - 120)   # last seen two minutes ago
    rl.hits["1.1.1.1"].append(now)
    rl.prune(now)
    assert list(rl.hits) == ["1.1.1.1"]


def test_rate_limiter_caps_tracked_addresses(monkeypatch):
    rl = RateLimiter(per_minute=5)
    monkeypatch.setattr(RateLimiter, "MAX_TRACKED", 10)
    for i in range(30):   # a burst of spoofed addresses, all active
        rl.check(request_from(f"8.8.8.{i}"))
    assert len(rl.hits) <= 11
    assert "8.8.8.29" in rl.hits   # the newest address is kept


def test_index_links_versioned_assets_and_is_revalidated():
    response = TestClient(main.app).get("/")
    assert response.headers["cache-control"] == "no-cache"
    for name in ("styles.css", "i18n.js", "app.js"):
        version = main._asset_version(name)
        assert len(version) == main.ASSET_VERSION_CHARS
        assert f'"/static/{name}?v={version}"' in response.text
    assert TestClient(main.app).get(f"/static/app.js?v={main._asset_version('app.js')}").status_code == 200
