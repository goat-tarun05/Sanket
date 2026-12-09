"use strict";
/* Sanket front end: capture -> verify (human-in-the-loop) -> handoff. No frameworks.
   All visible text goes through t() from i18n.js (English / Hindi). */

/** Shorthand for document.getElementById. */
const $ = (id) => document.getElementById(id);

/* ---------- Settings ---------- */
const MAX_IMAGES = 4;
const MAX_RECORD_MS = 120000;
const RECORD_TICK_MS = 1000;
const MAX_IMAGE_DIMENSION_PX = 1600;
const JPEG_QUALITY = 0.85;
const TARGET_SAMPLE_RATE_HZ = 16000;
const PROGRESS_STEP_INTERVAL_MS = 6000;
const SPEECH_RATE = 0.95;
const DOWNLOAD_URL_LIFETIME_MS = 500;
const SCREENS = ["capture", "verify", "handoff"];
const DEVANAGARI = /[ऀ-ॿ]/;

/* WAV (PCM, 16-bit, mono) header layout. */
const WAV_HEADER_BYTES = 44;
const BYTES_PER_SAMPLE = 2;
const BITS_PER_SAMPLE = 16;
const PCM_FORMAT = 1;
const MONO = 1;
const FMT_CHUNK_BYTES = 16;
const INT16_MIN = 0x8000;
const INT16_MAX = 0x7fff;

const state = {
  images: [],        // File[] (already compressed)
  audio: null,       // Blob (audio/wav)
  analysis: null,    // AnalyzeResponse
  decisions: {},     // itemId -> "keep" | "remove"
  choices: {},       // conflictId -> "a" | "b" | "unknown"
  handoff: null,
  screen: "capture",
  recLabel: "recStart",                 // i18n key for the record button
  recStatus: { key: "recIdle", n: "" }, // i18n key + param for the status line
};

/* ---------- DOM helper: builds elements with textContent only (no HTML injection) ---------- */

/**
 * Create an element. Attributes starting with "on" become event listeners;
 * children are nodes or text (never parsed as HTML).
 * @param {string} tag
 * @param {Object<string, *>} [attrs]
 * @param {...(Node|string|number|null|Array)} children
 * @returns {HTMLElement}
 */
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (name === "class") node.className = value;
    else if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

/**
 * Show (or with an empty message, hide) the capture-screen error.
 * @param {string} message
 */
function showError(message) {
  const box = $("capture-error");
  box.textContent = message;
  box.hidden = !message;
}

/**
 * Switch screens, update the progress steps and move focus to the new heading.
 * @param {"capture"|"verify"|"handoff"} screen
 */
function goTo(screen) {
  state.screen = screen;
  const current = SCREENS.indexOf(screen);
  SCREENS.forEach((id, index) => {
    $(id).hidden = id !== screen;
    const stepItem = $(`step-${index + 1}`);
    if (index === current) stepItem.setAttribute("aria-current", "step");
    else stepItem.removeAttribute("aria-current");
    stepItem.classList.toggle("done", index < current);
  });
  window.scrollTo({ top: 0 });
  const heading = $(`${screen}-title`);
  if (heading) heading.focus();
}

/* ---------- Media: image compression and audio -> 16 kHz mono WAV ---------- */

/**
 * Scale a photo down to MAX_IMAGE_DIMENSION_PX and re-encode it as JPEG.
 * @param {File} file
 * @returns {Promise<File>}
 */
async function compressImage(file) {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, MAX_IMAGE_DIMENSION_PX / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY));
  const name = (file.name || "photo").replace(/\.\w+$/, "") + ".jpg";
  return new File([blob], name, { type: "image/jpeg" });
}

/**
 * Decode any browser-playable audio and resample it to mono PCM at TARGET_SAMPLE_RATE_HZ.
 * @param {Blob} blob
 * @returns {Promise<Float32Array>}
 */
async function decodeToMonoPcm(blob) {
  const audioContext = new (window.AudioContext || window.webkitAudioContext)();
  const decoded = await audioContext.decodeAudioData(await blob.arrayBuffer());
  audioContext.close();
  const frames = Math.ceil(decoded.duration * TARGET_SAMPLE_RATE_HZ);
  const offline = new OfflineAudioContext(MONO, frames, TARGET_SAMPLE_RATE_HZ);
  const source = offline.createBufferSource();
  source.buffer = decoded;
  source.connect(offline.destination);
  source.start();
  return (await offline.startRendering()).getChannelData(0);
}

/**
 * Write the 44-byte RIFF/WAVE header for 16-bit mono PCM.
 * @param {DataView} dataView
 * @param {number} dataBytes size of the sample data
 */
