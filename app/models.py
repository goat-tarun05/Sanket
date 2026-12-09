"""Pydantic models.

`Gx*` models are sent to Gemini as `response_schema`, so they avoid defaults and
dict types (unsupported there). App-facing models are separate.
"""
from typing import Literal, Optional

from pydantic import BaseModel, Field

# ---------- Gemini extraction schema ----------


class GxPatient(BaseModel):
    name: Optional[str]
    age_years: Optional[float]
    sex: Literal["M", "F", "Other", "Unknown"]
    pregnant: Optional[bool]


class GxMedication(BaseModel):
    brand_as_written: str
    generic_guess: Optional[str]
    dose: Optional[str]
    frequency: Optional[str]
    possibly_outdated: bool
    source: str
    evidence_quote: str
    confidence: float


class GxAllergy(BaseModel):
    substance: str
    reaction: Optional[str]
    source: str
    evidence_quote: str
    confidence: float


class GxCondition(BaseModel):
    name: str
    source: str
    evidence_quote: str
    confidence: float


class GxSymptom(BaseModel):
    name: str
    onset_time: Optional[str]
    source: str
    evidence_quote: str
    confidence: float


class GxVital(BaseModel):
    kind: Literal["blood_sugar_mg_dl", "bp_systolic", "bp_diastolic", "temperature_f",
                  "temperature_c", "spo2_percent", "pulse_bpm"]
    value: float
    source: str
    evidence_quote: str


class GxConflict(BaseModel):
    field: str
    side_a: str
    side_a_source: str
    side_b: str
    side_b_source: str


class GxExtraction(BaseModel):
    detected_language: str
    audio_transcript: Optional[str]
    audio_translation_en: Optional[str]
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
    item_path: str
    verdict: Literal["supported", "partially_supported", "unsupported", "contradicted"]
    found_quote: Optional[str]
    correction: Optional[str]
    reason: str


class GxMissed(BaseModel):
    category: Literal["medication", "allergy", "condition", "symptom", "vital", "other"]
    description: str
    source: str
    quote: str


class GxVerification(BaseModel):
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
    detail: Optional[str] = None
    data: dict = Field(default_factory=dict)
    source: Optional[str] = None
    evidence_quote: Optional[str] = None
    confidence: Optional[float] = None
    status: Status
    notes: list[str] = Field(default_factory=list)
    high_alert: bool = False


class Conflict(BaseModel):
    id: str
    field: str
    side_a: str
    side_a_source: str
    side_b: str
    side_b_source: str


class FiredRule(BaseModel):
    id: str
    name: str
    name_hi: str = ""
    level: Triage
    actions: list[str]
    actions_hi: list[str] = Field(default_factory=list)
    matched_by: str


class InteractionHit(BaseModel):
    id: str
    severity: Literal["critical", "high", "moderate"]
    drugs: list[str]
    effect: str
    advice: str
    advice_hi: str = ""


class SafetyReport(BaseModel):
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
    detected_language: str
    transcript: Optional[str]
    transcript_en: Optional[str]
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
    demo_backup: Optional[dict] = None
    checks: Optional[CheckStats] = None


# ---------- Handoff request ----------


class ConfirmedMedication(BaseModel):
    brand: str = Field(max_length=120)
    generic: Optional[str] = Field(default=None, max_length=120)
    dose: Optional[str] = Field(default=None, max_length=80)
    frequency: Optional[str] = Field(default=None, max_length=120)
    possibly_outdated: bool = False  # came from an older document, not today's prescription


class ConfirmedAllergy(BaseModel):
    substance: str = Field(max_length=120)
    reaction: Optional[str] = Field(default=None, max_length=200)


class ConfirmedVital(BaseModel):
    kind: str = Field(max_length=40)
    value: float


class ConfirmedPatient(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    age_years: Optional[float] = Field(default=None, ge=0, le=130)
    sex: str = Field(default="Unknown", max_length=10)
    pregnant: Optional[bool] = None


class HandoffRequest(BaseModel):
    patient: ConfirmedPatient
    medications: list[ConfirmedMedication] = Field(default_factory=list, max_length=40)
    allergies: list[ConfirmedAllergy] = Field(default_factory=list, max_length=20)
    conditions: list[str] = Field(default_factory=list, max_length=30)
    symptoms: list[str] = Field(default_factory=list, max_length=40)
    vitals: list[ConfirmedVital] = Field(default_factory=list, max_length=20)
    resolved_notes: list[str] = Field(default_factory=list, max_length=20)
    situation_summary: str = Field(default="", max_length=1500)
    onset_time: Optional[str] = Field(default=None, max_length=80)
    raw_text: str = Field(default="", max_length=20000)


class HandoffResponse(BaseModel):
    triage: Triage
    sbar: dict
    safety: SafetyReport
    fhir: dict
    qr_svg: str
    generated_at: str
