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
from typing import Any, Optional

from .config import LOW_CONFIDENCE
from .models import CheckStats, Conflict, GxExtraction, GxVerification, ReviewItem, Status
from .rules import lookup_drug

_STATUS_RANK = {"verified": 0, "needs_confirmation": 1, "unverified": 2, "conflict": 3}


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _is_input_source(source: str) -> bool:
    return (source or "").strip().lower().startswith(("image", "audio", "text"))


def _worse(a: Status, b: Status) -> Status:
    return a if _STATUS_RANK[a] >= _STATUS_RANK[b] else b


def _quote_in_source(quote: str, source: str, text: str, transcript: str) -> Optional[bool]:
    """True/False when we can check the quote; None when the source is an image."""
    src = (source or "").lower()
    q = _squash(quote)
    if not q:
        return False
    if src.startswith("text"):
        return q in _squash(text)
    if src.startswith("audio"):
        return q in _squash(transcript) if transcript else None
    return None


def build_review(ex: GxExtraction, ver: Optional[GxVerification], text: str,
                 pending: bool = False) -> tuple[list[ReviewItem], list[Conflict]]:
    """pending=True: the auditor is still running (early preview), so no 'unavailable' note."""
    transcript = ex.audio_transcript or ""
    verdicts = {v.item_path.replace(" ", ""): v for v in (ver.verdicts if ver else [])}
    items: list[ReviewItem] = []

    def finish(item: ReviewItem, path: str, quote: Optional[str], source: Optional[str]) -> ReviewItem:
        status: Status = "verified" if ver else "needs_confirmation"
        if not ver and not pending:
            item.notes.append("Independent check unavailable. Please confirm.")
        if item.confidence is not None and item.confidence < LOW_CONFIDENCE:
            status = _worse(status, "needs_confirmation")
            item.notes.append(f"Low confidence ({item.confidence:.0%}).")
        if quote is not None and source is not None:
            ok = _quote_in_source(quote, source, text, transcript)
            if ok is False:
                status = _worse(status, "needs_confirmation")
                item.notes.append("Evidence quote not found word-for-word in the source.")
        v = verdicts.get(path)
        if v is None and path == "patient":
            order = ["supported", "partially_supported", "unsupported", "contradicted"]
            pv = [x for k, x in verdicts.items() if k.startswith("patient")]
            v = max(pv, key=lambda x: order.index(x.verdict)) if pv else None
        if ver and v is None:
            status = _worse(status, "needs_confirmation")
            item.notes.append("Not checked by the auditor.")
        elif v is not None:
            if v.verdict == "partially_supported":
                status = _worse(status, "needs_confirmation")
                item.notes.append(f"Auditor: {v.correction or v.reason}")
            elif v.verdict == "unsupported":
                status = _worse(status, "unverified")
                item.notes.append(f"Auditor could not find this in the inputs: {v.reason}")
            elif v.verdict == "contradicted":
                status = _worse(status, "conflict")
                item.notes.append(f"Auditor found a contradiction: {v.reason}")
        item.status = status
        return item

    p = ex.patient
    pd = p.model_dump()
    label = ", ".join(x for x in [p.name or "Name not given",
                                  f"{p.age_years:g} yrs" if p.age_years is not None else "age not given",
                                  p.sex] if x)
    items.append(finish(ReviewItem(id="patient", category="patient", label=label, data=pd,
                                   status="verified"), "patient", None, None))

    for i, m in enumerate(ex.medications):
        drug, how = lookup_drug(m.brand_as_written, m.generic_guess)
        notes = []
        if drug is None:
            notes.append("Not in Sanket's drug dictionary. Check the name on the strip.")
        elif how == "partial":
            notes.append(f"Closest dictionary match: {drug.generic}.")
        if m.possibly_outdated:
            notes.append("From an older document. Is this still being taken?")
        generic = drug.generic if drug else m.generic_guess
        item = ReviewItem(
            id=f"med-{i}", category="medication", label=m.brand_as_written,
            detail=" · ".join(x for x in [generic, m.dose, m.frequency] if x),
            data={"brand": m.brand_as_written, "generic": generic, "dose": m.dose, "frequency": m.frequency,
                  "possibly_outdated": bool(m.possibly_outdated)},
            source=m.source, evidence_quote=m.evidence_quote, confidence=m.confidence,
            status="verified", notes=notes, high_alert=bool(drug and drug.high_alert))
        item = finish(item, f"medications[{i}]", m.evidence_quote, m.source)
        if drug is None or m.possibly_outdated:
            item.status = _worse(item.status, "needs_confirmation")
        items.append(item)

    for i, a in enumerate(ex.allergies):
        items.append(finish(ReviewItem(
            id=f"allergy-{i}", category="allergy", label=a.substance, detail=a.reaction,
            data={"substance": a.substance, "reaction": a.reaction}, source=a.source,
            evidence_quote=a.evidence_quote, confidence=a.confidence, status="verified", high_alert=True),
            f"allergies[{i}]", a.evidence_quote, a.source))

    for i, c in enumerate(ex.conditions):
        items.append(finish(ReviewItem(
            id=f"condition-{i}", category="condition", label=c.name, data={"name": c.name},
            source=c.source, evidence_quote=c.evidence_quote, confidence=c.confidence, status="verified"),
            f"conditions[{i}]", c.evidence_quote, c.source))

    for i, s in enumerate(ex.symptoms):
        items.append(finish(ReviewItem(
            id=f"symptom-{i}", category="symptom", label=s.name,
            detail=f"since {s.onset_time}" if s.onset_time else None,
            data={"name": s.name, "onset_time": s.onset_time}, source=s.source,
            evidence_quote=s.evidence_quote, confidence=s.confidence, status="verified"),
            f"symptoms[{i}]", s.evidence_quote, s.source))

    for i, v in enumerate(ex.vitals):
        items.append(finish(ReviewItem(
            id=f"vital-{i}", category="vital", label=v.kind.replace("_", " "), detail=f"{v.value:g}",
            data={"kind": v.kind, "value": v.value}, source=v.source, evidence_quote=v.evidence_quote,
            status="verified"), f"vitals[{i}]", v.evidence_quote, v.source))

    if ver:
        for i, miss in enumerate(ver.missed_items):
            items.append(ReviewItem(
                id=f"missed-{i}", category="missed", label=miss.description, detail=miss.category,
                data={"category": miss.category, "description": miss.description}, source=miss.source,
                evidence_quote=miss.quote, status="needs_confirmation",
                notes=["The auditor thinks the first pass missed this. Add it if correct."]))

    conflicts: list[Conflict] = []
    seen = set()
    for cf in list(ex.conflicts) + (list(ver.additional_conflicts) if ver else []):
        # A conflict is two inputs disagreeing. "Medical knowledge" (e.g. a drug-allergy clash) is the
        # rules engine's job, so anything not sourced from two real inputs is dropped.
        if not (_is_input_source(cf.side_a_source) and _is_input_source(cf.side_b_source)):
            continue
        key = (_squash(cf.field), _squash(cf.side_a)[:40], _squash(cf.side_b)[:40])
        if key in seen:
            continue
        seen.add(key)
        conflicts.append(Conflict(id=f"conflict-{len(conflicts)}", **cf.model_dump()))
    return items, conflicts