function writeWavHeader(dataView, dataBytes) {
  const writeAscii = (offset, text) => {
    [...text].forEach((char, index) => dataView.setUint8(offset + index, char.charCodeAt(0)));
  };
  const byteRate = TARGET_SAMPLE_RATE_HZ * MONO * BYTES_PER_SAMPLE;
  writeAscii(0, "RIFF");
  dataView.setUint32(4, WAV_HEADER_BYTES - 8 + dataBytes, true);
  writeAscii(8, "WAVE");
  writeAscii(12, "fmt ");
  dataView.setUint32(16, FMT_CHUNK_BYTES, true);
  dataView.setUint16(20, PCM_FORMAT, true);
  dataView.setUint16(22, MONO, true);
  dataView.setUint32(24, TARGET_SAMPLE_RATE_HZ, true);
  dataView.setUint32(28, byteRate, true);
  dataView.setUint16(32, MONO * BYTES_PER_SAMPLE, true);
  dataView.setUint16(34, BITS_PER_SAMPLE, true);
  writeAscii(36, "data");
  dataView.setUint32(40, dataBytes, true);
}

/**
 * Convert any recording or audio file to a 16 kHz mono 16-bit WAV blob.
 * @param {Blob} blob
 * @returns {Promise<Blob>}
 */
async function toWav(blob) {
  const samples = await decodeToMonoPcm(blob);
  const dataBytes = samples.length * BYTES_PER_SAMPLE;
  const buffer = new ArrayBuffer(WAV_HEADER_BYTES + dataBytes);
  const dataView = new DataView(buffer);
  writeWavHeader(dataView, dataBytes);
  for (let index = 0; index < samples.length; index++) {
    const sample = Math.max(-1, Math.min(1, samples[index]));
    const value = sample < 0 ? sample * INT16_MIN : sample * INT16_MAX;
    dataView.setInt16(WAV_HEADER_BYTES + index * BYTES_PER_SAMPLE, value, true);
  }
  return new Blob([buffer], { type: "audio/wav" });
}

/**
 * Set the recorder status line (kept in state so a language switch can redraw it).
 * @param {string} key i18n key
 * @param {string|number} [param]
 */
function setRecStatus(key, param = "") {
  state.recStatus = { key, n: param };
  $("rec-status").textContent = t(key, { n: param });
}

/**
 * Set the record button's label.
 * @param {string} key i18n key
 */
function setRecLabel(key) {
  state.recLabel = key;
  $("rec-label").textContent = t(key);
}

/**
 * Keep a voice note (or clear it with null) and show it in the player.
 * @param {Blob|null} blob
 * @param {string} [statusKey]
 * @param {string|number} [param]
 */
function setAudio(blob, statusKey = "recIdle", param = "") {
  state.audio = blob;
  const player = $("rec-player");
  if (player.src) URL.revokeObjectURL(player.src);
  player.src = blob ? URL.createObjectURL(blob) : "";
  player.hidden = !blob;
  setRecStatus(blob ? statusKey : "recIdle", param);
}

/* ---------- Recording ---------- */
let recorder = null;
let chunks = [];
let recTimer = null;
let recStart = 0;

/**
 * Called when recording stops: release the microphone and convert the recording to WAV.
 * @param {MediaStream} stream
 */
async function finishRecording(stream) {
  clearInterval(recTimer);
  stream.getTracks().forEach((track) => track.stop());
  $("rec-btn").setAttribute("aria-pressed", "false");
  setRecLabel("recAgain");
  setRecStatus("recProcessing");
  try {
    const wav = await toWav(new Blob(chunks, { type: recorder.mimeType }));
    setAudio(wav, "recReady", Math.round((Date.now() - recStart) / 1000));
  } catch {
    setRecStatus("recFailed");
  }
}

/** Start recording, or stop the recording in progress (auto-stops at MAX_RECORD_MS). */
async function toggleRecording() {
  if (recorder && recorder.state === "recording") {
    recorder.stop();
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    chunks = [];
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (event) => event.data.size && chunks.push(event.data);
    recorder.onstop = () => finishRecording(stream);
    recorder.start();
    recStart = Date.now();
    $("rec-btn").setAttribute("aria-pressed", "true");
    setRecLabel("recStop");
    recTimer = setInterval(() => {
      const elapsedMs = Date.now() - recStart;
      setRecStatus("recRunning", Math.floor(elapsedMs / 1000));
      if (elapsedMs >= MAX_RECORD_MS) recorder.stop();
    }, RECORD_TICK_MS);
  } catch {
    setRecStatus("micDenied");
  }
}

/* ---------- Photos ---------- */

