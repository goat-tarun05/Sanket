"""Build the final handoff from CONFIRMED items only. Deterministic: no AI here.

Outputs an SBAR card (Situation, Background, Assessment, Recommendation), a
FHIR R4-style bundle, and a QR code (SVG) carrying a compact text summary.
"""
from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime
from typing import Any

import segno

from .models import (
    ConfirmedAllergy,
    ConfirmedMedication,
    ConfirmedPatient,
    ConfirmedVital,
    HandoffRequest,
    HandoffResponse,
    SafetyReport,
    SbarCard,
)
from .rules import build_report, lookup_drug

# Longest summary the QR code carries; longer text is cut so the code stays scannable.
QR_MAX_CHARS = 1100
QR_SCALE = 4
QR_BORDER = 2
QR_ERROR_LEVEL = "m"
EMERGENCY_NUMBERS = "Emergency: 112 · Ambulance: 108"

LOINC: dict[str, tuple[str, str, str]] = {
    "blood_sugar_mg_dl": ("2339-0", "Glucose [Mass/volume] in Blood", "mg/dL"),
    "bp_systolic": ("8480-6", "Systolic blood pressure", "mm[Hg]"),
    "bp_diastolic": ("8462-4", "Diastolic blood pressure", "mm[Hg]"),
    "temperature_f": ("8310-5", "Body temperature", "[degF]"),
    "temperature_c": ("8310-5", "Body temperature", "Cel"),
    "spo2_percent": ("59408-5", "Oxygen saturation in Arterial blood by Pulse oximetry", "%"),
    "pulse_bpm": ("8867-4", "Heart rate", "/min"),
}
LOINC_SYSTEM = "http://loinc.org"
SEX: dict[str, str] = {"M": "male", "F": "female", "Other": "other"}
CONDITION_VER_STATUS = "http://terminology.hl7.org/CodeSystem/condition-ver-status"
AGE_EXTENSION_URL = "https://sanket.app/fhir/age-years"

Resource = dict[str, Any]


def _med_line(medication: ConfirmedMedication) -> str:
    """'Augmentin 625 (amoxicillin + clavulanate) 1 BD', with high-alert and older-document tags."""
    drug, _ = lookup_drug(medication.brand, medication.generic)
    generic = drug.generic if drug else medication.generic
    name = medication.brand
    if generic and generic.lower() != medication.brand.lower():
        name += f" ({generic})"
    if drug and drug.high_alert:
        name += " [HIGH-ALERT]"
    older = "[from older doc]" if medication.possibly_outdated else None
    return " ".join(part for part in [name, medication.dose, medication.frequency, older] if part)


# ---------------- FHIR ----------------


def _new_urn() -> str:
    return f"urn:uuid:{uuid.uuid4()}"


def _patient_resource(patient: ConfirmedPatient) -> Resource:
    resource: Resource = {"resourceType": "Patient", "gender": SEX.get(patient.sex, "unknown")}
    if patient.name:
        resource["name"] = [{"text": patient.name}]
    if patient.age_years is not None:
        resource["extension"] = [{"url": AGE_EXTENSION_URL, "valueDecimal": patient.age_years}]
    return resource


def _condition_resource(condition: str, subject: Resource) -> Resource:
    return {"resourceType": "Condition", "subject": subject, "code": {"text": condition},
            "verificationStatus": {"coding": [{"system": CONDITION_VER_STATUS, "code": "provisional"}]}}


def _medication_resource(medication: ConfirmedMedication, subject: Resource) -> Resource:
    # An older document can't prove the medicine is still taken, so its status is "unknown".
    dosage = " ".join(part for part in [medication.dose, medication.frequency] if part) or "not stated"
    name = medication.brand + (f" ({medication.generic})" if medication.generic else "")
    return {"resourceType": "MedicationStatement",
            "status": "unknown" if medication.possibly_outdated else "active",
            "subject": subject, "medicationCodeableConcept": {"text": name}, "dosage": [{"text": dosage}]}


def _allergy_resource(allergy: ConfirmedAllergy, subject: Resource) -> Resource:
    resource: Resource = {"resourceType": "AllergyIntolerance", "patient": subject,
                          "code": {"text": allergy.substance}, "criticality": "high"}
    if allergy.reaction:
        resource["reaction"] = [{"description": allergy.reaction}]
    return resource


def _vital_resource(vital: ConfirmedVital, subject: Resource) -> Resource:
    code, display, unit = LOINC.get(vital.kind, (None, vital.kind, ""))
    resource: Resource = {"resourceType": "Observation", "status": "preliminary", "subject": subject,
                          "code": {"text": display}, "valueQuantity": {"value": vital.value, "unit": unit}}
    if code:
        resource["code"]["coding"] = [{"system": LOINC_SYSTEM, "code": code, "display": display}]
    return resource


