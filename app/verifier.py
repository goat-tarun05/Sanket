"""Merge Gemini's extraction with its independent audit and deterministic checks.

Verification layers that end up on each item:
  1. Schema guard: the extraction already parsed into strict Pydantic models.
  2. Evidence check (deterministic): a quote said to come from typed text or the
     transcript must really appear there.
  3. Gemini audit: supported / partially_supported / unsupported / contradicted.
  4. Dictionary check: medicines must be recognised by the drug dictionary.
Anything not clearly verified must be confirmed by a person before handoff.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .config import LOW_CONFIDENCE
from .models import (
    CheckStats,
    Conflict,
    GxAllergy,
    GxCondition,
    GxExtraction,
    GxMedication,
    GxSymptom,
    GxVerdict,
    GxVerification,
    GxVital,
    ReviewItem,
    Status,
)
from .rules import lookup_drug

Fact = GxMedication | GxAllergy | GxCondition | GxSymptom | GxVital

STATUS_RANK: dict[str, int] = {"verified": 0, "needs_confirmation": 1, "unverified": 2, "conflict": 3}
# Auditor verdicts from best to worst.
VERDICT_ORDER = ["supported", "partially_supported", "unsupported", "contradicted"]
# What each non-supported verdict does to an item: (lowest allowed status, note template).
VERDICT_EFFECT: dict[str, tuple[Status, str]] = {
    "partially_supported": ("needs_confirmation", "Auditor: {fix}"),
    "unsupported": ("unverified", "Auditor could not find this in the inputs: {reason}"),
    "contradicted": ("conflict", "Auditor found a contradiction: {reason}"),
}
# Characters of each conflict side used to spot the same conflict reported twice.
CONFLICT_KEY_CHARS = 40
INPUT_SOURCE_PREFIXES = ("image", "audio", "text")


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _is_input_source(source: str) -> bool:
    return (source or "").strip().lower().startswith(INPUT_SOURCE_PREFIXES)


def _worse(first: Status, second: Status) -> Status:
    return first if STATUS_RANK[first] >= STATUS_RANK[second] else second


def _worst_verdict(verdicts: list[GxVerdict]) -> GxVerdict | None:
    return max(verdicts, key=lambda verdict: VERDICT_ORDER.index(verdict.verdict)) if verdicts else None


def _quote_in_source(quote: str, source: str, text: str, transcript: str) -> bool | None:
    """True/False when we can check the quote; None when the source is an image."""
    source_kind = (source or "").lower()
    squashed_quote = _squash(quote)
    if not squashed_quote:
        return False
    if source_kind.startswith("text"):
        return squashed_quote in _squash(text)
    if source_kind.startswith("audio"):
        return squashed_quote in _squash(transcript) if transcript else None
    return None


@dataclass
class ReviewContext:
    """Everything needed to grade one extracted item."""

    verification: GxVerification | None
    text: str
    transcript: str
    pending: bool
    verdicts: dict[str, GxVerdict] = field(default_factory=dict)

    @classmethod
    def create(cls, extraction: GxExtraction, verification: GxVerification | None, text: str,
               pending: bool) -> ReviewContext:
        """Index the auditor's verdicts by item path (spaces removed)."""
        verdicts = verification.verdicts if verification else []
        return cls(verification=verification, text=text, transcript=extraction.audio_transcript or "",
                   pending=pending, verdicts={verdict.item_path.replace(" ", ""): verdict for verdict in verdicts})

    def verdict_for(self, path: str) -> GxVerdict | None:
        """The auditor's verdict for an item path; the patient takes its worst field verdict."""
        if path in self.verdicts or path != "patient":
            return self.verdicts.get(path)
        return _worst_verdict([verdict for key, verdict in self.verdicts.items() if key.startswith("patient")])


def _evaluate_item_status(item: ReviewItem, context: ReviewContext, path: str,
                          quote: str | None = None, source: str | None = None) -> ReviewItem:
    """Combine confidence, the evidence check and the auditor's verdict into the item's status."""
    status: Status = "verified" if context.verification else "needs_confirmation"
    if not context.verification and not context.pending:
        item.notes.append("Independent check unavailable. Please confirm.")
    if item.confidence is not None and item.confidence < LOW_CONFIDENCE:
        status = _worse(status, "needs_confirmation")
        item.notes.append(f"Low confidence ({item.confidence:.0%}).")
    if quote is not None and source is not None and \
            _quote_in_source(quote, source, context.text, context.transcript) is False:
        status = _worse(status, "needs_confirmation")
        item.notes.append("Evidence quote not found word-for-word in the source.")
    verdict = context.verdict_for(path)
    if context.verification and verdict is None:
        status = _worse(status, "needs_confirmation")
        item.notes.append("Not checked by the auditor.")
    elif verdict is not None and verdict.verdict in VERDICT_EFFECT:
        floor, note = VERDICT_EFFECT[verdict.verdict]
        status = _worse(status, floor)
        item.notes.append(note.format(fix=verdict.correction or verdict.reason, reason=verdict.reason))
    item.status = status
    return item