def check_stats(ex: GxExtraction, ver: Optional[GxVerification], text: str,
                items: list[ReviewItem], conflicts: list[Conflict]) -> CheckStats:
    """Counts per verification layer, shown in the 'How Sanket checked this' panel."""
    transcript = ex.audio_transcript or ""
    facts: list[Any] = [*ex.medications, *ex.allergies, *ex.conditions, *ex.symptoms, *ex.vitals]
    matched = missing = image_only = 0
    for f in facts:
        ok = _quote_in_source(f.evidence_quote, f.source, text, transcript)
        if ok is True:
            matched += 1
        elif ok is False:
            missing += 1
        else:
            image_only += 1
    order = ["supported", "partially_supported", "unsupported", "contradicted"]
    verdicts = dict.fromkeys(order, 0)
    patient_worst = None  # patient.name, patient.age_years... count as one fact
    for v in (ver.verdicts if ver else []):
        if v.item_path.replace(" ", "").startswith("patient"):
            if patient_worst is None or order.index(v.verdict) > order.index(patient_worst):
                patient_worst = v.verdict
        else:
            verdicts[v.verdict] += 1
    if patient_worst:
        verdicts[patient_worst] += 1
    known = sum(1 for m in ex.medications if lookup_drug(m.brand_as_written, m.generic_guess)[0] is not None)
    return CheckStats(
        facts=len(facts) + 1,  # + the patient record
        quotes_matched=matched, quotes_missing=missing, quotes_image=image_only,
        auditor_ran=ver is not None, verdicts=verdicts,
        missed=len(ver.missed_items) if ver else 0, conflicts=len(conflicts),
        meds_total=len(ex.medications), meds_known=known,
        to_confirm=sum(1 for it in items if it.status != "verified") + len(conflicts),
    )