def _fhir(request: HandoffRequest) -> Resource:
    """A FHIR R4 collection Bundle: the patient plus one resource per confirmed fact."""
    patient_url = _new_urn()
    subject: Resource = {"reference": patient_url}
    resources = ([_condition_resource(condition, subject) for condition in request.conditions]
                 + [_medication_resource(medication, subject) for medication in request.medications]
                 + [_allergy_resource(allergy, subject) for allergy in request.allergies]
                 + [_vital_resource(vital, subject) for vital in request.vitals])
    entries = [{"fullUrl": patient_url, "resource": _patient_resource(request.patient)}]
    entries += [{"fullUrl": _new_urn(), "resource": resource} for resource in resources]
    return {"resourceType": "Bundle", "type": "collection",
            "timestamp": datetime.now(UTC).isoformat(), "entry": entries}


# ---------------- SBAR and QR ----------------


def _unique(items: list[str]) -> list[str]:
    """Drop repeats (case and spacing ignored), keeping the first spelling and the order."""
    seen: set[str] = set()
    unique_items = []
    for item in items:
        key = " ".join(item.lower().split())
        if key and key not in seen:
            seen.add(key)
            unique_items.append(item)
    return unique_items


def _joined_or_none(values: list[str], separator: str = ", ") -> str:
    return separator.join(values) or "none recorded"


def _who(patient: ConfirmedPatient) -> str:
    age: str | None = f"{patient.age_years:g} y" if patient.age_years is not None else None
    sex = patient.sex if patient.sex != "Unknown" else None
    return ", ".join(part for part in [patient.name or "Unnamed patient", age, sex] if part)


def _background(request: HandoffRequest) -> list[str]:
    allergies = [allergy.substance + (f" ({allergy.reaction})" if allergy.reaction else "")
                 for allergy in request.allergies]
    lines = ["Conditions: " + _joined_or_none(request.conditions)]
    lines += [f"Medicine: {_med_line(medication)}" for medication in request.medications]
    if not request.medications:
        lines.append("Medicines: none recorded")
    lines.append("ALLERGIES: " + _joined_or_none(allergies, "; "))
    lines += [f"Vitals: {vital.kind.replace('_', ' ')} {vital.value:g}" for vital in request.vitals]
    lines += [f"Note: {note}" for note in request.resolved_notes]
    return lines


def _assessment(safety: SafetyReport) -> list[str]:
    lines = [f"Triage {safety.triage} (rules engine, not a diagnosis)"]
    lines += [f"Red flag {rule.id}: {rule.name}" for rule in safety.fired_rules]
    lines += [f"Interaction ({hit.severity}): {' + '.join(hit.drugs)}: {hit.effect}" for hit in safety.interactions]
    return lines


def _sbar(request: HandoffRequest, safety: SafetyReport) -> SbarCard:
    return SbarCard(
        situation=[_who(request.patient), request.situation_summary or "See symptoms below.",
                   "Symptoms: " + _joined_or_none(request.symptoms),
                   "Onset: " + (request.onset_time or "not stated")],
        background=_background(request),
        assessment=_assessment(safety),
        recommendation=safety.checklist + [EMERGENCY_NUMBERS],
    )


def _qr_summary(triage: str, sbar: SbarCard) -> str:
    """Compact text for the QR code: one line per SBAR section, cut to QR_MAX_CHARS."""
    sections = [f"[{name[0].upper()}] " + " | ".join(line.strip() for line in lines)
                for name, lines in sbar.model_dump().items()]
    return "\n".join(["SANKET HANDOFF", f"TRIAGE: {triage}", *sections])[:QR_MAX_CHARS]


def _qr_svg(summary: str) -> str:
    buffer = io.BytesIO()
    segno.make(summary, error=QR_ERROR_LEVEL).save(buffer, kind="svg", scale=QR_SCALE, border=QR_BORDER,
                                                   xmldecl=False, svgns=True, title="Handoff QR code")
    return buffer.getvalue().decode("utf-8")


def build_handoff(request: HandoffRequest) -> HandoffResponse:
    """SBAR card, FHIR bundle and QR code from the facts a person confirmed."""
    # The same condition or symptom often appears in two documents; list it once.
    request = request.model_copy(update={"conditions": _unique(request.conditions),
                                         "symptoms": _unique(request.symptoms)})
    safety = build_report(
        meds=[(medication.brand, medication.generic) for medication in request.medications],
        allergies=[allergy.substance for allergy in request.allergies],
        symptoms=request.symptoms,
        vitals=[(vital.kind, vital.value) for vital in request.vitals],
        age_years=request.patient.age_years, pregnant=request.patient.pregnant,
        raw_text=request.raw_text,
    )
    sbar = _sbar(request, safety)
    return HandoffResponse(triage=safety.triage, sbar=sbar, safety=safety, fhir=_fhir(request),
                           qr_svg=_qr_svg(_qr_summary(safety.triage, sbar)),
                           generated_at=datetime.now(UTC).isoformat())
