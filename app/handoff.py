"""Build the final handoff from CONFIRMED items only. Deterministic: no AI here.

Outputs an SBAR card (Situation, Background, Assessment, Recommendation), a
FHIR R4-style bundle, and a QR code (SVG) carrying a compact text summary.
"""
from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone
from typing import Any

import segno

from .models import HandoffRequest, HandoffResponse
from .rules import build_report, lookup_drug

LOINC = {
    "blood_sugar_mg_dl": ("2339-0", "Glucose [Mass/volume] in Blood", "mg/dL"),
    "bp_systolic": ("8480-6", "Systolic blood pressure", "mm[Hg]"),
    "bp_diastolic": ("8462-4", "Diastolic blood pressure", "mm[Hg]"),
    "temperature_f": ("8310-5", "Body temperature", "[degF]"),
    "temperature_c": ("8310-5", "Body temperature", "Cel"),
    "spo2_percent": ("59408-5", "Oxygen saturation in Arterial blood by Pulse oximetry", "%"),
    "pulse_bpm": ("8867-4", "Heart rate", "/min"),
}
SEX = {"M": "male", "F": "female", "Other": "other"}
CONDITION_VER_STATUS = "http://terminology.hl7.org/CodeSystem/condition-ver-status"


def _med_line(m) -> str:
    drug, _ = lookup_drug(m.brand, m.generic)
    generic = drug.generic if drug else m.generic
    name = m.brand + (f" ({generic})" if generic and generic.lower() != m.brand.lower() else "")
    flag = " [HIGH-ALERT]" if drug and drug.high_alert else ""
    old = "[from older doc]" if m.possibly_outdated else None
    return " ".join(x for x in [name + flag, m.dose, m.frequency, old] if x)


def _fhir(req: HandoffRequest) -> dict:
    pid = f"urn:uuid:{uuid.uuid4()}"
    entries: list[dict[str, Any]] = []

    def add(resource: dict, full_url: str | None = None):
        entries.append({"fullUrl": full_url or f"urn:uuid:{uuid.uuid4()}", "resource": resource})

    patient: dict[str, Any] = {"resourceType": "Patient", "gender": SEX.get(req.patient.sex, "unknown")}
    if req.patient.name:
        patient["name"] = [{"text": req.patient.name}]
    if req.patient.age_years is not None:
        patient["extension"] = [{"url": "https://sanket.app/fhir/age-years", "valueDecimal": req.patient.age_years}]
    add(patient, pid)
    subject = {"reference": pid}
    for c in req.conditions:
        add({"resourceType": "Condition", "subject": subject, "code": {"text": c},
             "verificationStatus": {"coding": [{"system": CONDITION_VER_STATUS, "code": "provisional"}]}})
    for m in req.medications:
        # An older document can't prove the medicine is still taken, so its status is "unknown".
        add({"resourceType": "MedicationStatement", "status": "unknown" if m.possibly_outdated else "active",
             "subject": subject,
             "medicationCodeableConcept": {"text": m.brand + (f" ({m.generic})" if m.generic else "")},
             "dosage": [{"text": " ".join(x for x in [m.dose, m.frequency] if x) or "not stated"}]})
    for a in req.allergies:
        r: dict[str, Any] = {"resourceType": "AllergyIntolerance", "patient": subject, "code": {"text": a.substance},
             "criticality": "high"}
        if a.reaction:
            r["reaction"] = [{"description": a.reaction}]
        add(r)
    for v in req.vitals:
        code, display, unit = LOINC.get(v.kind, (None, v.kind, ""))
        obs: dict[str, Any] = {"resourceType": "Observation", "status": "preliminary", "subject": subject,
               "code": {"text": display}, "valueQuantity": {"value": v.value, "unit": unit}}
        if code:
            obs["code"]["coding"] = [{"system": "http://loinc.org", "code": code, "display": display}]
        add(obs)
    return {"resourceType": "Bundle", "type": "collection",
            "timestamp": datetime.now(timezone.utc).isoformat(), "entry": entries}


def _unique(items: list[str]) -> list[str]:
    """Drop repeats (case and spacing ignored), keeping the first spelling and the order."""
    seen: set[str] = set()
    out = []
    for x in items:
        key = " ".join(x.lower().split())
        if key and key not in seen:
            seen.add(key)
            out.append(x)
    return out


def build_handoff(req: HandoffRequest) -> HandoffResponse:
    # The same condition or symptom often appears in two documents; list it once.
    req = req.model_copy(update={"conditions": _unique(req.conditions), "symptoms": _unique(req.symptoms)})
    safety = build_report(
        meds=[(m.brand, m.generic) for m in req.medications],
        allergies=[a.substance for a in req.allergies],
        symptoms=req.symptoms,
        vitals=[(v.kind, v.value) for v in req.vitals],
        age_years=req.patient.age_years, pregnant=req.patient.pregnant,
        raw_text=req.raw_text,
    )
    p = req.patient
    who = ", ".join(x for x in [p.name or "Unnamed patient",
                                f"{p.age_years:g} y" if p.age_years is not None else None,
                                p.sex if p.sex != "Unknown" else None] if x)
    sbar = {
        "situation": [who, req.situation_summary or "See symptoms below.",
                      "Symptoms: " + (", ".join(req.symptoms) or "none recorded"),
                      "Onset: " + (req.onset_time or "not stated")],
        "background": ["Conditions: " + (", ".join(req.conditions) or "none recorded")]
                      + [f"Medicine: {_med_line(m)}" for m in req.medications]
                      + (["Medicines: none recorded"] if not req.medications else [])
                      + ["ALLERGIES: " + ("; ".join(a.substance + (f" ({a.reaction})" if a.reaction else "")
                                                    for a in req.allergies) or "none recorded")]
                      + [f"Vitals: {v.kind.replace('_', ' ')} {v.value:g}" for v in req.vitals]
                      + [f"Note: {n}" for n in req.resolved_notes],
        "assessment": [f"Triage {safety.triage} (rules engine, not a diagnosis)"]
                      + [f"Red flag {f.id}: {f.name}" for f in safety.fired_rules]
                      + [f"Interaction ({h.severity}): {' + '.join(h.drugs)}: {h.effect}" for h in safety.interactions],
        "recommendation": safety.checklist + ["Emergency: 112 · Ambulance: 108"],
    }
    summary = "\n".join(
        ["SANKET HANDOFF", f"TRIAGE: {safety.triage}"]
        + [f"[{k[0].upper()}] " + " | ".join(s.strip() for s in v) for k, v in sbar.items()])[:1100]
    buf = io.BytesIO()
    segno.make(summary, error="m").save(buf, kind="svg", scale=4, border=2, xmldecl=False, svgns=True,
                                         title="Handoff QR code")
    return HandoffResponse(triage=safety.triage, sbar=sbar, safety=safety, fhir=_fhir(req),
                           qr_svg=buf.getvalue().decode("utf-8"),
                           generated_at=datetime.now(timezone.utc).isoformat())
