"""Bilingual parity: every UI text key exists in English and Hindi, and Hindi is Devanagari."""
import re

from app.config import STATIC_DIR

JS = (STATIC_DIR / "i18n.js").read_text(encoding="utf-8")
APP = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
HTML = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
# Values that are the same in both languages on purpose.
SAME_IN_BOTH = {"byAI"}


def _block(lang: str) -> dict[str, str]:
    start = JS.index(f"  {lang}: {{")
    end = JS.index("\n  },", start)
    return dict(re.findall(r'(\w+): "((?:[^"\\]|\\.)*)"', JS[start:end]))


EN, HI = _block("en"), _block("hi")


def _used_keys() -> set[str]:
    keys = set(re.findall(r'\bt\(\s*"(\w+)"', APP))
    keys |= set(re.findall(r'data-i18n(?:-placeholder|-aria)?="(\w+)"', HTML))
    # keys chosen in code: STATUS_KEY / GROUPS maps, triage levels, progress steps, rec status keys
    keys |= set(re.findall(r'"((?:st|g|prog|rec|how)[A-Z0-9]\w*)"', APP))
    keys |= {"RED", "AMBER", "GREEN", "REDmsg", "AMBERmsg", "GREENmsg"}
    return keys


def test_same_keys_in_english_and_hindi():
    assert len(EN) > 100  # guards against the parser silently finding nothing
    assert set(EN) == set(HI), f"only en: {set(EN) - set(HI)}; only hi: {set(HI) - set(EN)}"


def test_every_used_key_is_defined():
    missing = sorted(k for k in _used_keys() if k not in EN)
    assert not missing, missing


def test_hindi_values_are_devanagari():
    not_hindi = sorted(k for k, v in HI.items()
                       if k not in SAME_IN_BOTH and k != "langBtn" and not DEVANAGARI.search(v))
    assert not not_hindi, not_hindi
