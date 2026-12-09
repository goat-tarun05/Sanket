"""Fake Gemini outputs for tests (modelled on samples/case2_allergy_conflict)."""
from app.models import (
    GxAllergy,
    GxCondition,
    GxConflict,
    GxExtraction,
    GxMedication,
    GxMissed,
    GxPatient,
    GxSymptom,
    GxVerdict,
    GxVerification,
)

VOICE = ("Mummy ko teen din se bukhaar hai, khaansi aur gala bhi kharab hai. "
         "Unko koi allergy-wallergy nahi hai. Bas thyroid ki goli leti hain.")


def med(brand, generic, dose, freq, source="image:2", quote=None, conf=0.95, outdated=False):
    return GxMedication(brand_as_written=brand, generic_guess=generic, dose=dose, frequency=freq,
                        possibly_outdated=outdated, source=source, evidence_quote=quote or brand,
                        confidence=conf)


def case2_extraction() -> GxExtraction:
    return GxExtraction(
        detected_language="Hinglish",
        audio_transcript=None, audio_translation_en=None, input_quality_issues=[],
        patient=GxPatient(name="Sunita Sharma", age_years=45, sex="F", pregnant=None),
        medications=[
            med("Augmentin 625", "amoxicillin + clavulanate", "625 mg", "twice daily x 5 days",
                quote="Tab Augmentin 625 - 1 BD x 5 days"),
            med("Dolo 650", "paracetamol", "650 mg", "SOS for fever", quote="Tab Dolo 650 - SOS for fever"),
            med("Ascoril LS", None, "10 ml", "TDS", quote="Syp Ascoril LS - 10 ml TDS", conf=0.6),
            med("Thyronorm", "levothyroxine", "50 mcg", "OD", source="image:1",
                quote="Tab Thyronorm 50 mcg OD", outdated=True),
        ],
        allergies=[GxAllergy(substance="Penicillin (Ampicillin)", reaction="rash, lip swelling",
                             source="image:1", evidence_quote="ALLERGY: PENICILLIN GROUP (Ampicillin)",
                             confidence=0.98)],
        conditions=[GxCondition(name="hypothyroidism", source="image:1",
                                evidence_quote="Known conditions: Hypothyroidism", confidence=0.95)],
        symptoms=[GxSymptom(name="fever", onset_time="3 days ago", source="text",
                            evidence_quote="teen din se bukhaar hai", confidence=0.95),
                  GxSymptom(name="cough", onset_time=None, source="text",
                            evidence_quote="this quote is invented", confidence=0.9)],
        vitals=[],
        conflicts=[GxConflict(field="allergies", side_a="No allergies", side_a_source="text",
                              side_b="Penicillin allergy (rash, lip swelling)", side_b_source="image:1")],
        situation_summary="45-year-old woman with 3 days of fever and cough, prescribed Augmentin today.",
        situation_summary_hi="45 साल की महिला को 3 दिन से बुखार और खाँसी है; आज Augmentin लिखी गई है।",
    )


def case2_verification() -> GxVerification:
    return GxVerification(
        verdicts=[
            GxVerdict(item_path="patient.name", verdict="supported", found_quote=None, correction=None, reason="ok"),
            GxVerdict(item_path="medications[0]", verdict="supported", found_quote=None, correction=None, reason="ok"),
            GxVerdict(item_path="medications[1]", verdict="supported", found_quote=None, correction=None, reason="ok"),
            GxVerdict(item_path="medications[2]", verdict="partially_supported", found_quote=None,
                      correction="Could be 'Ascoril LS' or 'Ascoril D'", reason="handwriting"),
            GxVerdict(item_path="medications[3]", verdict="supported", found_quote=None, correction=None, reason="ok"),
            GxVerdict(item_path="allergies[0]", verdict="supported", found_quote=None, correction=None, reason="ok"),
            GxVerdict(item_path="conditions[0]", verdict="supported", found_quote=None, correction=None, reason="ok"),
            GxVerdict(item_path="symptoms[0]", verdict="supported", found_quote=None, correction=None, reason="ok"),
            GxVerdict(item_path="symptoms[1]", verdict="supported", found_quote=None, correction=None, reason="ok"),
        ],
        missed_items=[GxMissed(category="symptom", description="sore throat", source="text",
                               quote="gala bhi kharab hai")],
        additional_conflicts=[],
        overall_reliability="medium",
    )
