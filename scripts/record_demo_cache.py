"""Run real Gemini on each demo case and save the result as its labelled backup.

Usage (needs GEMINI_API_KEY in the environment):
    python -m scripts.record_demo_cache            # all cases
    python -m scripts.record_demo_cache case1_fall_on_blood_thinner

Re-run this whenever a demo case's photos, text or voice note change, or the prompts change.
"""
from __future__ import annotations

import asyncio
import json
import mimetypes
import sys
from datetime import datetime, timezone

from app import gemini_client
from app.config import GEMINI_FALLBACK_MODEL, GEMINI_MODEL, SAMPLES_DIR
from app.demo_cache import CACHE_FILE, fingerprint
from app.gemini_client import MediaPart


def case_inputs(case: dict) -> tuple[list[bytes], bytes | None, str]:
    folder = SAMPLES_DIR / case["id"]
    images = [(folder / name).read_bytes() for name in case.get("images") or []]
    audio = None
    if case.get("audio"):
        # The browser converts audio to 16 kHz WAV, so a backup needs the converted bytes.
        raise SystemExit(f"{case['id']}: audio cases need the browser-converted WAV; record from the app instead.")
    text = case.get("text") or ""
    if case.get("text_file"):
        text = (folder / case["text_file"]).read_text(encoding="utf-8")
    return images, audio, text.replace("\r\n", "\n").strip()


async def record(case: dict) -> None:
    images, audio, text = case_inputs(case)
    media = [MediaPart(b, mimetypes.guess_type(n)[0] or "image/jpeg", f"image:{i}")
             for i, (b, n) in enumerate(zip(images, case["images"], strict=True), 1)]
    extraction = await gemini_client.extract(media, text)
    verification = await gemini_client.verify(media, text, extraction)
    out = {
        "_note": "Saved output of a real Gemini run, shown only as a labelled backup when Gemini is unavailable.",
        "case_id": case["id"],
        "fingerprint": fingerprint(images, audio, text),
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "models": [GEMINI_MODEL, GEMINI_FALLBACK_MODEL],
        "extraction": extraction.model_dump(),
        "verification": verification.model_dump(),
    }
    path = SAMPLES_DIR / case["id"] / CACHE_FILE
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"saved {path.relative_to(SAMPLES_DIR.parent)}: {len(extraction.medications)} medicines, "
          f"{len(verification.verdicts)} verdicts")


async def main(only: list[str]) -> None:
    cases = json.loads((SAMPLES_DIR / "index.json").read_text(encoding="utf-8"))["cases"]
    for case in cases:
        if not only or case["id"] in only:
            await record(case)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
