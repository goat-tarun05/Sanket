import json

import pytest

from app.config import DATA_DIR, SAMPLES_DIR
from app.rules import (
    build_report,
    derive_symptoms,
    find_allergy_clashes,
    lookup_drug,
    med_facts,
    normalize_name,
)


def report(meds=(), allergies=(), symptoms=(), vitals=(), age=None, pregnant=None, raw=""):
    return build_report(meds=list(meds), allergies=list(allergies), symptoms=list(symptoms),
                        vitals=list(vitals), age_years=age, pregnant=pregnant, raw_text=raw)


def ids(rep):
    return {r.id for r in rep.fired_rules}


@pytest.mark.parametrize("raw,expected", [
    ("Tab. Pan 40mg", "pan"),
    ("Human Mixtard 30/70", "human mixtard"),
    ("Inj Lantus 10 U", "lantus"),
    ("Syp Ascoril LS", "ascoril ls"),
])
def test_normalize_name(raw, expected):
    assert normalize_name(raw) == expected


@pytest.mark.parametrize("brand,generic", [
    ("Tab Uniwarfin 5mg", "warfarin"), ("Ecosprin 75", "aspirin"), ("Combiflam", "ibuprofen + paracetamol"),
    ("Augmentin 625", "amoxicillin + clavulanate"), ("Met XL 25", "metoprolol"), ("Dolo 650", "paracetamol"),
])
def test_lookup_known_brands(brand, generic):
    drug, how = lookup_drug(brand)
    assert drug is not None and drug.generic == generic


def test_lookup_unknown_brand_and_generic_fallback():
    assert lookup_drug("Ascoril LS")[0] is None
    drug, how = lookup_drug("Xyzzy", "warfarin")
    assert drug.generic == "warfarin" and how == "generic"


def test_every_data_rule_has_valid_level_and_actions():
    rules = json.loads((DATA_DIR / "red_flags.json").read_text(encoding="utf-8"))["rules"]
    assert len({r["id"] for r in rules}) == len(rules)
    for r in rules:
        assert r["level"] in {"RED", "AMBER"} and r["actions"]


def test_interaction_refs_exist():
    d = json.loads((DATA_DIR / "drugs.json").read_text(encoding="utf-8"))
    pairs = json.loads((DATA_DIR / "interactions.json").read_text(encoding="utf-8"))["pairs"]
    known = set(d["classes"]) | {x["generic"] for x in d["drugs"]}
    for p in pairs:
        assert p["a"] in known and p["b"] in known, p["id"]


def test_head_injury_on_warfarin_is_red():
    rep = report(meds=[("Uniwarfin", None)], symptoms=["fall", "head injury"], age=68)
    assert rep.triage == "RED" and "R03" in ids(rep)


def test_head_injury_without_blood_thinner_is_not_r03():
    rep = report(meds=[("Telma 40", None)], symptoms=["head injury"])
    assert "R03" not in ids(rep)


def test_warfarin_plus_combiflam_interaction():
    rep = report(meds=[("Uniwarfin", None), ("Combiflam", None)])
    assert any(h.id == "I01" and h.severity == "high" for h in rep.interactions)


def test_single_drug_does_not_interact_with_itself():
    rep = report(meds=[("Ecosprin", None)])  # aspirin is antiplatelet AND nsaid
    assert rep.interactions == []


def test_nitrate_plus_sildenafil_is_critical():
    rep = report(meds=[("Sorbitrate", None), ("Manforce", None)])
    assert rep.interactions[0].severity == "critical"


def test_penicillin_allergy_blocks_augmentin():
    clashes = find_allergy_clashes(["Penicillin (Ampicillin)"], med_facts([("Augmentin 625", None)]))
    assert clashes and clashes[0].severity == "critical"
    rep = report(meds=[("Augmentin 625", None)], allergies=["ampicillin"])
    assert "R25" in ids(rep) and rep.triage == "AMBER"


def test_hypoglycemia_rule_needs_diabetes_drug():
    assert "R07" in ids(report(meds=[("Amaryl", None)], symptoms=["confusion", "sweating"]))
    assert "R07" not in ids(report(meds=[("Telma", None)], symptoms=["confusion", "sweating"]))


def test_keyword_fallback_catches_hinglish():
    rep = report(raw="saanp ne kaata hai pair pe")
    assert "R11" in ids(rep) and rep.triage == "RED"


def test_keyword_fallback_not_used_for_symptoms_all_rules():
    # R01 requires chest pain as a structured symptom; the keyword alone must not fire it.
    assert "R01" not in ids(report(raw="bahut pasina aa raha hai"))


def test_vitals_derive_symptoms():
    assert "blood sugar below 70" in derive_symptoms([("blood_sugar_mg_dl", 52)])
    rep = report(meds=[("Human Mixtard 30/70", None)], vitals=[("blood_sugar_mg_dl", 52)])
    assert "R07" in ids(rep) and rep.triage == "RED"


def test_age_rules():
    assert "R22" in ids(report(symptoms=["fall"], age=70))
    assert "R22" not in ids(report(symptoms=["fall"], age=40))
    assert "R15" in ids(report(symptoms=["fever"], age=0.1))


def test_symptom_word_boundaries():
    # "pain" must not match the rule term "chest pain"
    assert "R21" not in ids(report(symptoms=["knee pain"]))


def test_rules_only_raise_triage():
    rep = report(meds=[("Uniwarfin", None)], symptoms=["head injury", "cough"])
    assert rep.triage == "RED"  # adding a harmless symptom never lowers it


def test_green_default_has_safety_net_message():
    rep = report(symptoms=["mild cough"])
    assert rep.triage == "GREEN" and any("112" in c for c in rep.checklist)
    assert any("112" in c for c in rep.checklist_hi)


def test_allergy_warning_is_not_duplicated():
    rep = report(meds=[("Augmentin 625", None)], allergies=["Penicillin"])
    assert "R25" in ids(rep)
    assert not any("the conflicting medicine" in c for c in rep.checklist)
    assert sum("Augmentin 625" in c and "Do not take" in c for c in rep.checklist) == 1
    assert "Show the allergy record to the doctor" in rep.checklist
    assert len(rep.checklist_hi) == len(rep.checklist)
    assert not any("वह दवा न लें" in c for c in rep.checklist_hi)


def test_every_rule_has_matching_hindi_actions():
    rules = json.loads((DATA_DIR / "red_flags.json").read_text(encoding="utf-8"))["rules"]
    for r in rules:
        assert r["name_hi"] and len(r["actions_hi"]) == len(r["actions"]), r["id"]


def test_hindi_checklist_lines_up_with_english():
    rep = report(meds=[("Uniwarfin", None), ("Combiflam", None)], symptoms=["head injury"])
    assert len(rep.checklist_hi) == len(rep.checklist)
    assert all(any("ऀ" <= ch <= "ॿ" for ch in line) for line in rep.checklist_hi)


@pytest.mark.parametrize("case", ["case1_fall_on_blood_thinner", "case2_allergy_conflict", "case3_confused_diabetic"])
def test_sample_cases_match_expected(case):
    exp = json.loads((SAMPLES_DIR / case / "case.json").read_text(encoding="utf-8"))["expected"]
    rep = report(meds=[(m["brand"], None) for m in exp["medications"]],
                 allergies=[a["substance"] for a in exp["allergies"]],
                 symptoms=exp["symptoms"], age=exp["patient"]["age"])
    assert rep.triage == exp["triage"]
    assert set(exp["rules_fired"]) <= ids(rep)
