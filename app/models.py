"""Pydantic models.

`Gx*` models are sent to Gemini as `response_schema`, so they avoid defaults and
dict types (unsupported there). App-facing models are separate.
"""
from typing import Any, Literal

from pydantic import BaseModel, Field

# ---------- Gemini extraction schema ----------


class GxPatient(BaseModel):
    """Patient details as Gemini read them."""

    name: str | None
    age_years: float | None
    sex: Literal["M", "F", "Other", "Unknown"]
    pregnant: bool | None


class GxMedication(BaseModel):
    """One medicine as written on a prescription, strip or message."""

    brand_as_written: str
    generic_guess: str | None
    dose: str | None
    frequency: str | None
    possibly_outdated: bool
    source: str
    evidence_quote: str
    confidence: float


class GxAllergy(BaseModel):
    """One allergy and the reaction, if stated."""

    substance: str
    reaction: str | None
    source: str
    evidence_quote: str
    confidence: float


class GxCondition(BaseModel):
    """A known medical condition."""

    name: str
    source: str
    evidence_quote: str
    confidence: float


class GxSymptom(BaseModel):
    """A current symptom and when it started."""

    name: str
    onset_time: str | None
    source: str
    evidence_quote: str
    confidence: float


class GxVital(BaseModel):
    """A vital-sign reading with its unit in the kind name."""

    kind: Literal["blood_sugar_mg_dl", "bp_systolic", "bp_diastolic", "temperature_f",
                  "temperature_c", "spo2_percent", "pulse_bpm"]
    value: float
    source: str
    evidence_quote: str


class GxConflict(BaseModel):
    """Two inputs that disagree about the same fact."""

    field: str
    side_a: str
    side_a_source: str
    side_b: str
    side_b_source: str


class GxExtraction(BaseModel):
    """Gemini's first pass: every fact found in the inputs, each with its source and quote."""

    detected_language: str
    audio_transcript: str | None
    audio_translation_en: str | None
    input_quality_issues: list[str]
    patient: GxPatient
    medications: list[GxMedication]
    allergies: list[GxAllergy]
    conditions: list[GxCondition]
    symptoms: list[GxSymptom]
    vitals: list[GxVital]
    conflicts: list[GxConflict]
    situation_summary: str
    situation_summary_hi: str = Field(description=(
        "The same summary translated into simple Hindi written ONLY in Devanagari script "
        "(e.g. 'मरीज़ को 3 दिन से बुखार है'), never Roman/Hinglish. Medicine names may stay in English."))


# ---------- Gemini verification schema ----------


class GxVerdict(BaseModel):
    """The auditor's judgement on one extracted item."""

    item_path: str
    verdict: Literal["supported", "partially_supported", "unsupported", "contradicted"]
    found_quote: str | None
    correction: str | None
    reason: str


class GxMissed(BaseModel):
    """A fact the auditor found that the first pass missed."""

    category: Literal["medication", "allergy", "condition", "symptom", "vital", "other"]
    description: str
    source: str
    quote: str


class GxVerification(BaseModel):
    """Gemini's independent audit of the extraction."""

    verdicts: list[GxVerdict]
    missed_items: list[GxMissed]
    additional_conflicts: list[GxConflict]
    overall_reliability: Literal["high", "medium", "low"]


# ---------- App-facing models ----------

Status = Literal["verified", "needs_confirmation", "conflict", "unverified"]
Triage = Literal["RED", "AMBER", "GREEN"]


class ReviewItem(BaseModel):
    """One extracted fact plus its verification status, shown on the Verify screen."""
    id: str
    category: Literal["patient", "medication", "allergy", "condition", "symptom", "vital", "missed"]
    label: str
    detail: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    source: str | None = None
    evidence_quote: str | None = None
    confidence: float | None = None
    status: Status
    notes: list[str] = Field(default_factory=list)
    high_alert: bool = False


class Conflict(BaseModel):
    """A conflict between two inputs, shown for a person to resolve."""

    id: str
    field: str
    side_a: str
    side_a_source: str
    side_b: str
    side_b_source: str