/** Redraw the photo thumbnails, releasing the previous preview URLs. */
function renderThumbs() {
  const list = $("thumbs");
  list.querySelectorAll("img").forEach((image) => URL.revokeObjectURL(image.src));
  list.replaceChildren(...state.images.map((file, index) => {
    const removePhoto = () => {
      state.images.splice(index, 1);
      renderThumbs();
    };
    return el("li", {},
      el("img", { src: URL.createObjectURL(file), alt: t("photoAlt", { n: index + 1 }) }),
      el("button", { type: "button", "aria-label": t("photoRemove", { n: index + 1 }), onclick: removePhoto }, "×"));
  }));
}

/**
 * Compress and add photos, up to MAX_IMAGES.
 * @param {File[]} files
 */
async function addImages(files) {
  showError("");
  for (const file of files) {
    if (state.images.length >= MAX_IMAGES) {
      showError(t("photoMax", { n: MAX_IMAGES }));
      break;
    }
    if (!file.type.startsWith("image/")) continue;
    try {
      state.images.push(await compressImage(file));
    } catch {
      showError(t("photoBad", { n: file.name }));
    }
  }
  renderThumbs();
}

/* ---------- Demo cases ---------- */
let samples = [];

/** Fill the demo-case menu (optional: the app works without it). */
async function loadSampleList() {
  try {
    const response = await fetch("/samples/index.json");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    samples = (await response.json()).cases || [];
    const select = $("sample-select");
    samples.forEach((sample) => select.append(el("option", { value: sample.id }, sample.title)));
  } catch {
    /* demo list is optional */
  }
}

/**
 * Fetch one file of a demo case; throws on any HTTP error.
 * @param {string} caseId
 * @param {string} name
 * @returns {Promise<Response>}
 */
async function fetchSampleFile(caseId, name) {
  const response = await fetch(`/samples/${caseId}/${name}`);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response;
}

/** Load the selected demo case's photos, text and voice note into the capture screen. */
async function loadSample() {
  const sample = samples.find((candidate) => candidate.id === $("sample-select").value);
  if (!sample) return;
  showError("");
  try {
    const images = [];
    for (const name of sample.images || []) {
      const blob = await (await fetchSampleFile(sample.id, name)).blob();
      images.push(new File([blob], name, { type: blob.type || "image/jpeg" }));
    }
    let text = sample.text || "";
    if (sample.text_file) text = await (await fetchSampleFile(sample.id, sample.text_file)).text();
    const audio = sample.audio ? await toWav(await (await fetchSampleFile(sample.id, sample.audio)).blob()) : null;
    state.images = images;
    renderThumbs();
    $("free-text").value = text;
    setAudio(audio, audio ? "sampleVoice" : undefined);
  } catch {
    showError(t("sampleError"));
  }
}

/* ---------- Analyze ---------- */
let analyzeToken = 0;

/**
 * The capture screen's inputs as multipart form data.
 * @param {string} text
 * @returns {FormData}
 */
function buildAnalyzeForm(text) {
  const form = new FormData();
  state.images.forEach((file) => form.append("images", file, file.name));
  if (state.audio) form.append("audio", state.audio, "voice.wav");
  form.append("text", text);
  return form;
}

/**
 * Show the progress spinner, stepping through its messages until stopped.
 * @returns {function(): void} stops the spinner
 */
function startProgress() {
  const steps = ["prog1", "prog2"]; // the independent check runs after the first look is shown
  let step = 0;
  $("progress").hidden = false;
  $("progress-text").textContent = t(steps[0]);
  const ticker = setInterval(() => {
    step = Math.min(step + 1, steps.length - 1);
    $("progress-text").textContent = t(steps[step]);
  }, PROGRESS_STEP_INTERVAL_MS);
  return () => {
    clearInterval(ticker);
    $("progress").hidden = true;
  };
}

/**
 * Mark the capture screen busy (or idle) for assistive technology and block a second submit.
 * @param {boolean} busy
 */
function setCaptureBusy(busy) {
  $("analyze-btn").disabled = busy;
  if (busy) $("capture").setAttribute("aria-busy", "true");
  else $("capture").removeAttribute("aria-busy");
}

/** Fail safe: keep the first-pass facts, but nothing counts as verified. */
function showUnverifiedFirstLook() {
  showAnalysis({ ...state.analysis, verifier_pending: false, verifier_ran: false }, false);
}

/**
 * Handle one NDJSON message from /api/analyze.
 * @param {{phase: string, data?: Object, detail?: string}} message
 * @param {function(): void} stopProgress
 */
function handleAnalyzeMessage(message, stopProgress) {
  if (message.phase === "extracted") {
    stopProgress();
    showAnalysis(message.data, true);
    goTo("verify");
  } else if (message.phase === "verified") {
    stopProgress();
    const firstResult = state.screen !== "verify";
    const hadFirstLook = Boolean(state.analysis && state.analysis.verifier_pending);
    showAnalysis(message.data, false);
    if (hadFirstLook && !message.data.demo_backup) {
      $("pending").textContent = t("checkDone") + " " + $("pending").textContent;
    }
    if (firstResult) goTo("verify");
  } else if (message.phase === "error" && state.analysis) {
    showUnverifiedFirstLook();
    $("quality").hidden = false;
    $("quality").prepend(el("p", {}, message.detail));
  }
}