def _review_patient(extraction: GxExtraction, context: ReviewContext) -> ReviewItem:
    patient = extraction.patient
    age = f"{patient.age_years:g} yrs" if patient.age_years is not None else "age not given"
    label = ", ".join(part for part in [patient.name or "Name not given", age, patient.sex] if part)
    item = ReviewItem(id="patient", category="patient", label=label, data=patient.model_dump(), status="verified")
    return _evaluate_item_status(item, context, "patient")


def _review_medication(index: int, medication: GxMedication, context: ReviewContext) -> ReviewItem:
    drug, how_matched = lookup_drug(medication.brand_as_written, medication.generic_guess)
    notes = []
    if drug is None:
        notes.append("Not in Sanket's drug dictionary. Check the name on the strip.")
    elif how_matched == "partial":
        notes.append(f"Closest dictionary match: {drug.generic}.")
    if medication.possibly_outdated:
        notes.append("From an older document. Is this still being taken?")
    generic = drug.generic if drug else medication.generic_guess
    item = ReviewItem(
        id=f"med-{index}", category="medication", label=medication.brand_as_written,
        detail=" · ".join(part for part in [generic, medication.dose, medication.frequency] if part),
        data={"brand": medication.brand_as_written, "generic": generic, "dose": medication.dose,
              "frequency": medication.frequency, "possibly_outdated": bool(medication.possibly_outdated)},
        source=medication.source, evidence_quote=medication.evidence_quote, confidence=medication.confidence,
        status="verified", notes=notes, high_alert=bool(drug and drug.high_alert))
    item = _evaluate_item_status(item, context, f"medications[{index}]", medication.evidence_quote,
                                 medication.source)
    if drug is None or medication.possibly_outdated:
        item.status = _worse(item.status, "needs_confirmation")
    return item


def _review_medications(extraction: GxExtraction, context: ReviewContext) -> list[ReviewItem]:
    return [_review_medication(index, medication, context) for index, medication in enumerate(extraction.medications)]


def _review_allergies(extraction: GxExtraction, context: ReviewContext) -> list[ReviewItem]:
    return [_evaluate_item_status(ReviewItem(
        id=f"allergy-{index}", category="allergy", label=allergy.substance, detail=allergy.reaction,
        data={"substance": allergy.substance, "reaction": allergy.reaction}, source=allergy.source,
        evidence_quote=allergy.evidence_quote, confidence=allergy.confidence, status="verified", high_alert=True),
        context, f"allergies[{index}]", allergy.evidence_quote, allergy.source)
        for index, allergy in enumerate(extraction.allergies)]


def _review_conditions(extraction: GxExtraction, context: ReviewContext) -> list[ReviewItem]:
    return [_evaluate_item_status(ReviewItem(
        id=f"condition-{index}", category="condition", label=condition.name, data={"name": condition.name},
        source=condition.source, evidence_quote=condition.evidence_quote, confidence=condition.confidence,
        status="verified"), context, f"conditions[{index}]", condition.evidence_quote, condition.source)
        for index, condition in enumerate(extraction.conditions)]


def _review_symptoms(extraction: GxExtraction, context: ReviewContext) -> list[ReviewItem]:
    return [_evaluate_item_status(ReviewItem(
        id=f"symptom-{index}", category="symptom", label=symptom.name,
        detail=f"since {symptom.onset_time}" if symptom.onset_time else None,
        data={"name": symptom.name, "onset_time": symptom.onset_time}, source=symptom.source,
        evidence_quote=symptom.evidence_quote, confidence=symptom.confidence, status="verified"),
        context, f"symptoms[{index}]", symptom.evidence_quote, symptom.source)
        for index, symptom in enumerate(extraction.symptoms)]


def _review_vitals(extraction: GxExtraction, context: ReviewContext) -> list[ReviewItem]:
    return [_evaluate_item_status(ReviewItem(
        id=f"vital-{index}", category="vital", label=vital.kind.replace("_", " "), detail=f"{vital.value:g}",
        data={"kind": vital.kind, "value": vital.value}, source=vital.source, evidence_quote=vital.evidence_quote,
        status="verified"), context, f"vitals[{index}]", vital.evidence_quote, vital.source)
        for index, vital in enumerate(extraction.vitals)]


