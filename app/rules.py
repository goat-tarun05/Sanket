"""Deterministic safety engine. No AI in this file.

- Normalizes medicine names against data/drugs.json
- Finds dangerous combinations and allergy clashes (data/interactions.json)
- Evaluates red-flag triage rules (data/red_flags.json)

Rules can only RAISE urgency. Triage is the highest level of any fired rule.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from .config import DATA_DIR
from .models import FiredRule, InteractionHit, SafetyReport, Triage

LEVEL_ORDER: dict[str, int] = {"GREEN": 0, "AMBER": 1, "RED": 2}
SEVERITY_ORDER: dict[str, int] = {"critical": 0, "high": 1, "moderate": 2}
URGENT_SEVERITIES = ("critical", "high")

# Vital-sign thresholds that turn a number into a rule symptom.
HYPOGLYCEMIA_THRESHOLD_MG_DL = 70
HYPERGLYCEMIA_THRESHOLD_MG_DL = 400
CRISIS_SYSTOLIC_BP = 180
CRISIS_DIASTOLIC_BP = 120
HIGH_FEVER_F = 104
FEVER_F = 100.4
HIGH_FEVER_C = 40
FEVER_C = 38
LOW_SPO2_PERCENT = 92
MONTHS_PER_YEAR = 12

# A brand matched on its first word alone must have a first word at least this long.
MIN_PARTIAL_BRAND_LEN = 4
# The red-flag rule fired by a drug-allergy clash (see data/red_flags.json).
ALLERGY_CLASH_RULE_ID = "R25"

GREEN_ADVICE = "No emergency warning signs matched. If you are worried or anything gets worse, call 112."
GREEN_ADVICE_HI = "कोई इमरजेंसी संकेत नहीं मिला। चिंता हो या हालत बिगड़े तो 112 पर कॉल करें।"

_FORM_WORDS = frozenset({"tab", "tabs", "tablet", "tablets", "cap", "caps", "capsule", "inj", "injection",
                         "syp", "syrup", "susp", "drops", "cream", "oint", "gel", "sr", "er", "od",
                         "mg", "mcg", "ml", "u", "units", "iu"})
_UNIT_TOKEN = re.compile(r"^\d+([./]\d+)?(mg|mcg|ml|g|u|units|iu|%)?$")


def _load(name: str) -> dict[str, Any]:
    with open(DATA_DIR / name, encoding="utf-8") as handle:
        data: dict[str, Any] = json.load(handle)
    return data


def normalize_name(name: str) -> str:
    """'Tab. Pan 40mg' -> 'pan'; 'Human Mixtard 30/70' -> 'human mixtard'."""
    text = re.sub(r"[^a-z0-9/.%+ ]", " ", (name or "").lower())
    tokens = [token.strip(".") for token in text.split()]
    kept = [token for token in tokens if token and token not in _FORM_WORDS and not _UNIT_TOKEN.match(token)]
    return " ".join(kept)


@dataclass(frozen=True)
class Drug:
    """One dictionary medicine: its generic name, drug classes and high-alert flag."""

    generic: str
    classes: frozenset[str]
    high_alert: bool


@dataclass
class Knowledge:
    """The loaded drug dictionary, interaction table and red-flag rules."""

    by_brand: dict[str, Drug]
    by_generic: dict[str, Drug]
    interactions: list[dict[str, Any]]
    allergy_map: list[dict[str, Any]]
    rules: list[dict[str, Any]]
    class_names: set[str] = field(default_factory=set)


@lru_cache(maxsize=1)
def knowledge() -> Knowledge:
    """Load the knowledge base once per process."""
    drugs = _load("drugs.json")
    interactions = _load("interactions.json")
    red_flags = _load("red_flags.json")
    by_brand: dict[str, Drug] = {}
    by_generic: dict[str, Drug] = {}
    for entry in drugs["drugs"]:
        drug = Drug(entry["generic"], frozenset(entry["classes"]), bool(entry.get("high_alert")))
        by_generic[normalize_name(entry["generic"])] = drug
        for brand in entry["brands"]:
            by_brand[normalize_name(brand)] = drug
    return Knowledge(by_brand, by_generic, interactions["pairs"], interactions["allergy_cross_reactivity"],
                     red_flags["rules"], set(drugs["classes"]))


def lookup_drug(brand: str | None, generic_guess: str | None = None) -> tuple[Drug | None, str]:
    """Return (drug, how_matched). how_matched: brand | generic | partial | none."""
    knowledge_base = knowledge()
    brand_key = normalize_name(brand or "")
    if brand_key in knowledge_base.by_brand:
        return knowledge_base.by_brand[brand_key], "brand"
    if brand_key in knowledge_base.by_generic:
        return knowledge_base.by_generic[brand_key], "generic"
    if brand_key:
        first_word = brand_key.split()[0]
        candidates = {drug for key, drug in knowledge_base.by_brand.items()
                      if key.split()[0] == first_word and len(first_word) >= MIN_PARTIAL_BRAND_LEN}
        if len(candidates) == 1:
            return candidates.pop(), "partial"
    generic_key = normalize_name(generic_guess or "")
    if generic_key in knowledge_base.by_generic:
        return knowledge_base.by_generic[generic_key], "generic"
    return None, "none"


# ---------------- Interactions ----------------


@dataclass
class MedFacts:
    """A medicine as the interaction checks see it: display label, generic name and classes."""

    label: str
    generic: str | None
    classes: frozenset[str]


def med_facts(medications: Iterable[tuple[str, str | None]]) -> list[MedFacts]:
    """Look up each (brand, generic guess) pair in the drug dictionary."""
    facts = []
    for brand, generic in medications:
        drug, _ = lookup_drug(brand, generic)
        if drug:
            facts.append(MedFacts(brand or drug.generic, drug.generic, drug.classes))
        else:
            facts.append(MedFacts(brand or (generic or "?"), generic, frozenset()))
    return facts


def _matches(medication: MedFacts, key: str) -> bool:
    """True when the medicine is in drug class `key` or is the generic `key`."""
    if key in medication.classes:
        return True
    return medication.generic is not None and normalize_name(medication.generic) == normalize_name(key)


def _interaction_hit(pair: dict[str, Any], first: MedFacts, second: MedFacts) -> InteractionHit:
    return InteractionHit(id=pair["id"], severity=pair["severity"], drugs=[first.label, second.label],
                          effect=pair["effect"], advice=pair["advice"],
                          advice_hi=f"दवाओं का खतरनाक मेल: {first.label} + {second.label}। डॉक्टर को ज़रूर बताएँ।")


def find_interactions(medications: list[MedFacts]) -> list[InteractionHit]:
    """Every dangerous pair from data/interactions.json present in the medicine list."""
    hits: list[InteractionHit] = []
    seen: set[tuple[str, frozenset[str]]] = set()
    for pair in knowledge().interactions:
        for i, first in enumerate(medications):
            for j, second in enumerate(medications):
                if i == j or not (_matches(first, pair["a"]) and _matches(second, pair["b"])):
                    continue
                key = (pair["id"], frozenset((first.label, second.label)))
                if key not in seen:
                    seen.add(key)
                    hits.append(_interaction_hit(pair, first, second))
    return hits


def _allergy_classes(substance: str, knowledge_base: Knowledge) -> set[str]:
    """Allergy groups a substance belongs to, e.g. 'ampicillin' -> penicillin via the drug dictionary."""
    classes = {entry["allergy"] for entry in knowledge_base.allergy_map if entry["allergy"] in substance}
    for word in re.findall(r"[a-z]+", substance):
        drug = knowledge_base.by_generic.get(word) or knowledge_base.by_brand.get(word)
        if drug:
            classes |= set(drug.classes)
    return classes


def _allergy_hit(entry: dict[str, Any], substance: str, medication: MedFacts) -> InteractionHit:
    return InteractionHit(
        id=f"ALLERGY-{entry['allergy'].upper()}", severity=entry["severity"],
        drugs=[f"allergy: {substance}", medication.label], effect=entry["message"],
        advice=f"Do not take {medication.label} until a doctor confirms.",
        advice_hi=f"डॉक्टर के कन्फ़र्म करने तक {medication.label} न लें (एलर्जी: {substance})।")


def find_allergy_clashes(allergies: Iterable[str], medications: list[MedFacts]) -> list[InteractionHit]:
    """Medicines that belong to a class the patient is allergic to."""
    knowledge_base = knowledge()
    hits = []
    for substance in allergies:
        allergy_classes = _allergy_classes((substance or "").lower(), knowledge_base) if substance else set()
        for entry in knowledge_base.allergy_map:
            if entry["allergy"] not in allergy_classes:
                continue
            blocked = entry.get("blocks_classes", [])
            hits += [_allergy_hit(entry, substance, medication) for medication in medications
                     if any(drug_class in medication.classes for drug_class in blocked)]
    return hits


# ---------------- Red-flag rules ----------------


def _glucose_symptoms(value: float) -> list[str]:
    if value < HYPOGLYCEMIA_THRESHOLD_MG_DL:
        return ["blood sugar below 70"]
    if value > HYPERGLYCEMIA_THRESHOLD_MG_DL:
        return ["blood sugar above 400"]
    return []


def _temperature_symptoms(value: float, high_fever: float, fever: float) -> list[str]:
    symptoms = []
    if value >= high_fever:
        symptoms.append("very high body temperature")
    if value >= fever:
        symptoms.append("fever")
    return symptoms


def _vital_symptoms(kind: str, value: float) -> list[str]:
    """Rule symptoms implied by one vital-sign reading."""
    if kind == "blood_sugar_mg_dl":
        return _glucose_symptoms(value)
    if (kind == "bp_systolic" and value >= CRISIS_SYSTOLIC_BP) or \
            (kind == "bp_diastolic" and value >= CRISIS_DIASTOLIC_BP):
        return ["blood pressure above 180/120"]
    if kind == "temperature_f":
        return _temperature_symptoms(value, HIGH_FEVER_F, FEVER_F)
    if kind == "temperature_c":
        return _temperature_symptoms(value, HIGH_FEVER_C, FEVER_C)
    if kind == "spo2_percent" and value < LOW_SPO2_PERCENT:
        return ["low oxygen level"]
    return []


def derive_symptoms(vitals: Iterable[tuple[str, float]]) -> list[str]:
    """Turn explicit vital-sign numbers into rule symptoms."""
    return [symptom for kind, value in vitals for symptom in _vital_symptoms(kind, value)]


def _term_match(term: str, symptoms: list[str]) -> bool:
    """A rule term matches when it appears inside an extracted symptom phrase."""
    pattern = rf"\b{re.escape(term.lower())}\b"
    return any(re.search(pattern, symptom) for symptom in symptoms)


def _any_term(terms: list[str], symptoms: list[str]) -> bool:
    return any(_term_match(term, symptoms) for term in terms)


def _rule_applies(rule: dict[str, Any], classes: set[str], age_years: float | None) -> bool:
    """Medicine-class and age preconditions."""
    if rule.get("requires_classes_any") and not classes & set(rule["requires_classes_any"]):
        return False
    if "age_below_months" in rule and (age_years is None or age_years * MONTHS_PER_YEAR >= rule["age_below_months"]):
        return False
    return not ("age_at_least_years" in rule and (age_years is None or age_years < rule["age_at_least_years"]))


def _symptoms_match(rule: dict[str, Any], symptoms: list[str]) -> bool:
    """All of symptoms_all, one of symptoms_any and one of symptoms_with (each when present)."""
    if not (rule.get("symptoms_all") or rule.get("symptoms_any")):
        return False
    if rule.get("symptoms_all") and not all(_term_match(term, symptoms) for term in rule["symptoms_all"]):
        return False
    if rule.get("symptoms_any") and not _any_term(rule["symptoms_any"], symptoms):
        return False
    return not (rule.get("symptoms_with") and not _any_term(rule["symptoms_with"], symptoms))


def _match_reason(rule: dict[str, Any], symptoms: list[str], raw_text: str) -> str:
    """Why a rule fired ('symptoms' or a keyword), or '' when it did not."""
    if _symptoms_match(rule, symptoms):
        return "symptoms"
    if rule.get("symptoms_all"):  # rules that need every symptom never fire on a keyword alone
        return ""
    keyword = next((word for word in rule.get("keywords", []) if word and word.lower() in raw_text), None)
    return f'keyword "{keyword}"' if keyword else ""


def evaluate_rules(symptoms: list[str], classes: set[str], age_years: float | None,
                   raw_text: str, allergy_clash: bool) -> list[FiredRule]:
    """Every red-flag rule that matches the symptoms, medicines, age or raw text."""
    clean_symptoms = [symptom.lower().strip() for symptom in symptoms if symptom and symptom.strip()]
    lowered_text = (raw_text or "").lower()
    fired = []
    for rule in knowledge().rules:
        if rule.get("special"):
            if allergy_clash and rule["id"] == ALLERGY_CLASH_RULE_ID:
                fired.append(_fired(rule, "allergy check"))
            continue
        if not _rule_applies(rule, classes, age_years):
            continue
        reason = _match_reason(rule, clean_symptoms, lowered_text)
        if reason:
            fired.append(_fired(rule, reason))
    return fired


def _fired(rule: dict[str, Any], matched_by: str) -> FiredRule:
    return FiredRule(id=rule["id"], name=rule["name"], name_hi=rule.get("name_hi", ""), level=rule["level"],
                     actions=rule["actions"], actions_hi=rule.get("actions_hi", []), matched_by=matched_by)


def _highest_triage(fired: list[FiredRule]) -> Triage:
    triage: Triage = "GREEN"
    for rule in fired:
        if LEVEL_ORDER[rule.level] > LEVEL_ORDER[triage]:
            triage = rule.level
    return triage


class _Checklist:
    """Ordered, de-duplicated family checklist in English and Hindi."""

    def __init__(self) -> None:
        self.items: list[str] = []
        self.items_hi: list[str] = []

    def add(self, item: str, item_hi: str) -> None:
        if item not in self.items:
            self.items.append(item)
            self.items_hi.append(item_hi or item)


def _build_checklist(fired: list[FiredRule], clashes: list[InteractionHit],
                     hits: list[InteractionHit], triage: Triage) -> _Checklist:
    checklist = _Checklist()
    # Drug-named allergy warnings ("Do not take Augmentin 625 ...") replace R25's generic
    # "the conflicting medicine" line, so the checklist doesn't say the same thing twice.
    specific_allergy = [hit for hit in clashes if hit.severity in URGENT_SEVERITIES]
    generic_action = {rule["id"]: rule["generic_action"] for rule in knowledge().rules if "generic_action" in rule}
    for rule in sorted(fired, key=lambda fired_rule: -LEVEL_ORDER[fired_rule.level]):
        for index, action in enumerate(rule.actions):
            if specific_allergy and generic_action.get(rule.id) == index:
                for hit in specific_allergy:
                    checklist.add(hit.advice, hit.advice_hi)
                continue
            checklist.add(action, rule.actions_hi[index] if index < len(rule.actions_hi) else "")
    for hit in hits:
        if hit.severity in URGENT_SEVERITIES:
            checklist.add(hit.advice, hit.advice_hi)
    if triage == "GREEN":
        checklist.add(GREEN_ADVICE, GREEN_ADVICE_HI)
    return checklist


def build_report(*, meds: list[tuple[str, str | None]], allergies: list[str], symptoms: list[str],
                 vitals: list[tuple[str, float]], age_years: float | None, pregnant: bool | None,
                 raw_text: str) -> SafetyReport:
    """Run every deterministic check and return the triage, warnings and family checklist."""
    facts = med_facts(meds)
    classes: set[str] = set().union(*(medication.classes for medication in facts)) if facts else set()
    all_symptoms = list(symptoms) + derive_symptoms(vitals) + (["pregnant"] if pregnant else [])

    interactions = find_interactions(facts)
    clashes = find_allergy_clashes(allergies, facts)
    fired = evaluate_rules(all_symptoms, classes, age_years, raw_text, allergy_clash=bool(clashes))
    triage = _highest_triage(fired)
    all_hits = sorted(clashes + interactions, key=lambda hit: SEVERITY_ORDER[hit.severity])
    checklist = _build_checklist(fired, clashes, all_hits, triage)
    return SafetyReport(triage=triage, fired_rules=fired, interactions=all_hits,
                        checklist=checklist.items, checklist_hi=checklist.items_hi)