/** Send the inputs to /api/analyze and show the first look, then the checked result. */
async function analyze() {
  showError("");
  const text = $("free-text").value.trim();
  if (!state.images.length && !state.audio && !text) {
    showError(t("needInput"));
    return;
  }
  setCaptureBusy(true);
  const stopProgress = startProgress();
  const token = ++analyzeToken;
  try {
    const response = await fetch("/api/analyze?stream=true", { method: "POST", body: buildAnalyzeForm(text) });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(typeof body.detail === "string" ? body.detail : t("analyzeFailed"));
    }
    let gotAny = false;
    await readLines(response, (message) => {
      if (token !== analyzeToken) return; // a newer analysis started
      gotAny = true;
      handleAnalyzeMessage(message, stopProgress);
    });
    if (!gotAny) throw new Error(t("analyzeFailed"));
  } catch (error) {
    if (token === analyzeToken) {
      if (state.screen === "verify" && state.analysis && state.analysis.verifier_pending) showUnverifiedFirstLook();
      else showError(error.message || t("network"));
    }
  } finally {
    stopProgress();
    setCaptureBusy(false);
  }
}

/**
 * Read an NDJSON response line by line as it arrives.
 * @param {Response} response
 * @param {function(Object): void} onLine
 */
async function readLines(response, onLine) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (value) buffer += decoder.decode(value, { stream: true });
    let newline;
    while ((newline = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, newline).trim();
      buffer = buffer.slice(newline + 1);
      if (line) onLine(JSON.parse(line));
    }
    if (done) break;
  }
  if (buffer.trim()) onLine(JSON.parse(buffer));
}

/**
 * Store a new analysis and redraw the Verify screen. Verified items start as "keep".
 * @param {Object} analysis AnalyzeResponse
 * @param {boolean} pending true while the independent check is still running
 */
function showAnalysis(analysis, pending) {
  analysis.verifier_pending = pending;
  state.analysis = analysis;
  state.decisions = {};
  state.choices = {};
  if (!pending) {
    analysis.items.forEach((item) => {
      if (item.status === "verified") state.decisions[item.id] = "keep";
    });
  }
  renderVerify();
}

/* ---------- Verify screen ---------- */

/**
 * "image:2" -> "photo 2", "audio" -> "voice note", "text" -> "message".
 * @param {string} source
 * @returns {string}
 */
function friendlySource(source) {
  if (!source) return "";
  const lowered = String(source).toLowerCase();
  const photo = lowered.match(/image\s*:?\s*(\d+)/);
  if (photo) return t("srcPhoto", { n: photo[1] });
  if (lowered.startsWith("audio")) return t("srcVoice");
  if (lowered.startsWith("text")) return t("srcMessage");
  return source;
}

const STATUS_KEY = { verified: "stVerified", needs_confirmation: "stConfirm", unverified: "stUnverified", conflict: "stConflict" };
const GROUPS = [
  ["patient", "gPatient"], ["allergy", "gAllergy"], ["medication", "gMedication"], ["condition", "gCondition"],
  ["symptom", "gSymptom"], ["vital", "gVital"], ["missed", "gMissed"],
];

/**
 * Fill a triage banner (RED / AMBER / GREEN) with its title and message.
 * @param {HTMLElement} node
 * @param {string} triage
 * @param {string} prefix
 */
function triageBanner(node, triage, prefix) {
  node.className = `triage ${triage}`;
  node.replaceChildren(el("strong", {}, `${prefix}${t(triage)}`), el("span", {}, t(`${triage}msg`)));
}

/**
 * Keep / remove buttons for one item.
 * @param {Object} item ReviewItem
 * @returns {HTMLElement}
 */
function decisionButtons(item) {
  const decision = state.decisions[item.id];
  const isMissed = item.category === "missed";
  const keepKey = isMissed ? "addIt" : (item.status === "verified" ? "keep" : "yesCorrect");
  const removeKey = isMissed ? "dismiss" : "remove";
  const button = (value, key) => el("button", {
    type: "button", class: "btn small secondary choice", "aria-pressed": String(decision === value),
    disabled: state.analysis.verifier_pending,
    "data-focus": `${item.id}:${value}`,
    "aria-label": `${t(key)}: ${item.label}`,
    onclick: () => {
      state.decisions[item.id] = value;
      renderVerify();
    },
  }, t(key));
  return el("div", { class: "decide" }, button("keep", keepKey), button("remove", removeKey));
}

/**
 * The status badge(s) shown next to an item's title.
 * @param {Object} item ReviewItem
 * @returns {HTMLElement}
 */
