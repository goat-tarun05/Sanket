"""Deterministic safety engine. No AI in this file.

- Normalizes medicine names against data/drugs.json
- Finds dangerous combinations and allergy clashes (data/interactions.json)
- Evaluates red-flag triage rules (data/red_flags.json)

Rules can only RAISE urgency. Triage is the highest level of any fired rule.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable, Optional

from .config import DATA_DIR
from .models import FiredRule, InteractionHit, SafetyReport, Triage

LEVEL_ORDER = {"GREEN": 0, "AMBER": 1, "RED": 2}
SEVERITY_ORDER = {"critical": 0, "high": 1, "moderate": 2}
_FORM_WORDS = {"tab", "tabs", "tablet", "tablets", "cap", "caps", "capsule", "inj", "injection",
               "syp", "syrup", "susp", "drops", "cream", "oint", "gel", "sr", "er", "od",
               "mg", "mcg", "ml", "u", "units", "iu"}
_UNIT_TOKEN = re.compile(r"^\d+([./]\d+)?(mg|mcg|ml|g|u|units|iu|%)?$")


def _load(name: str) -> dict:
    with open(DATA_DIR / name, encoding="utf-8") as fh:
        return json.load(fh)


def normalize_name(name: str) -> str:
    """'Tab. Pan 40mg' -> 'pan'; 'Human Mixtard 30/70' -> 'human mixtard'."""
    text = re.sub(r"[^a-z0-9/.%+ ]", " ", (name or "").lower())
    tokens = [t.strip(".") for t in text.split()]
    kept = [t for t in tokens if t and t not in _FORM_WORDS and not _UNIT_TOKEN.match(t)]
    return " ".join(kept)


@dataclass(frozen=True)
class Drug:
    generic: str
    classes: frozenset
    high_alert: bool


@dataclass
class Knowledge:
    by_brand: dict
    by_generic: dict
    interactions: list
    allergy_map: list
    rules: list
    class_names: set = field(default_factory=set)


@lru_cache(maxsize=1)
def knowledge() -> Knowledge:
    drugs = _load("drugs.json")
    inter = _load("interactions.json")
    flags = _load("red_flags.json")
    by_brand, by_generic = {}, {}
    for d in drugs["drugs"]:
        drug = Drug(d["generic"], frozenset(d["classes"]), bool(d.get("high_alert")))
        by_generic[normalize_name(d["generic"])] = drug
        for b in d["brands"]:
            by_brand[normalize_name(b)] = drug
    return Knowledge(by_brand, by_generic, inter["pairs"], inter["allergy_cross_reactivity"],
                     flags["rules"], set(drugs["classes"]))


def lookup_drug(brand: Optional[str], generic_guess: Optional[str] = None) -> tuple[Optional[Drug], str]:
    """Return (drug, how_matched). how_matched: brand | generic | partial | none."""
    kb = knowledge()
    nb = normalize_name(brand or "")
    if nb in kb.by_brand:
        return kb.by_brand[nb], "brand"
    if nb in kb.by_generic:
        return kb.by_generic[nb], "generic"
    if nb:
        first = nb.split()[0]
        hits = {d for k, d in kb.by_brand.items() if k.split()[0] == first and len(first) >= 4}
        if len(hits) == 1:
            return hits.pop(), "partial"
    ng = normalize_name(generic_guess or "")
    if ng in kb.by_generic:
        return kb.by_generic[ng], "generic"
    return None, "none"


# ---------------- Interactions ----------------


@dataclass
class MedFacts:
    label: str
    generic: Optional[str]
    classes: frozenset


def med_facts(meds: Iterable[tuple[str, Optional[str]]]) -> list[MedFacts]:
    out = []
    for brand, generic in meds:
        drug, _ = lookup_drug(brand, generic)
        if drug:
            out.append(MedFacts(brand or drug.generic, drug.generic, drug.classes))
        else:
            out.append(MedFacts(brand or (generic or "?"), generic, frozenset()))
    return out


def _has(m: MedFacts, key: str) -> bool:
    return key in m.classes or (m.generic is not None and normalize_name(m.generic) == normalize_name(key))


def find_interactions(meds: list[MedFacts]) -> list[InteractionHit]:
    hits, seen = [], set()
    for pair in knowledge().interactions:
        for i, x in enumerate(meds):
            for j, y in enumerate(meds):
                if i == j or not (_has(x, pair["a"]) and _has(y, pair["b"])):
                    continue
                key = (pair["id"], frozenset((x.label, y.label)))
                if key in seen:
                    continue
                seen.add(key)
                hits.append(InteractionHit(id=pair["id"], severity=pair["severity"],
                                           drugs=[x.label, y.label], effect=pair["effect"],
                                           advice=pair["advice"],
                                           advice_hi=f"दवाओं का खतरनाक मेल: {x.label} + {y.label}। "
                                                     "डॉक्टर को ज़रूर बताएँ।"))
    return hits


def find_allergy_clashes(allergies: Iterable[str], meds: list[MedFacts]) -> list[InteractionHit]:
    kb = knowledge()
    hits = []
    for substance in allergies:
        s = (substance or "").lower()
        if not s:
            continue
        allergy_classes = set()
        for entry in kb.allergy_map:
            if entry["allergy"] in s:
                allergy_classes.add(entry["allergy"])
        # "ampicillin" -> penicillin class via the drug dictionary
        for word in re.findall(r"[a-z]+", s):
            drug = kb.by_generic.get(word) or kb.by_brand.get(word)
            if drug:
                allergy_classes |= set(drug.classes)
        for entry in kb.allergy_map:
            if entry["allergy"] not in allergy_classes:
                continue
            for m in meds:
                if any(c in m.classes for c in entry.get("blocks_classes", [])):
                    hits.append(InteractionHit(
                        id=f"ALLERGY-{entry['allergy'].upper()}", severity=entry["severity"],
                        drugs=[f"allergy: {substance}", m.label], effect=entry["message"],
                        advice=f"Do not take {m.label} until a doctor confirms.",
                        advice_hi=f"डॉक्टर के कन्फ़र्म करने तक {m.label} न लें (एलर्जी: {substance})।"))
    return hits


# ---------------- Red-flag rules ----------------


def derive_symptoms(vitals: Iterable[tuple[str, float]]) -> list[str]:
    """Turn explicit vital-sign numbers into rule symptoms."""
    out = []
    for kind, value in vitals:
        if kind == "blood_sugar_mg_dl":
            if value < 70:
                out.append("blood sugar below 70")
            elif value > 400:
                out.append("blood sugar above 400")
        elif kind == "bp_systolic" and value >= 180:
            out.append("blood pressure above 180/120")
        elif kind == "bp_diastolic" and value >= 120:
            out.append("blood pressure above 180/120")
        elif kind == "temperature_f":
            if value >= 104:
                out.append("very high body temperature")
            if value >= 100.4:
                out.append("fever")
        elif kind == "temperature_c":
            if value >= 40:
                out.append("very high body temperature")
            if value >= 38:
                out.append("fever")
        elif kind == "spo2_percent" and value < 92:
            out.append("low oxygen level")
    return out


def _term_match(term: str, symptoms: list[str]) -> bool:
    """A rule term matches when it appears inside an extracted symptom phrase."""
    t = term.lower()
    return any(re.search(rf"\b{re.escape(t)}\b", s) for s in symptoms)


def _any(terms: list[str], symptoms: list[str]) -> bool:
    return any(_term_match(t, symptoms) for t in terms)


def evaluate_rules(symptoms: list[str], classes: set, age_years: Optional[float],
                   raw_text: str, allergy_clash: bool) -> list[FiredRule]:
    syms = [s.lower().strip() for s in symptoms if s and s.strip()]
    raw = (raw_text or "").lower()
    fired = []
    for r in knowledge().rules:
        if r.get("special"):
            if allergy_clash and r["id"] == "R25":
                fired.append(_fired(r, "allergy check"))
            continue
        if r.get("requires_classes_any") and not classes & set(r["requires_classes_any"]):
            continue
        if "age_below_months" in r and (age_years is None or age_years * 12 >= r["age_below_months"]):
            continue
        if "age_at_least_years" in r and (age_years is None or age_years < r["age_at_least_years"]):
            continue

        structured = True
        if r.get("symptoms_all") and not all(_term_match(t, syms) for t in r["symptoms_all"]):
            structured = False
        if structured and r.get("symptoms_any") and not _any(r["symptoms_any"], syms):
            structured = False
        if structured and r.get("symptoms_with") and not _any(r["symptoms_with"], syms):
            structured = False
        if structured and not (r.get("symptoms_all") or r.get("symptoms_any")):
            structured = False

        matched_by = "symptoms" if structured else ""
        if not structured and not r.get("symptoms_all"):
            kw = next((k for k in r.get("keywords", []) if k and k.lower() in raw), None)
            if kw:
                matched_by = f'keyword "{kw}"'
        if matched_by:
            fired.append(_fired(r, matched_by))
    return fired


def _fired(r: dict, matched_by: str) -> FiredRule:
    return FiredRule(id=r["id"], name=r["name"], name_hi=r.get("name_hi", ""), level=r["level"],
                     actions=r["actions"], actions_hi=r.get("actions_hi", []), matched_by=matched_by)


def build_report(*, meds: list[tuple[str, Optional[str]]], allergies: list[str], symptoms: list[str],
                 vitals: list[tuple[str, float]], age_years: Optional[float], pregnant: Optional[bool],
                 raw_text: str) -> SafetyReport:
    facts = med_facts(meds)
    classes = set().union(*(m.classes for m in facts)) if facts else set()
    all_symptoms = list(symptoms) + derive_symptoms(vitals) + (["pregnant"] if pregnant else [])

    interactions = find_interactions(facts)
    clashes = find_allergy_clashes(allergies, facts)
    fired = evaluate_rules(all_symptoms, classes, age_years, raw_text, allergy_clash=bool(clashes))

    triage: Triage = "GREEN"
    for f in fired:
        if LEVEL_ORDER[f.level] > LEVEL_ORDER[triage]:
            triage = f.level

    all_hits = sorted(clashes + interactions, key=lambda h: SEVERITY_ORDER[h.severity])
    checklist: list[str] = []
    checklist_hi: list[str] = []

    def add(item: str, item_hi: str):
        if item not in checklist:
            checklist.append(item)
            checklist_hi.append(item_hi or item)

    # Drug-named allergy warnings ("Do not take Augmentin 625 ...") replace R25's generic
    # "the conflicting medicine" line, so the checklist doesn't say the same thing twice.
    specific_allergy = [h for h in clashes if h.severity in ("critical", "high")]
    generic_index = {r["id"]: r["generic_action"] for r in knowledge().rules if "generic_action" in r}

    for f in sorted(fired, key=lambda f: -LEVEL_ORDER[f.level]):
        for i, a in enumerate(f.actions):
            if specific_allergy and generic_index.get(f.id) == i:
                for h in specific_allergy:
                    add(h.advice, h.advice_hi)
                continue
            add(a, f.actions_hi[i] if i < len(f.actions_hi) else "")
    for h in all_hits:
        if h.severity in ("critical", "high"):
            add(h.advice, h.advice_hi)
    if triage == "GREEN":
        add("No emergency warning signs matched. If you are worried or anything gets worse, call 112.",
            "कोई इमरजेंसी संकेत नहीं मिला। चिंता हो या हालत बिगड़े तो 112 पर कॉल करें।")
    return SafetyReport(triage=triage, fired_rules=fired, interactions=all_hits,
                        checklist=checklist, checklist_hi=checklist_hi)
