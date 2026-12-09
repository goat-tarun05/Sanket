# Sanket: chaos in, clarity out

[![CI](https://github.com/goat-tarun05/Sanket/actions/workflows/ci.yml/badge.svg)](https://github.com/goat-tarun05/Sanket/actions/workflows/ci.yml)

**Sanket** (Hindi for *signal*) turns the chaos of a medical emergency (a panicked voice note in Hinglish, photos of crumpled prescriptions, a WhatsApp message) into a **verified, structured handoff** that a doctor can act on in seconds.

> Built for PromptWars × In AI Era: *From Chaos to Action: The Gemini Life Bridge*.

**Live demo:** `<CLOUD_RUN_URL>`

---

## The problem
In the "golden hour" after an emergency, families arrive at the hospital with papers, strips and half-remembered facts. Critical details (a blood thinner, a penicillin allergy written on a 2019 discharge summary) get lost or contradicted. AI can read this chaos, but **AI that is confidently wrong is dangerous**. So Sanket never acts on unverified output.

## How it works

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

1. **Capture:** record a voice note (any language), add up to 4 photos, and/or paste a message.
2. **Gemini extraction:** one multimodal call returns strict JSON (patient, medicines, allergies, conditions, symptoms, vitals), and **every fact carries its source and an exact evidence quote**. Contradictions between inputs are recorded, never silently resolved.
3. **Verification (4 layers):**
   - **Schema guard:** output must parse into Pydantic models, with retry and a fallback model.
   - **Evidence check (deterministic):** a quote attributed to the text or transcript must appear there word-for-word.
   - **Gemini auditor:** a *second, independent* Gemini call re-reads the raw inputs and marks each fact supported / partially supported / unsupported / contradicted, and lists anything the first pass **missed**.
   - **Drug dictionary:** medicine names are normalised against common Indian brands (Ecosprin → aspirin, Glycomet → metformin…); unknown names must be confirmed.
4. **Safety rules (no AI):** 25 red-flag rules (stroke, heart attack, head injury on blood thinners, hypoglycaemia, snakebite, poisoning…), with Hinglish keyword fallbacks, plus 25 dangerous drug combinations and allergy cross-reactivity. **Rules can only raise urgency, never lower it.**
5. **Human in the loop:** the *Generate handoff* button stays locked until every uncertain item and every conflict has been decided by a person.
6. **Act:** an SBAR handoff card (the format clinicians use), a QR code for the hospital desk, read-aloud, print, a **FHIR R4** bundle for hospital systems, and one-tap 112 / 108 calls.

## The demo moment
Load the demo case **"Allergy nobody remembered"**: the voice note says *"koi allergy nahi hai"*, a 2019 discharge summary says **penicillin allergy**, and today's prescription has **Augmentin** (a penicillin). Sanket shows the conflict, flags a critical allergy clash, and blocks the handoff until a human resolves it.

**Demo backup.** Each demo case has a saved result from a real Gemini run (`samples/<case>/cached_gemini.json`). It is used only when the inputs match a demo case byte for byte *and* Gemini fails or takes longer than 30 s (`DEMO_BACKUP_AFTER_S`). The screen then says so in a labelled box. Real cases never match, so they always go to Gemini or fail safely. Turn it off with `DEMO_BACKUP=0`. To refresh the saved results after changing a case or a prompt, run `python -m scripts.record_demo_cache`.

## Google services used
| Service | Use |
|---|---|
| **Gemini API** (`google-genai`) | Multimodal extraction (image + audio + text) and an independent audit, both with structured output |
| **Cloud Run** | Serverless hosting, HTTPS, autoscaling |
| **Cloud Build / Artifact Registry** | `gcloud run deploy --source .` builds the container |
| **Secret Manager** | Stores `GEMINI_API_KEY` (never in code or the image) |
| **Cloud Logging** | Structured JSON logs (no patient data logged) |
| **Google Maps** | "Nearest hospitals" link (no location sent to our server) |

## Security and privacy
- Nothing is stored: inputs are processed in memory and discarded; logs contain only counts, latency and triage level.
- Upload validation: MIME allow-list, **magic-byte checks**, size caps (8 MB per photo, 10 MB audio, 45 MB per request), text length cap.
- Strict **Content-Security-Policy** (no inline scripts, no third-party scripts), HSTS, `nosniff`, `frame-ancestors 'none'`, a no-referrer policy, and a Permissions-Policy limited to the microphone and camera.
- Per-IP rate limiting; generic error messages; the container runs as a non-root user.
- All rendering uses `textContent` (no HTML injection from AI output).

## Accessibility
Semantic HTML landmarks, a skip link, labelled controls, full keyboard use with visible focus, `aria-live` progress and pending counters, status shown by **icon + text + colour** (never colour alone), 48 px touch targets, `prefers-reduced-motion`, read-aloud of the handoff, and a print stylesheet. Voice input in any language helps people who can't type in English.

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
pytest -q      # 70 tests; Gemini is faked, no key needed
```
The tests cover the rules engine, drug normalisation, interactions, allergy clashes, keyword fallback, the three sample cases, upload validation, rate limiting, the verifier failing safe, the two-phase stream, the demo backup, handoff/FHIR generation, English/Hindi text parity, and the front-end rules (no inline code, no `innerHTML`, no external assets, strict CSP).

GitHub Actions runs all of this on every push, then builds the Docker image and checks that `/health` answers.

## Deploy to Cloud Run
```bash
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
printf "%s" "$GEMINI_API_KEY" | gcloud secrets create gemini-api-key --data-file=-
gcloud run deploy sanket --source . --region asia-south1 --allow-unauthenticated \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest --memory 512Mi --min-instances 1 --timeout 120
```
(The Cloud Run service account needs the *Secret Manager Secret Accessor* role on the secret.)

## Project layout
```
app/          FastAPI app: main (API), gemini_client, verifier, rules, handoff (SBAR/FHIR/QR), security, models
data/         drugs.json · interactions.json · red_flags.json   (curated, human-readable)
prompts/      extraction and verifier system prompts, SBAR template
static/       accessible single-page UI (vanilla JS, no build step)
samples/      3 fictional, watermarked demo cases with expected outputs
tests/        pytest suite
```

---
**Decision support only. Not a medical diagnosis.** In an emergency in India call **112** (ambulance **108**). All demo patients, doctors and clinics are fictional. The medical data is a demo set of well-known interactions and standard first-aid advice, not a clinical database.
