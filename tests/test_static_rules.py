"""Front-end rules: zero-build vanilla files, strict CSP, no HTML injection, calm styling."""
import re

from fastapi.testclient import TestClient

from app import main
from app.config import STATIC_DIR

HTML = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
JS = {p.name: p.read_text(encoding="utf-8") for p in STATIC_DIR.glob("*.js")}
CSS = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")
ALL = {"index.html": HTML, "styles.css": CSS, **JS}

# The only absolute URLs allowed in static/: the SVG namespace and the "Nearest hospitals" link.
ALLOWED_URLS = {"http://www.w3.org/2000/svg", "https://www.google.com/maps/search/hospital+near+me"}


def test_no_inline_scripts_or_handlers():
    assert not re.search(r"<script(?![^>]*\bsrc=)", HTML)
    assert not re.search(r"\son[a-z]+\s*=", HTML)


def test_no_inline_styles():
    for name, text in ALL.items():
        assert not re.search(r"\bstyle\s*=|\.style\.|setAttribute\(\s*[\"']style", text), name


def test_no_html_injection_apis():
    for name, text in JS.items():
        assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|new Function", text), name


def test_no_external_assets_or_urls():
    for name, text in ALL.items():
        urls = set(re.findall(r"https?://[^\s\"'<>)]+", text))
        assert urls <= ALLOWED_URLS, (name, urls - ALLOWED_URLS)
    assert not re.search(r"@import|url\(\s*[\"']?https?:", CSS)


def test_calm_styling_only():
    assert not re.search(r"gradient|backdrop-filter|blur\(|text-shadow|@font-face", CSS)


def test_hidden_attribute_always_wins():
    # Without this, `.alert.checking { display: flex }` kept the "check running" banner visible.
    assert re.search(r"\[hidden\]\s*\{\s*display:\s*none\s*!important", CSS)


def test_aria_labels_on_generic_elements_have_a_role():
    # Screen readers ignore aria-label on a plain div/span, so each needs a role.
    for tag in re.findall(r"<(?:div|span)\b[^>]*\baria-label[^>]*>", HTML):
        assert "role=" in tag, tag


def test_capture_is_marked_busy_while_analyzing():
    app_js = JS["app.js"]
    assert 'setAttribute("aria-busy", "true")' in app_js and 'removeAttribute("aria-busy")' in app_js


def test_capture_error_describes_the_analyze_button():
    assert re.search(r'id="analyze-btn"[^>]*aria-describedby="capture-error"', HTML)
    assert re.search(r'id="capture-error"[^>]*role="alert"', HTML)


def test_screen_changes_move_focus_to_the_new_heading():
    for screen in ("capture", "verify", "handoff"):
        assert re.search(rf'<h1 id="{screen}-title" tabindex="-1"', HTML), screen
    assert "heading.focus()" in JS["app.js"]


def test_csp_header_blocks_inline_and_external_code():
    csp = TestClient(main.app).get("/").headers["content-security-policy"]
    assert "script-src 'self'" in csp and "style-src 'self'" in csp and "'unsafe-inline'" not in csp