function itemBadges(item) {
  const alertKey = item.category === "allergy" ? "badgeAllergy" : "badgeHighAlert";
  const status = state.analysis.verifier_pending
    ? el("span", { class: "badge checking" }, t("stChecking"))
    : el("span", { class: `badge ${item.status}` }, t(STATUS_KEY[item.status]));
  return el("span", {}, item.high_alert ? el("span", { class: "badge alert-flag" }, t(alertKey)) : null, " ", status);
}

/**
 * The collapsible "evidence" quote for an item, or null.
 * @param {Object} item ReviewItem
 * @returns {HTMLElement|null}
 */
function itemEvidence(item) {
  if (!item.evidence_quote) return null;
  const summary = [t("evidence")];
  if (item.source) summary.push(`(${t("fromSrc", { n: friendlySource(item.source) })})`);
  if (item.confidence != null) summary.push(`· ${t("confident", { n: Math.round(item.confidence * 100) })}`);
  return el("details", {}, el("summary", {}, summary.join(" ")), el("blockquote", {}, item.evidence_quote));
}

/**
 * One fact card on the Verify screen.
 * @param {Object} item ReviewItem
 * @returns {HTMLElement}
 */
function renderItem(item) {
  const removed = state.decisions[item.id] === "remove";
  return el("div", { class: `item ${item.status}${removed ? " removed" : ""}` },
    el("div", { class: "item-head" }, el("p", { class: "item-title" }, item.label), itemBadges(item)),
    item.detail ? el("p", { class: "item-detail" }, item.detail) : null,
    item.notes.length ? el("ul", { class: "notes" }, item.notes.map((note) => el("li", {}, translateNote(note)))) : null,
    itemEvidence(item),
    decisionButtons(item));
}

/**
 * A conflict card: pick side A, side B or "not sure".
 * @param {Object} conflict Conflict
 * @returns {HTMLElement}
 */
function renderConflict(conflict) {
  const option = (value, text) => el("label", { class: "option" },
    el("input", {
      type: "radio", name: `choice-${conflict.id}`, value, checked: state.choices[conflict.id] === value,
      "data-focus": `${conflict.id}:${value}`, disabled: state.analysis.verifier_pending,
      onchange: () => {
        state.choices[conflict.id] = value;
        renderVerify();
      },
    }),
    el("span", {}, text));
  const side = (text, source) => `${text}  (${t("fromSrc", { n: friendlySource(source) })})`;
  return el("div", { class: "conflict-card" },
    el("fieldset", {},
      el("legend", {}, t("conflictLegend", { n: conflict.field })),
      option("a", side(conflict.side_a, conflict.side_a_source)),
      option("b", side(conflict.side_b, conflict.side_b_source)),
      option("unknown", t("notSure"))));
}

/**
 * Items and conflicts the person has not decided yet.
 * @returns {number}
 */
function pendingCount() {
  const analysis = state.analysis;
  const items = analysis.items.filter((item) => !state.decisions[item.id]).length;
  const conflicts = analysis.conflicts.filter((conflict) => !state.choices[conflict.id]).length;
  return items + conflicts;
}

/** Redraw the Verify screen, keeping keyboard focus on the same control. */
function renderVerify() {
  const active = document.activeElement;
  const focusKey = active && active.dataset ? active.dataset.focus : null;
  drawVerify();
  if (focusKey) {
    const target = document.querySelector(`[data-focus="${CSS.escape(focusKey)}"]`);
    if (target) target.focus({ preventScroll: true });
  }
}

/**
 * One step of the "How Sanket checked this" panel.
 * @param {string} tone "ok" | "warn" | "you"
 * @param {string} title
 * @param {string} checkedBy
 * @param {string} text
 * @returns {HTMLElement}
 */
function howStep(tone, title, checkedBy, text) {
  return el("li", { class: `how-step ${tone}` },
    el("p", { class: "how-head" }, el("strong", {}, title), " ", el("span", { class: "how-by" }, checkedBy)),
    el("p", { class: "how-text" }, text));
}

/**
 * The "How Sanket checked this" panel: one step per verification layer.
 * @param {Object} analysis AnalyzeResponse
 */