def _review_missed(verification: GxVerification | None) -> list[ReviewItem]:
    """Facts the auditor says the first pass missed: always for a person to confirm."""
    return [ReviewItem(
        id=f"missed-{index}", category="missed", label=missed.description, detail=missed.category,
        data={"category": missed.category, "description": missed.description}, source=missed.source,
        evidence_quote=missed.quote, status="needs_confirmation",
        notes=["The auditor thinks the first pass missed this. Add it if correct."])
        for index, missed in enumerate(verification.missed_items if verification else [])]


def _collect_conflicts(extraction: GxExtraction, verification: GxVerification | None) -> list[Conflict]:
    """Conflicts from both passes, de-duplicated.

    A conflict is two inputs disagreeing. "Medical knowledge" (e.g. a drug-allergy clash) is the
    rules engine's job, so anything not sourced from two real inputs is dropped.
    """
    reported = list(extraction.conflicts) + (list(verification.additional_conflicts) if verification else [])
    conflicts: list[Conflict] = []
    seen: set[tuple[str, str, str]] = set()
    for conflict in reported:
        if not (_is_input_source(conflict.side_a_source) and _is_input_source(conflict.side_b_source)):
            continue
        key = (_squash(conflict.field), _squash(conflict.side_a)[:CONFLICT_KEY_CHARS],
               _squash(conflict.side_b)[:CONFLICT_KEY_CHARS])
        if key not in seen:
            seen.add(key)
            conflicts.append(Conflict(id=f"conflict-{len(conflicts)}", **conflict.model_dump()))
    return conflicts


def build_review(extraction: GxExtraction, verification: GxVerification | None, text: str,
                 pending: bool = False) -> tuple[list[ReviewItem], list[Conflict]]:
    """Review items and conflicts for the Verify screen.

    pending=True: the auditor is still running (early preview), so no 'unavailable' note.
    """
    context = ReviewContext.create(extraction, verification, text, pending)
    items = [_review_patient(extraction, context)]
    items += _review_medications(extraction, context)
    items += _review_allergies(extraction, context)
    items += _review_conditions(extraction, context)
    items += _review_symptoms(extraction, context)
    items += _review_vitals(extraction, context)
    items += _review_missed(verification)
    return items, _collect_conflicts(extraction, verification)


def _count_quotes(facts: list[Fact], text: str, transcript: str) -> tuple[int, int, int]:
    """(matched, missing, image-only) evidence quotes."""
    results = [_quote_in_source(fact.evidence_quote, fact.source, text, transcript) for fact in facts]
    return results.count(True), results.count(False), results.count(None)


def _count_verdicts(verification: GxVerification | None) -> dict[str, int]:
    """Verdict totals; the patient's separate fields count as one fact (their worst verdict)."""
    counts = dict.fromkeys(VERDICT_ORDER, 0)
    patient_verdicts: list[GxVerdict] = []
    for verdict in (verification.verdicts if verification else []):
        if verdict.item_path.replace(" ", "").startswith("patient"):
            patient_verdicts.append(verdict)
        else:
            counts[verdict.verdict] += 1
    worst = _worst_verdict(patient_verdicts)
    if worst:
        counts[worst.verdict] += 1
    return counts


def check_stats(extraction: GxExtraction, verification: GxVerification | None, text: str,
                items: list[ReviewItem], conflicts: list[Conflict]) -> CheckStats:
    """Counts per verification layer, shown in the 'How Sanket checked this' panel."""
    facts: list[Fact] = [*extraction.medications, *extraction.allergies, *extraction.conditions,
                         *extraction.symptoms, *extraction.vitals]
    matched, missing, image_only = _count_quotes(facts, text, extraction.audio_transcript or "")
    known = sum(1 for medication in extraction.medications
                if lookup_drug(medication.brand_as_written, medication.generic_guess)[0] is not None)
    return CheckStats(
        facts=len(facts) + 1,  # + the patient record
        quotes_matched=matched, quotes_missing=missing, quotes_image=image_only,
        auditor_ran=verification is not None, verdicts=_count_verdicts(verification),
        missed=len(verification.missed_items) if verification else 0, conflicts=len(conflicts),
        meds_total=len(extraction.medications), meds_known=known,
        to_confirm=sum(1 for item in items if item.status != "verified") + len(conflicts),
    )
