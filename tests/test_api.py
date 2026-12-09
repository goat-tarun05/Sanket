import json

import pytest
from fastapi.testclient import TestClient

from app import gemini_client, main
from app.gemini_client import GeminiUnavailableError
from app.verifier import build_review
from tests.fakes import VOICE, case2_extraction, case2_verification

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
WAV = b"RIFF" + b"\x00" * 4 + b"WAVEfmt " + b"\x00" * 40


@pytest.fixture
def client(monkeypatch):
    async def fake_extract(media, text):
        return case2_extraction()

    async def fake_verify(media, text, ex):
        return case2_verification()

    monkeypatch.setattr(gemini_client, "extract", fake_extract)
    monkeypatch.setattr(gemini_client, "verify", fake_verify)
    main.limiter.hits.clear()
    return TestClient(main.app)


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_index_has_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


def test_analyze_requires_input(client):
    r = client.post("/api/analyze", data={"text": ""})
    assert r.status_code == 400


def test_analyze_rejects_fake_image(client):
    r = client.post("/api/analyze", files={"images": ("x.png", b"not really a png", "image/png")})
    assert r.status_code == 400 and "valid" in r.json()["detail"]


def test_analyze_rejects_wrong_image_type(client):
    r = client.post("/api/analyze", files={"images": ("x.gif", b"GIF89a....", "image/gif")})
    assert r.status_code == 400


def test_analyze_rejects_bad_audio(client):
    r = client.post("/api/analyze", files={"audio": ("v.exe", b"MZ....", "application/octet-stream")})
    assert r.status_code == 400


def test_analyze_rejects_long_text(client):
    assert client.post("/api/analyze", data={"text": "a" * 5000}).status_code == 400


def test_analyze_full_flow(client):
    r = client.post("/api/analyze", data={"text": VOICE},
                    files=[("images", ("a.png", PNG, "image/png")), ("audio", ("v.wav", WAV, "audio/wav"))])
    assert r.status_code == 200, r.text
    body = r.json()
    status = {i["id"]: i["status"] for i in body["items"]}
    assert status["med-0"] == "verified"                 # Augmentin
    assert status["med-2"] == "needs_confirmation"       # Ascoril: unknown + low confidence
    assert status["med-3"] == "needs_confirmation"       # Thyronorm from an old document
    assert status["symptom-1"] == "needs_confirmation"   # quote not found in typed text
    assert any(i["category"] == "missed" for i in body["items"])
    assert len(body["conflicts"]) == 1
    assert body["safety"]["triage"] == "AMBER"
    assert any(h["severity"] == "critical" for h in body["safety"]["interactions"])
    c = body["checks"]
    assert c["auditor_ran"] and c["quotes_missing"] >= 1 and c["missed"] >= 1
    assert c["meds_known"] < c["meds_total"]             # Ascoril is not in the dictionary
    assert c["to_confirm"] == sum(1 for i in body["items"] if i["status"] != "verified") + len(body["conflicts"])
    assert sum(c["verdicts"].values()) <= c["facts"]     # patient sub-fields count once
    assert c["quotes_matched"] + c["quotes_missing"] + c["quotes_image"] == c["facts"] - 1


def test_extraction_failure_returns_503(client, monkeypatch):
    async def boom(media, text):
        raise GeminiUnavailableError("down")

    monkeypatch.setattr(gemini_client, "extract", boom)
    r = client.post("/api/analyze", data={"text": "fever"})
    assert r.status_code == 503 and "112" in r.json()["detail"]


def test_verifier_failure_fails_safe(client, monkeypatch):
    async def boom(media, text, ex):
        raise GeminiUnavailableError("down")

    monkeypatch.setattr(gemini_client, "verify", boom)
    body = client.post("/api/analyze", data={"text": VOICE}).json()
    assert body["verifier_ran"] is False
    assert all(i["status"] != "verified" for i in body["items"])


def _phases(r):
    return [json.loads(line) for line in r.text.splitlines() if line.strip()]


def test_stream_sends_first_look_then_verified(client):
    r = client.post("/api/analyze?stream=true", data={"text": VOICE},
                    files=[("images", ("a.png", PNG, "image/png"))])
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
    first, final = _phases(r)
    assert first["phase"] == "extracted" and final["phase"] == "verified"
    assert first["data"]["verifier_pending"] is True and first["data"]["checks"] is None
    assert all(i["status"] != "verified" for i in first["data"]["items"])  # nothing verified early
    assert first["data"]["safety"]["triage"] == "AMBER"                   # rules run on the first look
    assert final["data"]["verifier_pending"] is False and final["data"]["verifier_ran"] is True
    assert any(i["status"] == "verified" for i in final["data"]["items"])


def test_stream_verifier_failure_fails_safe(client, monkeypatch):
    async def boom(media, text, ex):
        raise GeminiUnavailableError("down")

    monkeypatch.setattr(gemini_client, "verify", boom)
    final = _phases(client.post("/api/analyze?stream=true", data={"text": VOICE}))[-1]
    assert final["phase"] == "verified" and final["data"]["verifier_ran"] is False
    assert all(i["status"] != "verified" for i in final["data"]["items"])


