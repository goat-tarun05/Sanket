"""Handoff builder: FHIR vitals use the right LOINC codes, the QR summary is capped, the SBAR card is typed."""
import pytest

from app.handoff import LOINC, LOINC_SYSTEM, QR_MAX_CHARS, _qr_summary, build_handoff
from app.models import HandoffRequest, SbarCard

ALL_VITALS = {
    "blood_sugar_mg_dl": (54, "2339-0", "mg/dL"),
    "bp_systolic": (190, "8480-6", "mm[Hg]"),
    "bp_diastolic": (125, "8462-4", "mm[Hg]"),
    "temperature_f": (103.1, "8310-5", "[degF]"),
    "temperature_c": (39.5, "8310-5", "Cel"),
    "spo2_percent": (89, "59408-5", "%"),
    "pulse_bpm": (118, "8867-4", "/min"),
}


def _observations(request: HandoffRequest) -> dict[str, dict]:
    bundle = build_handoff(request).fhir
    return {entry["resource"]["valueQuantity"]["value"]: entry["resource"]
            for entry in bundle["entry"] if entry["resource"]["resourceType"] == "Observation"}


def test_loinc_table_covers_every_vital_kind_gemini_can_return():
    assert set(LOINC) == set(ALL_VITALS)


@pytest.mark.parametrize("kind", sorted(ALL_VITALS))
def test_each_vital_gets_its_loinc_code_and_unit(kind):
    value, code, unit = ALL_VITALS[kind]
    request = HandoffRequest(patient={"sex": "M"}, vitals=[{"kind": kind, "value": value}])
    observation = _observations(request)[value]
    assert observation["status"] == "preliminary"
    assert observation["valueQuantity"]["unit"] == unit
    assert observation["code"]["coding"] == [{"system": LOINC_SYSTEM, "code": code, "display": LOINC[kind][1]}]


def test_unknown_vital_kind_has_no_loinc_coding():
    request = HandoffRequest(patient={"sex": "M"}, vitals=[{"kind": "respiratory_rate", "value": 30}])
    observation = _observations(request)[30]
    assert observation["code"] == {"text": "respiratory_rate"}


def test_all_seven_vitals_appear_in_the_sbar_background():
    request = HandoffRequest(patient={"sex": "F"},
                             vitals=[{"kind": kind, "value": value} for kind, (value, _, _) in ALL_VITALS.items()])
    background = build_handoff(request).sbar.background
    assert sum(line.startswith("Vitals: ") for line in background) == len(ALL_VITALS)


def test_qr_summary_is_cut_to_the_limit():
    long_line = "x" * 900
    sbar = SbarCard(situation=[long_line], background=[long_line], assessment=[], recommendation=["call 112"])
    summary = _qr_summary("RED", sbar)
    assert len(summary) == QR_MAX_CHARS
    assert summary.startswith("SANKET HANDOFF\nTRIAGE: RED\n[S] ")


def test_short_qr_summary_is_not_cut():
    sbar = SbarCard(situation=["a"], background=["b"], assessment=["c"], recommendation=["d"])
    assert _qr_summary("GREEN", sbar) == "SANKET HANDOFF\nTRIAGE: GREEN\n[S] a\n[B] b\n[A] c\n[R] d"


def test_a_very_long_handoff_still_produces_a_qr_code():
    request = HandoffRequest(patient={"sex": "F"}, situation_summary="y" * 1500,
                             resolved_notes=[f"note {n} " + "z" * 100 for n in range(20)])
    result = build_handoff(request)
    assert result.qr_svg.startswith("<svg") and "Handoff QR code" in result.qr_svg


def test_sbar_card_has_exactly_the_four_sections():
    result = build_handoff(HandoffRequest(patient={"sex": "M"}))
    assert isinstance(result.sbar, SbarCard)
    assert list(result.model_dump()["sbar"]) == ["situation", "background", "assessment", "recommendation"]
    assert result.sbar.recommendation[-1] == "Emergency: 112 · Ambulance: 108"
