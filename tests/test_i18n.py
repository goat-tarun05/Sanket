"""Bilingual parity: every UI text key exists in English and Hindi, and Hindi is Devanagari.

Pure Python: parses static/i18n.js, static/index.html and static/app.js directly.
"""
import re

from app.config import STATIC_DIR

JS = (STATIC_DIR / "i18n.js").read_text(encoding="utf-8")
APP = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
HTML = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
# Values that are the same in both languages on purpose.
SAME_IN_BOTH = {"byAI"}
TRIAGE_KEYS = {"RED", "AMBER", "GREEN", "REDmsg", "AMBERmsg", "GREENmsg"}


def _block(lang: str) -> dict[str, str]:
    start = JS.index(f"  {lang}: {{")
    end = JS.index("\n  },", start)
    return dict(re.findall(r'(\w+): "((?:[^"\\]|\\.)*)"', JS[start:end]))


EN, HI = _block("en"), _block("hi")


def _html_keys() -> set[str]:
    return set(re.findall(r'data-i18n(?:-placeholder|-aria)?="(\w+)"', HTML))


def _code_keys() -> set[str]:
    """Keys passed to t("...") in either script, plus keys picked from maps in app.js."""
    code = re.sub(r"/\*.*?\*/", "", APP + JS, flags=re.S)  # comments show usage examples like t("key")
    keys = set(re.findall(r'\bt\(\s*"(\w+)"', code))
    # STATUS_KEY / GROUPS maps, progress steps and recorder status keys are chosen at run time.
    keys |= set(re.findall(r'"((?:st|g|prog|rec|how)[A-Z0-9]\w*)"', APP))
    return keys | TRIAGE_KEYS


def test_parser_finds_both_languages():
    assert len(EN) > 100 and len(HI) > 100  # guards against the parser silently finding nothing


def test_same_keys_in_english_and_hindi():
    assert set(EN) == set(HI), f"only en: {set(EN) - set(HI)}; only hi: {set(HI) - set(EN)}"


def test_every_html_key_exists_in_both_languages():
    keys = _html_keys()
    assert len(keys) > 40
    assert not sorted(keys - set(EN)), "missing in en"
    assert not sorted(keys - set(HI)), "missing in hi"


def test_every_code_key_exists_in_both_languages():
    keys = _code_keys()
    assert len(keys) > 60
    assert not sorted(keys - set(EN)), sorted(keys - set(EN))
    assert not sorted(keys - set(HI)), sorted(keys - set(HI))


def test_no_empty_translations():
    assert not [key for key, value in {**EN, **HI}.items() if not value.strip()]


def test_placeholders_match_between_languages():
    def placeholders(text: str) -> set[str]:
        return set(re.findall(r"\{(\w+)\}", text))
    mismatched = sorted(key for key in EN if placeholders(EN[key]) != placeholders(HI[key]))
    assert not mismatched, mismatched


def test_hindi_values_are_devanagari():
    not_hindi = sorted(k for k, v in HI.items()
                       if k not in SAME_IN_BOTH and k != "langBtn" and not DEVANAGARI.search(v))
    assert not not_hindi, not_hindi