class FiredRule(BaseModel):
    """A red-flag rule that matched, with its actions in English and Hindi."""

    id: str
    name: str
    name_hi: str = ""
    level: Triage
    actions: list[str]
    actions_hi: list[str] = Field(default_factory=list)
    matched_by: str


class InteractionHit(BaseModel):
    """A dangerous medicine combination or allergy clash."""

    id: str
    severity: Literal["critical", "high", "moderate"]
    drugs: list[str]
    effect: str
    advice: str
    advice_hi: str = ""


class SafetyReport(BaseModel):
    """The rules engine's triage, warnings and family checklist."""

    triage: Triage
    fired_rules: list[FiredRule]
    interactions: list[InteractionHit]
    checklist: list[str]
    checklist_hi: list[str] = Field(default_factory=list)


class CheckStats(BaseModel):
    """Per-layer counts for the 'How Sanket checked this' panel."""
    facts: int
    quotes_matched: int
    quotes_missing: int
    quotes_image: int
    auditor_ran: bool
    verdicts: dict[str, int]
    missed: int
    conflicts: int
    meds_total: int
    meds_known: int
    to_confirm: int


class AnalyzeResponse(BaseModel):
    """Everything the Verify screen needs."""

    detected_language: str
    transcript: str | None
    transcript_en: str | None
    situation_summary: str
    situation_summary_hi: str = ""
    input_quality_issues: list[str]
    reliability: Literal["high", "medium", "low"]
    items: list[ReviewItem]
    conflicts: list[Conflict]
    safety: SafetyReport
    raw_text: str
    verifier_ran: bool
    verifier_pending: bool = False
    # Set only when a demo case fell back to a saved real-Gemini result: {"case_id", "recorded_at"}.
    demo_backup: dict[str, str] | None = None
    checks: CheckStats | None = None


# ---------- Handoff request ----------


class ConfirmedMedication(BaseModel):
    """A medicine a person confirmed."""

    brand: str = Field(max_length=120)
    generic: str | None = Field(default=None, max_length=120)
    dose: str | None = Field(default=None, max_length=80)
    frequency: str | None = Field(default=None, max_length=120)
    possibly_outdated: bool = False  # came from an older document, not today's prescription


class ConfirmedAllergy(BaseModel):
    """An allergy a person confirmed."""

    substance: str = Field(max_length=120)
    reaction: str | None = Field(default=None, max_length=200)


class ConfirmedVital(BaseModel):
    """A vital-sign reading a person confirmed."""

    kind: str = Field(max_length=40)
    value: float


class ConfirmedPatient(BaseModel):
    """Patient details a person confirmed."""

    name: str | None = Field(default=None, max_length=120)
    age_years: float | None = Field(default=None, ge=0, le=130)
    sex: str = Field(default="Unknown", max_length=10)
    pregnant: bool | None = None


class HandoffRequest(BaseModel):
    """Only the facts a person confirmed on the Verify screen."""

    patient: ConfirmedPatient
    medications: list[ConfirmedMedication] = Field(default_factory=list, max_length=40)
    allergies: list[ConfirmedAllergy] = Field(default_factory=list, max_length=20)
    conditions: list[str] = Field(default_factory=list, max_length=30)
    symptoms: list[str] = Field(default_factory=list, max_length=40)
    vitals: list[ConfirmedVital] = Field(default_factory=list, max_length=20)
    resolved_notes: list[str] = Field(default_factory=list, max_length=20)
    situation_summary: str = Field(default="", max_length=1500)
    onset_time: str | None = Field(default=None, max_length=80)
    raw_text: str = Field(default="", max_length=20000)


class SbarCard(BaseModel):
    """Situation, Background, Assessment, Recommendation: one list of lines each."""

    situation: list[str]
    background: list[str]
    assessment: list[str]
    recommendation: list[str]


class HandoffResponse(BaseModel):
    """The finished handoff: SBAR card, safety report, FHIR bundle and QR code."""

    triage: Triage
    sbar: SbarCard
    safety: SafetyReport
    fhir: dict[str, Any]
    qr_svg: str
    generated_at: str