function renderHow(analysis) {
  const checks = analysis.checks;
  $("how").hidden = !checks;
  if (!checks) return;
  const verdicts = checks.verdicts;
  const auditWarn = verdicts.unsupported || verdicts.contradicted || checks.conflicts;
  $("how-list").replaceChildren(
    howStep("ok", t("how1"), t("byAI"), t("how1d", { n: checks.facts })),
    howStep(checks.quotes_missing ? "warn" : "ok", t("how2"), t("byCode"),
      t("how2d", { a: checks.quotes_matched, b: checks.quotes_missing, c: checks.quotes_image })),
    checks.auditor_ran
      ? howStep(auditWarn ? "warn" : "ok", t("how3"), t("byAI"), t("how3d", {
        a: verdicts.supported, b: verdicts.partially_supported, c: verdicts.unsupported,
        d: verdicts.contradicted, e: checks.missed, f: checks.conflicts,
      }))
      : howStep("warn", t("how3"), t("byAI"), t("how3off")),
    howStep(checks.meds_known < checks.meds_total ? "warn" : "ok", t("how4"), t("byCode"), t("how4d", {
      a: checks.meds_known, b: checks.meds_total,
      c: analysis.safety.fired_rules.length, d: analysis.safety.interactions.length,
    })),
    howStep("you", t("how5"), t("byYou"), checks.to_confirm ? t("how5d", { n: checks.to_confirm }) : t("how5none")));
}

/**
 * Triage banner, summary, demo-backup note, input-quality warnings and transcript.
 * @param {Object} analysis AnalyzeResponse
 */
function drawVerifyHeader(analysis) {
  const hindi = LANG === "hi";
  triageBanner($("triage-banner"), analysis.safety.triage, t("preliminary"));
  const hindiSummary = DEVANAGARI.test(analysis.situation_summary_hi || "") ? analysis.situation_summary_hi : "";
  $("summary").textContent = (hindi && hindiSummary) || analysis.situation_summary;

  const backupNote = $("backup-note");
  backupNote.hidden = !analysis.demo_backup;
  if (analysis.demo_backup) {
    const when = new Date(analysis.demo_backup.recorded_at).toLocaleString(hindi ? "hi-IN" : "en-IN");
    backupNote.replaceChildren(el("strong", {}, t("backupTitle")), el("span", {}, t("backupText", { n: when })));
  }
  $("checking").hidden = !analysis.verifier_pending;

  const issues = [...analysis.input_quality_issues];
  if (!analysis.verifier_ran && !analysis.verifier_pending) issues.push(t("verifierDown"));
  const qualityBox = $("quality");
  qualityBox.hidden = !issues.length;
  qualityBox.replaceChildren(...issues.map((issue) => el("p", {}, issue)));

  $("transcript-box").hidden = !analysis.transcript;
  $("transcript").textContent = analysis.transcript || "";
  $("transcript-en").textContent = analysis.transcript_en ? t("englishPrefix") + analysis.transcript_en : "";
}

/**
 * Conflict cards and the fact cards, grouped by category.
 * @param {Object} analysis AnalyzeResponse
 */
function drawVerifyItems(analysis) {
  $("conflicts").replaceChildren(...analysis.conflicts.map(renderConflict));
  $("items").replaceChildren(...GROUPS.map(([category, key]) => {
    const list = analysis.items.filter((item) => item.category === category);
    if (!list.length) return null;
    return el("section", { class: "group", "aria-label": t(key) }, el("h2", {}, t(key)), list.map(renderItem));
  }).filter(Boolean));
}

/**
 * The rules engine's red flags and medicine interactions.
 * @param {Object} safety SafetyReport
 */
function drawSafety(safety) {
  const hindi = LANG === "hi";
  const rules = safety.fired_rules.map((rule) => el("div", { class: `rule ${rule.level}` },
    el("p", {}, el("strong", {}, `${t(rule.level)} · ${rule.id}: ${(hindi && rule.name_hi) || rule.name}`)),
    el("p", { class: "hint" }, t("matchedBy", { n: rule.matched_by }))));
  $("rules").replaceChildren(...(rules.length ? rules : [el("p", {}, t("noRules"))]));
  $("interactions").replaceChildren(...safety.interactions.map((hit) => el("div", { class: `inter ${hit.severity}` },
    el("p", {}, el("strong", {}, `${hit.severity.toUpperCase()}: ${hit.drugs.join(" + ")}`)),
    el("p", {}, hit.effect),
    el("p", {}, (hindi && hit.advice_hi) || hit.advice))));
}

/** The "N items still need your decision" line and the Generate button's lock. */
function drawPendingState() {
  if (state.analysis.verifier_pending) {
    $("pending").textContent = t("waitCheck");
    $("handoff-btn").disabled = true;
    return;
  }
  const count = pendingCount();
  $("pending").textContent = count === 0 ? t("allChecked") : (count === 1 ? t("pendingOne") : t("pendingMany", { n: count }));
  $("handoff-btn").disabled = count > 0;
}

/** Draw the whole Verify screen from state.analysis. */
function drawVerify() {
  const analysis = state.analysis;
  drawVerifyHeader(analysis);
  renderHow(analysis);
  drawVerifyItems(analysis);
  drawSafety(analysis.safety);
  drawPendingState();
}

/* ---------- Handoff ---------- */

/**
 * How each conflict was resolved, as notes for the doctor.
 * @param {Object[]} conflicts
 * @returns {string[]}
 */
