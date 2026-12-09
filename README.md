# Sanket: chaos in, clarity out

[![CI](https://github.com/goat-tarun05/Sanket/actions/workflows/ci.yml/badge.svg)](https://github.com/goat-tarun05/Sanket/actions/workflows/ci.yml)

**Sanket** (Hindi for *signal*) turns the chaos of a medical emergency (a panicked voice note in Hinglish, photos of crumpled prescriptions, a WhatsApp message) into a **verified, structured handoff** that a doctor can act on in seconds.

> Built for PromptWars × In AI Era: *From Chaos to Action: The Gemini Life Bridge*.

**Live demo:** https://sanket-r2xa.onrender.com (free hosting: the first visit after a quiet spell takes about 30–50 s to wake up)

---

## Chosen vertical and persona
**Vertical: Healthcare, emergency medical intake and handoff.**

- **Main persona:** a frightened family member at home or on the way to hospital, often typing or speaking in Hindi or Hinglish, holding a pile of old prescriptions and medicine strips, with no time to read long text.
- **Second persona:** the doctor or triage nurse who receives the patient and needs the key facts in under a minute.
- **Context-aware decisions:** the advice changes with what Sanket finds about this patient (medicines, age, pregnancy, vitals, allergies), as described under *Approach and logic*.

## The problem
In the "golden hour" after an emergency, families arrive at the hospital with papers, strips and half-remembered facts. Critical details (a blood thinner, a penicillin allergy written on a 2019 discharge summary) get lost or contradicted. AI can read this chaos, but **AI that is confidently wrong is dangerous**. So Sanket never acts on unverified output.

## Approach and logic
Sanket splits the work between AI and fixed rules (a neuro-symbolic design):

- **Gemini reads, in two passes.** The first call turns photos, voice and text into structured facts, each with the exact words it came from. A second, independent call audits those facts against the raw inputs.
- **Code decides.** Triage, drug interactions, allergy clashes, the SBAR handoff, the QR code and the FHIR record all come from deterministic code and human-readable data files (`data/*.json`), never from Gemini.
- **A person confirms (a hard lock).** Anything not clearly verified, and every conflict between sources, must be decided by the user before the handoff button unlocks. The server rebuilds the safety report from the confirmed facts, so the handoff never depends on unconfirmed AI output.
- **Honest labels.** A "Matches source" badge means the quote was found in the inputs and the auditor agreed. It does not mean the fact is medically correct: Sanket has no clinical validation, its 25 red-flag rules and drug list are a prototype knowledge base, and every handoff is marked as decision support for a professional to confirm.

The decisions depend on the patient's context: the same symptom leads to different advice depending on the medicines found (for example, a head injury on a blood thinner is RED), the patient's age (rules for infants and older adults), pregnancy, measured vitals (blood sugar, BP, SpO2, temperature) and known allergies. Rules can only raise urgency, never lower it.

## How the solution works

```mermaid
flowchart LR
  A[Voice note<br/>Photos<br/>Text] --> B[Gemini<br/>multimodal extraction<br/>structured JSON]
  B --> C{Verification}
  C --> C1[1. Schema guard<br/>Pydantic]
  C --> C2[2. Evidence check<br/>quote must exist in source]
  C --> C3[3. Gemini auditor<br/>independent 2nd pass]
  C --> C4[4. Drug dictionary<br/>74 drugs, Indian brands]
  C1 & C2 & C3 & C4 --> D[Rules engine<br/>25 red flags · 25 interactions<br/>allergy clashes, no AI]
  D --> E[Human confirms<br/>every flagged item<br/>and conflict]
  E --> F[SBAR handoff · QR · FHIR<br/>built only from confirmed facts]
```

1. **Capture:** record a voice note (English, Hindi or Hinglish; Gemini can also read other languages, but they are untested), add up to 4 photos, and/or paste a message.
2. **Gemini extraction:** one multimodal call returns strict JSON (patient, medicines, allergies, conditions, symptoms, vitals), and **every fact carries its source and an exact evidence quote**. Contradictions between inputs are recorded, never silently resolved.
3. **Verification (4 layers):**
   - **Schema guard:** output must parse into Pydantic models, with retry and a fallback model.
   - **Evidence check (deterministic):** a quote attributed to the text or transcript must appear there word-for-word.
   - **Gemini auditor:** a *second, independent* Gemini call re-reads the raw inputs and marks each fact supported / partially supported / unsupported / contradicted, and lists anything the first pass **missed**.
   - **Drug dictionary:** medicine names are normalised against common Indian brands (Ecosprin → aspirin, Glycomet → metformin…); unknown names must be confirmed.
4. **Safety rules (no AI):** 25 red-flag rules (stroke, heart attack, head injury on blood thinners, hypoglycaemia, snakebite, poisoning…), with Hinglish keyword fallbacks, plus 25 dangerous drug combinations and allergy cross-reactivity. **Rules can only raise urgency, never lower it.**
5. **Human in the loop:** the *Generate handoff* button stays locked until every uncertain item and every conflict has been decided by a person. A "How Sanket checked this" panel shows the counts from each check.
6. **Act:** an SBAR handoff card (the format clinicians use), a QR code for the hospital desk, read-aloud, print, a **FHIR R4** bundle for hospital systems, and one-tap 112 / 108 calls.

**Speed:** results arrive in two phases over one request. The first-pass facts and the rules-engine triage appear after about 7–10 s; decisions unlock when the independent audit finishes.

**Language:** the whole interface switches between English and Hindi (Devanagari). In Hindi, the family gets a Hindi "what to do now" checklist and Hindi read-aloud; the SBAR handoff for the doctor stays in English.

## The demo moment
Load the demo case **"Allergy nobody remembered"**: the voice note says *"koi allergy nahi hai"*, a 2019 discharge summary says **penicillin allergy**, and today's prescription has **Augmentin** (a penicillin). Sanket shows the conflict, flags a critical allergy clash, and blocks the handoff until a human resolves it.

**Demo backup.** Each demo case has a saved result from a real Gemini run (`samples/<case>/cached_gemini.json`). It is used only when the inputs match a demo case byte for byte *and* Gemini fails or takes longer than 30 s (`DEMO_BACKUP_AFTER_S`). The screen then says so in a labelled box. Real cases never match, so they always go to Gemini or fail safely. Turn it off with `DEMO_BACKUP=0`. To refresh the saved results after changing a case or a prompt, run `python -m scripts.record_demo_cache`.

## Google services used
| Service | Use |
|---|---|
| **Gemini API** (`google-genai`) | Multimodal extraction (image + audio + text) and an independent audit, both with structured output |
| **Google Maps** | "Nearest hospitals" link (no location sent to our server) |

The live demo is hosted on Render from the same Docker image. It also deploys to Google Cloud Run unchanged (see *Deploy* below).

## Security and privacy
- Nothing is stored: inputs are processed in memory and discarded; logs contain only counts, latency and triage level.
- Upload validation: MIME allow-list, **magic-byte checks**, size caps (8 MB per photo, 10 MB audio, 45 MB per request), text length cap.
- Strict **Content-Security-Policy** (no inline scripts, no third-party scripts), HSTS, `nosniff`, `frame-ancestors 'none'`, a no-referrer policy, and a Permissions-Policy limited to the microphone and camera.
- Per-IP rate limiting keyed on an address the client cannot forge: the edge proxy's `CF-Connecting-IP` header (set by `CLIENT_IP_HEADER` in the Docker image), else the TCP peer. `X-Forwarded-For` is never trusted. Generic error messages; the container runs as a non-root user.
- All rendering uses `textContent` (no HTML injection from AI output).

## Accessibility
English and Hindi interface (the choice is remembered), semantic HTML landmarks, a skip link, labelled controls, full keyboard use with visible focus, `aria-live` progress and pending counters, status shown by **icon + text + colour** (never colour alone), 48 px touch targets, `prefers-reduced-motion`, read-aloud of the handoff, and a print stylesheet. Voice input in Hindi or Hinglish helps people who can't type in English.

## Assumptions made
- Sanket is **decision support, not diagnosis**. A person confirms every uncertain fact, and the advice is standard first aid plus "see a doctor / call 112".
- Users are in **India**: emergency numbers 112 and 108, common Indian medicine brands, and inputs in English, Hindi or Hinglish.
- The user has a phone or computer with a modern browser and an internet connection; Gemini is reachable from the server.
- The medical data is a **demo set**: 74 common drugs, 25 dangerous combinations and 25 red-flag rules. Medicines outside the dictionary are flagged for the user to check, not guessed.
- Vital-sign thresholds are standard adult first-aid thresholds (for example, blood sugar below 70 mg/dL, SpO2 below 92%).
- Photos are of printed or handwritten documents that a person could read; images that are blurry or not medical are reported, not guessed.
- There are no accounts and no saved history: each case stands alone, and nothing is stored on the server. Processing is stateless and in memory; no patient data is written to disk or logs.
- **One patient per session.** All inputs in a session are assumed to describe the same person; Sanket does not separate several patients.
- **The browser prepares the media.** Photos you add are scaled to at most 1600 px and re-saved as JPEG, and voice notes are converted to 16 kHz mono WAV, before upload. This keeps uploads small and gives the server one audio format to check.
- All demo patients, doctors and clinics are fictional.

## How the evaluation areas are covered
| Area | Where to look |
|---|---|
| Code quality | Small modules with one job each (`app/`), typed Pydantic models, ruff and mypy clean, CI on every push |
| Security | `app/security.py` (CSP, upload checks, rate limit), no storage, the API key only in the host's secret settings (never in code or the image), non-root container |
| Efficiency | Photos resized to 1600 px and audio converted to 16 kHz mono in the browser before upload; low Gemini thinking level; rules data loaded once and cached; first look streamed before the audit finishes |
| Testing | 136 pytest tests (rules, verifier verdicts, handoff and FHIR/LOINC, API, streaming, demo backup, upload checks, Hindi parity, front-end rules), run in GitHub Actions with strict ruff and mypy checks and a Docker smoke test |
| Accessibility | Keyboard and screen-reader support, status by icon + text + colour, Hindi interface, voice input, read-aloud |
| Problem alignment | Messy voice, photo and text input → verified checklist, alert and handoff, with every fact checked before any action is suggested |

## Run locally
```bash
python -m venv .venv && .venv/Scripts/activate      # Windows (use source .venv/bin/activate on macOS/Linux)
pip install -r requirements-dev.txt
set GEMINI_API_KEY=your-key                          # PowerShell: $env:GEMINI_API_KEY="your-key"
uvicorn app.main:app --reload --port 8080
```
Open http://localhost:8080.

## Tests
```bash
pip install -r requirements-dev.txt
ruff check .   # lint, including security checks
mypy           # type check of app/
pytest -q      # 136 tests; Gemini is faked, no key needed
```
The tests cover the rules engine, drug normalisation, interactions, allergy clashes, keyword fallback, the three sample cases, upload validation, rate limiting, the verifier failing safe, Gemini retry and fallback order, the two-phase stream, the demo backup, handoff/FHIR generation, English/Hindi text parity, and the front-end rules (no inline code, no `innerHTML`, no external assets, strict CSP).

GitHub Actions runs all of this on every push, then builds the Docker image and checks that `/health` answers.

## Deploy
**Render (live demo).** New Web Service from this repo, runtime *Docker*, health check path `/health`, and one environment variable, `GEMINI_API_KEY`. Render sets `PORT`, which the container reads. Every push to `main` redeploys.

**Google Cloud Run (same image).**
```bash
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
printf "%s" "$GEMINI_API_KEY" | gcloud secrets create gemini-api-key --data-file=-
gcloud run deploy sanket --source . --region asia-south1 --allow-unauthenticated \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest --memory 512Mi --min-instances 1 --timeout 120
```
(The Cloud Run service account needs the *Secret Manager Secret Accessor* role on the secret.)

## Project layout
```
app/          FastAPI app: main (API), gemini_client, verifier, rules, handoff (SBAR/FHIR/QR), security, models, demo_cache
data/         drugs.json · interactions.json · red_flags.json   (curated, human-readable, English + Hindi actions)
prompts/      extraction and verifier system prompts (the SBAR handoff is built in code, not by Gemini)
static/       accessible single-page UI (vanilla JS, no build step), i18n.js holds English and Hindi text
samples/      3 fictional, watermarked demo cases with expected outputs and saved Gemini results
scripts/      record_demo_cache.py (refreshes the saved demo results)
tests/        pytest suite
.github/      CI workflow
```

---
**Decision support only. Not a medical diagnosis.** In an emergency in India call **112** (ambulance **108**). All demo patients, doctors and clinics are fictional. The medical data is a demo set of well-known interactions and standard first-aid advice, not a clinical database.
