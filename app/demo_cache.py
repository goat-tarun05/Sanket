"""Labelled backup for the built-in demo cases.

If Gemini is down or very slow while someone presents a demo case, Sanket can show a
result that real Gemini produced earlier for exactly the same inputs. It is used only
when (1) the inputs match a demo case byte for byte and (2) Gemini fails or misses the
deadline. The response says so (`demo_backup`) and the UI labels it. User inputs never
match, so real cases always go to Gemini or fail safely.

Saved results live in samples/<case>/cached_gemini.json, written by
scripts/record_demo_cache.py.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from collections.abc import Iterable
from functools import lru_cache
from typing import Any

from .config import SAMPLES_DIR
from .models import GxExtraction, GxVerification

log = logging.getLogger("sanket.demo_cache")
CACHE_FILE = "cached_gemini.json"
ENABLED = os.environ.get("DEMO_BACKUP", "1") != "0"
# How long to wait for Gemini on a demo case before showing the saved result.
DEADLINE_S = float(os.environ.get("DEMO_BACKUP_AFTER_S", "30"))


def fingerprint(images: Iterable[bytes], audio: bytes | None, text: str) -> str:
    """SHA-256 over the exact inputs; photo order does not matter."""
    digest = hashlib.sha256()
    digest.update(b"text:" + (text or "").replace("\r\n", "\n").strip().encode("utf-8"))
    for image_digest in sorted(hashlib.sha256(image).hexdigest() for image in images):
        digest.update(b"|image:" + image_digest.encode())
    if audio:
        digest.update(b"|audio:" + hashlib.sha256(audio).hexdigest().encode())
    return digest.hexdigest()


class Backup:
    """A saved real-Gemini result for one demo case."""

    def __init__(self, case_id: str, data: dict[str, Any]) -> None:
        self.case_id = case_id
        self.recorded_at = data["recorded_at"]
        self.extraction = GxExtraction.model_validate(data["extraction"])
        self.verification = (GxVerification.model_validate(data["verification"])
                             if data.get("verification") else None)


@lru_cache(maxsize=1)
def _index() -> dict[str, Backup]:
    """Every saved backup, keyed by input fingerprint."""
    backups: dict[str, Backup] = {}
    for path in sorted(SAMPLES_DIR.glob(f"*/{CACHE_FILE}")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            backups[data["fingerprint"]] = Backup(path.parent.name, data)
        except Exception as error:  # a broken backup file must never break the app
            log.warning("skipping demo backup", extra={"error": f"{path.parent.name}: {type(error).__name__}"})
    return backups


def find(input_fingerprint: str) -> Backup | None:
    """The saved result for these exact inputs, if backups are enabled and one exists."""
    return _index().get(input_fingerprint) if ENABLED else None