function conflictNotes(conflicts) {
  return conflicts.map((conflict) => {
    const choice = state.choices[conflict.id];
    const sideA = `"${conflict.side_a}" (${conflict.side_a_source})`;
    const sideB = `"${conflict.side_b}" (${conflict.side_b_source})`;
    if (choice === "a") return `${conflict.field}: confirmed ${sideA}; not "${conflict.side_b}".`;
    if (choice === "b") return `${conflict.field}: confirmed ${sideB}; not "${conflict.side_a}".`;
    return `${conflict.field}: UNRESOLVED. ${sideA} vs ${sideB}.`;
  });
}

/**
 * The /api/handoff request: only items the person kept, plus resolved conflicts.
 * @returns {Object} HandoffRequest
 */
function buildHandoffRequest() {
  const analysis = state.analysis;
  const kept = (category) => analysis.items.filter((item) => item.category === category && state.decisions[item.id] === "keep");
  const patientItem = analysis.items.find((item) => item.category === "patient");
  const patient = patientItem && state.decisions[patientItem.id] === "keep" ? patientItem.data : { sex: "Unknown" };
  const notes = conflictNotes(analysis.conflicts);
  // Items the auditor found missing go into their proper section once the user adds them.
  const missed = (category) => kept("missed").filter((item) => item.data.category === category).map((item) => item.data.description);
  kept("missed").filter((item) => !["symptom", "condition", "allergy", "medication"].includes(item.data.category))
    .forEach((item) => notes.push(`Added after audit: ${item.label}`));
  const symptoms = kept("symptom");
  const withOnset = symptoms.find((item) => item.data.onset_time);
  return {
    patient: {
      name: patient.name ?? null, age_years: patient.age_years ?? null,
      sex: patient.sex || "Unknown", pregnant: patient.pregnant ?? null,
    },
    medications: [...kept("medication").map((item) => item.data), ...missed("medication").map((brand) => ({ brand }))],
    allergies: [...kept("allergy").map((item) => item.data), ...missed("allergy").map((substance) => ({ substance }))],
    conditions: [...kept("condition").map((item) => item.data.name), ...missed("condition")],
    symptoms: [...symptoms.map((item) => item.data.name), ...missed("symptom")],
    vitals: kept("vital").map((item) => item.data),
    resolved_notes: notes,
    situation_summary: analysis.situation_summary,
    onset_time: withOnset ? withOnset.data.onset_time : null,
    raw_text: analysis.raw_text || "",
  };
}

/** Ask the server for the handoff and show it. */
async function generateHandoff() {
  const button = $("handoff-btn");
  button.disabled = true;
  try {
    const response = await fetch("/api/handoff", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildHandoffRequest()),
    });
    const body = await response.json();
    if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : t("handoffFailed"));
    state.handoff = body;
    renderHandoff();
    goTo("handoff");
  } catch (error) {
    $("pending").textContent = error.message;
  } finally {
    button.disabled = pendingCount() > 0;
  }
}

/**
 * Family checklist in Hindi mode (in English the SBAR "R" section covers it).
 * @param {Object} handoff HandoffResponse
 */
function drawFamilyChecklist(handoff) {
  const hindi = LANG === "hi";
  const family = $("family");
  family.hidden = !hindi;
  if (!hindi) return;
  const lines = handoff.safety.checklist_hi.length ? handoff.safety.checklist_hi : handoff.sbar.recommendation;
  family.replaceChildren(el("h2", {}, t("familyTitle")), el("ol", {}, lines.map((line) => el("li", {}, line))));
}

/**
 * The SBAR card for the doctor (always in English).
 * @param {Object} handoff HandoffResponse
 */
function drawSbar(handoff) {
  const hindi = LANG === "hi";
  const banner = el("div", { class: "triage", role: "status" });
  triageBanner(banner, handoff.triage, "");
  const section = (key, title) => [el("h2", {}, title), el("ul", { lang: "en" }, handoff.sbar[key].map((line) => el("li", {}, line)))];
  const generatedAt = new Date(handoff.generated_at).toLocaleString(hindi ? "hi-IN" : "en-IN");
  const isBackup = Boolean(state.analysis && state.analysis.demo_backup);
  $("sbar").replaceChildren(...[
    banner,
    hindi ? el("p", { class: "doctor-label" }, t("doctorTitle")) : null,
    isBackup ? el("p", { class: "meta backup-tag" }, t("backupTitle")) : null,
    el("p", { class: "meta" }, t("generated", { n: generatedAt })),
    ...section("situation", t("sbarS")), ...section("background", t("sbarB")),
    ...section("assessment", t("sbarA")), ...section("recommendation", t("sbarR")),
    el("p", { class: "meta" }, t("disclaimerShort")),
  ].filter(Boolean));
}