def test_stream_unexpected_error_is_reported_in_stream(client, monkeypatch):
    async def crash(media, text, ex):
        raise RuntimeError("bug")

    monkeypatch.setattr(gemini_client, "verify", crash)
    phases = _phases(client.post("/api/analyze?stream=true", data={"text": VOICE}))
    assert [p["phase"] for p in phases] == ["extracted", "error"] and "112" in phases[1]["detail"]


def test_stream_extraction_failure_is_plain_503(client, monkeypatch):
    async def boom(media, text):
        raise GeminiUnavailableError("down")

    monkeypatch.setattr(gemini_client, "extract", boom)
    r = client.post("/api/analyze?stream=true", data={"text": "fever"})
    assert r.status_code == 503 and "112" in r.json()["detail"]


def test_medical_knowledge_conflict_is_filtered_out():
    from app.models import GxConflict

    ex = case2_extraction()
    ex.conflicts.append(GxConflict(
        field="medication safety", side_a="Augmentin is a penicillin-class antibiotic",
        side_a_source="medical knowledge", side_b="Patient has a documented allergy to Penicillin",
        side_b_source="image:1"))
    ver = case2_verification()
    ver.additional_conflicts.append(GxConflict(
        field="drug interaction", side_a="Warfarin", side_a_source="Image:1",
        side_b="Combiflam raises bleeding risk", side_b_source="pharmacology"))
    _, conflicts = build_review(ex, ver, VOICE)
    assert [c.field for c in conflicts] == ["allergies"]   # only the real text-vs-photo conflict stays


def test_review_without_verifier_needs_confirmation():
    items, _ = build_review(case2_extraction(), None, VOICE)
    assert all(i.status != "verified" for i in items)


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(main.limiter, "per_minute", 2)
    codes = [client.post("/api/analyze", data={"text": "x"}).status_code for _ in range(3)]
    assert codes[-1] == 429


def test_handoff_uses_only_confirmed_items(client):
    req = {
        "patient": {"name": "Sunita Sharma", "age_years": 45, "sex": "F"},
        "medications": [{"brand": "Dolo 650", "generic": "paracetamol", "dose": "650 mg", "frequency": "SOS"}],
        "allergies": [{"substance": "Penicillin", "reaction": "rash"}],
        "conditions": ["hypothyroidism"], "symptoms": ["fever"], "vitals": [],
        "resolved_notes": ["allergies: confirmed penicillin"], "situation_summary": "Fever.",
        "raw_text": "",
    }
    r = client.post("/api/handoff", json=req)
    assert r.status_code == 200, r.text
    body = r.json()
    text = str(body["sbar"])
    assert "Augmentin" not in text and "Dolo 650" in text and "Penicillin" in text
    assert body["qr_svg"].lstrip().startswith("<svg")
    kinds = {e["resource"]["resourceType"] for e in body["fhir"]["entry"]}
    assert {"Patient", "MedicationStatement", "AllergyIntolerance", "Condition"} <= kinds


def test_handoff_marks_medicines_from_older_documents(client):
    req = {"patient": {"sex": "F", "age_years": 45},
           "medications": [{"brand": "Cap Clindamycin 300 mg", "possibly_outdated": True},
                           {"brand": "Tab Augmentin 625"}]}
    body = client.post("/api/handoff", json=req).json()
    lines = [x for x in body["sbar"]["background"] if x.startswith("Medicine:")]
    assert lines[0].endswith("[from older doc]") and "[from older doc]" not in lines[1]
    statuses = [e["resource"]["status"] for e in body["fhir"]["entry"]
                if e["resource"]["resourceType"] == "MedicationStatement"]
    assert statuses == ["unknown", "active"]


def test_review_passes_outdated_flag_to_the_ui():
    items, _ = build_review(case2_extraction(), case2_verification(), VOICE)
    meds = {i.label: i.data["possibly_outdated"] for i in items if i.category == "medication"}
    assert True in meds.values() and False in meds.values()


def test_handoff_lists_each_condition_once(client):
    req = {"patient": {"sex": "F"}, "conditions": ["Hypothyroidism", "hypothyroidism ", "Asthma"],
           "symptoms": ["fever", "Fever", "cough"]}
    body = client.post("/api/handoff", json=req).json()
    assert "Conditions: Hypothyroidism, Asthma" in body["sbar"]["background"]
    assert "Symptoms: fever, cough" in body["sbar"]["situation"]
    conds = [e for e in body["fhir"]["entry"] if e["resource"]["resourceType"] == "Condition"]
    assert len(conds) == 2


def test_handoff_recomputes_safety(client):
    req = {"patient": {"sex": "M", "age_years": 68}, "medications": [{"brand": "Uniwarfin"}],
           "symptoms": ["head injury"]}
    body = client.post("/api/handoff", json=req).json()
    assert body["triage"] == "RED"


def test_handoff_validates_input(client):
    r = client.post("/api/handoff", json={"patient": {"age_years": 500}})
    assert r.status_code == 422
