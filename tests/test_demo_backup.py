"""The labelled demo backup: exact demo inputs only, only when Gemini fails, always labelled."""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app import demo_cache, gemini_client, main
from app.config import SAMPLES_DIR
from app.gemini_client import GeminiUnavailableError
from scripts.record_demo_cache import case_inputs

CASES = json.loads((SAMPLES_DIR / "index.json").read_text(encoding="utf-8"))["cases"]


def files_for(case):
    images, _, text = case_inputs(case)
    return ([("images", (n, b, "image/jpeg")) for n, b in zip(case["images"], images, strict=True)], text)


@pytest.fixture
def down(monkeypatch):
    async def boom(*args):
        raise GeminiUnavailableError("down")

    monkeypatch.setattr(gemini_client, "extract", boom)
    monkeypatch.setattr(gemini_client, "verify", boom)
    main.limiter.hits.clear()
    return TestClient(main.app)


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_every_demo_case_has_a_matching_backup(case):
    images, audio, text = case_inputs(case)
    backup = demo_cache.find(demo_cache.fingerprint(images, audio, text))
    assert backup is not None and backup.case_id == case["id"] and backup.verification is not None


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_backup_gives_the_expected_triage(down, case):
    files, text = files_for(case)
    body = down.post("/api/analyze", data={"text": text}, files=files).json()
    expected = json.loads((SAMPLES_DIR / case["id"] / "case.json").read_text(encoding="utf-8"))["expected"]
    assert body["demo_backup"]["case_id"] == case["id"]
    assert body["safety"]["triage"] == expected["triage"]


def test_changed_input_never_uses_backup(down):
    files, text = files_for(CASES[0])
    r = down.post("/api/analyze", data={"text": text + " (edited)"}, files=files)
    assert r.status_code == 503 and "112" in r.json()["detail"]


def test_backup_is_not_used_when_gemini_works(monkeypatch):
    from tests.fakes import case2_extraction, case2_verification

    async def ok_extract(media, text):
        return case2_extraction()

    async def ok_verify(media, text, ex):
        return case2_verification()

    monkeypatch.setattr(gemini_client, "extract", ok_extract)
    monkeypatch.setattr(gemini_client, "verify", ok_verify)
    main.limiter.hits.clear()
    files, text = files_for(CASES[0])
    body = TestClient(main.app).post("/api/analyze", data={"text": text}, files=files).json()
    assert body["demo_backup"] is None and body["verifier_ran"] is True


def test_slow_gemini_on_demo_input_streams_the_backup(monkeypatch):
    async def slow(*args):
        await asyncio.sleep(5)

    monkeypatch.setattr(gemini_client, "extract", slow)
    monkeypatch.setattr(demo_cache, "DEADLINE_S", 0.05)
    main.limiter.hits.clear()
    files, text = files_for(CASES[1])
    r = TestClient(main.app).post("/api/analyze?stream=true", data={"text": text}, files=files)
    phases = [json.loads(line) for line in r.text.splitlines() if line.strip()]
    assert [p["phase"] for p in phases] == ["verified"]
    assert phases[0]["data"]["demo_backup"]["case_id"] == CASES[1]["id"]


def test_backup_can_be_switched_off(down, monkeypatch):
    monkeypatch.setattr(demo_cache, "ENABLED", False)
    files, text = files_for(CASES[0])
    assert down.post("/api/analyze", data={"text": text}, files=files).status_code == 503