/**
 * Insert the server's QR SVG as parsed DOM (never as HTML text).
 * @param {string} svgText
 */
function drawQr(svgText) {
  const svg = new DOMParser().parseFromString(svgText, "image/svg+xml").documentElement;
  const qrCode = document.importNode(svg, true);
  qrCode.setAttribute("aria-hidden", "true"); // #qr already has role="img" and a label
  $("qr").replaceChildren(qrCode);
}

/** Draw the handoff screen from state.handoff. */
function renderHandoff() {
  const handoff = state.handoff;
  drawFamilyChecklist(handoff);
  drawSbar(handoff);
  drawQr(handoff.qr_svg);
}

/**
 * The first installed voice whose language starts with the prefix.
 * @param {string} langPrefix e.g. "hi", "en-in"
 * @returns {SpeechSynthesisVoice|null}
 */
function pickVoice(langPrefix) {
  const voices = speechSynthesis.getVoices();
  return voices.find((voice) => voice.lang.toLowerCase().startsWith(langPrefix)) || null;
}

/** Read the triage and the family's steps aloud in the chosen language. */
function speakHandoff() {
  if (!("speechSynthesis" in window)) return;
  const handoff = state.handoff;
  speechSynthesis.cancel();
  const hindi = LANG === "hi";
  const lines = hindi
    ? [t("speakTriage", { n: t(handoff.triage) }), ...handoff.safety.checklist_hi]
    : [t("speakTriage", { n: handoff.triage }), ...handoff.sbar.situation, ...handoff.sbar.recommendation];
  const utterance = new SpeechSynthesisUtterance(lines.join(". "));
  utterance.lang = hindi ? "hi-IN" : "en-IN";
  const voice = pickVoice(hindi ? "hi" : "en-in") || (hindi ? null : pickVoice("en"));
  if (voice) utterance.voice = voice;
  utterance.rate = SPEECH_RATE;
  speechSynthesis.speak(utterance);
}

/** Download the FHIR bundle as a JSON file. */
function downloadFhir() {
  const blob = new Blob([JSON.stringify(state.handoff.fhir, null, 2)], { type: "application/fhir+json" });
  const link = el("a", { href: URL.createObjectURL(blob), download: "sanket-handoff.fhir.json" });
  document.body.append(link);
  link.click();
  setTimeout(() => {
    URL.revokeObjectURL(link.href);
    link.remove();
  }, DOWNLOAD_URL_LIFETIME_MS);
}

/** Clear everything and return to the capture screen. */
function restart() {
  state.images = [];
  state.analysis = null;
  state.handoff = null;
  setAudio(null);
  $("free-text").value = "";
  $("sample-select").value = "";
  renderThumbs();
  goTo("capture");
}

/* ---------- Language ---------- */

/** Redraw every visible text in the current language. */
function refreshLanguage() {
  applyStaticText();
  setRecLabel(state.recLabel);
  setRecStatus(state.recStatus.key, state.recStatus.n);
  renderThumbs();
  if (state.analysis) renderVerify();
  if (state.handoff) renderHandoff();
}

/** Switch between English and Hindi, keeping focus on the language button. */
function toggleLanguage() {
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  setLang(LANG === "hi" ? "en" : "hi");
  refreshLanguage();
  $("lang-btn").focus();
}

/**
 * Convert an uploaded audio file to WAV and keep it as the voice note.
 * @param {Event} event change event of the audio file input
 */
async function onAudioFileChosen(event) {
  const file = event.target.files[0];
  if (!file) return;
  setRecStatus("audioProcessing");
  try {
    setAudio(await toWav(file), "audioReady", file.name);
  } catch {
    setRecStatus("audioFailed");
  }
}

/* ---------- Wire up ---------- */
document.addEventListener("DOMContentLoaded", () => {
  refreshLanguage();
  $("lang-btn").addEventListener("click", toggleLanguage);
  $("rec-btn").addEventListener("click", toggleRecording);
  $("audio-file").addEventListener("change", onAudioFileChosen);
  $("image-btn").addEventListener("click", () => $("image-file").click());
  $("image-file").addEventListener("change", (event) => {
    addImages([...event.target.files]);
    event.target.value = "";
  });
  $("sample-load").addEventListener("click", loadSample);
  $("analyze-btn").addEventListener("click", analyze);
  $("back-btn").addEventListener("click", () => goTo("capture"));
  $("handoff-btn").addEventListener("click", generateHandoff);
  $("speak-btn").addEventListener("click", speakHandoff);
  $("print-btn").addEventListener("click", () => window.print());
  $("fhir-btn").addEventListener("click", downloadFhir);
  $("restart-btn").addEventListener("click", restart);
  if ("speechSynthesis" in window) speechSynthesis.getVoices(); // warm up the voice list
  loadSampleList();
});
