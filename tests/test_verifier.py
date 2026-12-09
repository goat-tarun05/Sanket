"""Verifier: how each auditor verdict, the evidence check and confidence set an item's status."""
from app.models import GxVerdict, GxVerification
from app.verifier import VERDICT_ORDER, build_review, check_stats
from tests.fakes import VOICE, case2_extraction, case2_verification


def _verdict(path: str, verdict: str, reason: str = "reason", correction: str | None = None) -> GxVerdict:
    return GxVerdict(item_path=path, verdict=verdict, found_quote=None, correction=correction, reason=reason)


def _verification(*verdicts: GxVerdict) -> GxVerification:
    return GxVerification(verdicts=list(verdicts), missed_items=[], additional_conflicts=[],
                          overall_reliability="medium")


def _item(items, item_id):
    return next(item for item in items if item.id == item_id)


def test_contradicted_verdict_makes_a_conflict():
    ver = _verification(_verdict("allergies[0]", "contradicted", reason="text says no allergies"))
    items, _ = build_review(case2_extraction(), ver, VOICE)
    allergy = _item(items, "allergy-0")
    assert allergy.status == "conflict"
    assert "Auditor found a contradiction: text says no allergies" in allergy.notes


def test_unsupported_verdict_marks_item_unverified():
    ver = _verification(_verdict("conditions[0]", "unsupported", reason="not in any input"))
    items, _ = build_review(case2_extraction(), ver, VOICE)
    condition = _item(items, "condition-0")
    assert condition.status == "unverified"
    assert "Auditor could not find this in the inputs: not in any input" in condition.notes


def test_partially_supported_verdict_shows_the_correction():
    ver = _verification(_verdict("medications[1]", "partially_supported", reason="smudged", correction="Dolo 500?"))
    items, _ = build_review(case2_extraction(), ver, VOICE)
    dolo = _item(items, "med-1")
    assert dolo.status == "needs_confirmation"
    assert "Auditor: Dolo 500?" in dolo.notes


def test_item_the_auditor_skipped_needs_confirmation():
    items, _ = build_review(case2_extraction(), _verification(), VOICE)
    dolo = _item(items, "med-1")
    assert dolo.status == "needs_confirmation"
    assert "Not checked by the auditor." in dolo.notes


def test_a_worse_verdict_is_never_softened_by_a_better_check():
    # Low confidence asks for confirmation, but a contradiction must still win.
    ver = _verification(_verdict("medications[2]", "contradicted"))
    items, _ = build_review(case2_extraction(), ver, VOICE)
    assert _item(items, "med-2").status == "conflict"


def test_patient_takes_the_worst_verdict_of_its_fields():
    ver = _verification(_verdict("patient.name", "supported"), _verdict("patient.age_years", "unsupported"))
    items, _ = build_review(case2_extraction(), ver, VOICE)
    assert _item(items, "patient").status == "unverified"


def test_without_the_auditor_everything_needs_confirmation():
    items, _ = build_review(case2_extraction(), None, VOICE)
    assert all(item.status != "verified" for item in items)
    assert all("Independent check unavailable. Please confirm." in item.notes for item in items)


def test_pending_preview_has_no_unavailable_note():
    items, _ = build_review(case2_extraction(), None, VOICE, pending=True)
    assert not any("Independent check unavailable. Please confirm." in item.notes for item in items)


def test_check_stats_counts_patient_fields_once():
    ver = _verification(_verdict("patient.name", "supported"), _verdict("patient.sex", "contradicted"),
                        _verdict("medications[0]", "supported"))
    extraction = case2_extraction()
    items, conflicts = build_review(extraction, ver, VOICE)
    stats = check_stats(extraction, ver, VOICE, items, conflicts)
    assert list(stats.verdicts) == VERDICT_ORDER
    assert stats.verdicts == {"supported": 1, "partially_supported": 0, "unsupported": 0, "contradicted": 1}


def test_case2_full_review_is_stable():
    items, conflicts = build_review(case2_extraction(), case2_verification(), VOICE)
    assert [item.id for item in items][:3] == ["patient", "med-0", "med-1"]
    assert items[-1].id == "missed-0" and items[-1].status == "needs_confirmation"
    assert len(conflicts) == 1
