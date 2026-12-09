"use strict";
/* Sanket front end: capture -> verify (human-in-the-loop) -> handoff. No frameworks.
   All visible text goes through t() from i18n.js (English / Hindi). */

const $ = (id) => document.getElementById(id);
const MAX_IMAGES = 4;
const MAX_RECORD_MS = 120000;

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
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

function showError(msg) {
  const box = $("capture-error");
  box.textContent = msg;
  box.hidden = !msg;
}

function goTo(step) {
  state.screen = step;
  const order = ["capture", "verify", "handoff"];
  const idx = order.indexOf(step);
  order.forEach((id, i) => {
    $(id).hidden = id !== step;
    const li = $(`step-${i + 1}`);
    if (i === idx) li.setAttribute("aria-current", "step");
    else li.removeAttribute("aria-current");
    li.classList.toggle("done", i < idx);
  });
  window.scrollTo({ top: 0 });
  const heading = $(`${step}-title`);
  if (heading) heading.focus();
}

/* ---------- Media: image compression and audio -> 16 kHz mono WAV ---------- */
async function compressImage(file) {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise((r) => canvas.toBlob(r, "image/jpeg", 0.85));
  return new File([blob], (file.name || "photo").replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" });
}

async function toWav(blob) {
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
  ctx.close();
  const rate = 16000;
  const offline = new OfflineAudioContext(1, Math.ceil(decoded.duration * rate), rate);
  const src = offline.createBufferSource();
  src.buffer = decoded;
  src.connect(offline.destination);
  src.start();
  const pcm = (await offline.startRendering()).getChannelData(0);
  const buf = new ArrayBuffer(44 + pcm.length * 2);
  const v = new DataView(buf);
  const w = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  w(0, "RIFF"); v.setUint32(4, 36 + pcm.length * 2, true); w(8, "WAVE"); w(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  w(36, "data"); v.setUint32(40, pcm.length * 2, true);
  for (let i = 0; i < pcm.length; i++) {
    const s = Math.max(-1, Math.min(1, pcm[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buf], { type: "audio/wav" });
}

function setRecStatus(key, n = "") {
  state.recStatus = { key, n };
  $("rec-status").textContent = t(key, { n });
}

function setRecLabel(key) {
  state.recLabel = key;
  $("rec-label").textContent = t(key);
}

function setAudio(blob, statusKey = "recIdle", n = "") {
  state.audio = blob;
  const player = $("rec-player");
  if (player.src) URL.revokeObjectURL(player.src);
  player.src = blob ? URL.createObjectURL(blob) : "";
  player.hidden = !blob;
  setRecStatus(blob ? statusKey : "recIdle", n);
}

/* ---------- Recording ---------- */
let recorder = null, chunks = [], recTimer = null, recStart = 0;

async function toggleRecording() {
  const btn = $("rec-btn");
  if (recorder && recorder.state === "recording") { recorder.stop(); return; }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    chunks = [];
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    recorder.onstop = async () => {
      clearInterval(recTimer);
      stream.getTracks().forEach((tr) => tr.stop());
      btn.setAttribute("aria-pressed", "false");
      setRecLabel("recAgain");
      setRecStatus("recProcessing");
      try {
        const wav = await toWav(new Blob(chunks, { type: recorder.mimeType }));
        setAudio(wav, "recReady", Math.round((Date.now() - recStart) / 1000));
      } catch {
        setRecStatus("recFailed");
      }
    };
    recorder.start();
    recStart = Date.now();
    btn.setAttribute("aria-pressed", "true");
    setRecLabel("recStop");
    recTimer = setInterval(() => {
      const ms = Date.now() - recStart;
      setRecStatus("recRunning", Math.floor(ms / 1000));
      if (ms >= MAX_RECORD_MS) recorder.stop();
    }, 1000);
  } catch {
    setRecStatus("micDenied");
  }
}

/* ---------- Photos ---------- */
function renderThumbs() {
  const list = $("thumbs");
  list.querySelectorAll("img").forEach((img) => URL.revokeObjectURL(img.src));
  list.replaceChildren(...state.images.map((f, i) => {
    const url = URL.createObjectURL(f);
    return el("li", {},
      el("img", { src: url, alt: t("photoAlt", { n: i + 1 }) }),
      el("button", { type: "button", "aria-label": t("photoRemove", { n: i + 1 }),
                     onclick: () => { state.images.splice(i, 1); renderThumbs(); } }, "×"));
  }));
}

async function addImages(files) {
  showError("");
  for (const f of files) {
    if (state.images.length >= MAX_IMAGES) { showError(t("photoMax", { n: MAX_IMAGES })); break; }
    if (!f.type.startsWith("image/")) continue;
    try { state.images.push(await compressImage(f)); }
    catch { showError(t("photoBad", { n: f.name })); }
  }
  renderThumbs();
}

/* ---------- Demo cases ---------- */
let samples = [];
async function loadSampleList() {
  try {
    const res = await fetch("/samples/index.json");
    samples = (await res.json()).cases || [];
    const sel = $("sample-select");
    samples.forEach((c) => sel.append(el("option", { value: c.id }, c.title)));
  } catch { /* demo list is optional */ }
}

async function loadSample() {
  const c = samples.find((s) => s.id === $("sample-select").value);
  if (!c) return;
  showError("");
  const get = async (name) => {
    const res = await fetch(`/samples/${c.id}/${name}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res;
  };
  try {
    const images = [];
    for (const name of c.images || []) {
      const blob = await (await get(name)).blob();
      images.push(new File([blob], name, { type: blob.type || "image/jpeg" }));
    }
    let text = c.text || "";
    if (c.text_file) text = await (await get(c.text_file)).text();
    const audio = c.audio ? await toWav(await (await get(c.audio)).blob()) : null;
    state.images = images;
    renderThumbs();
    $("free-text").value = text;
    setAudio(audio, audio ? "sampleVoice" : undefined);
  } catch {
    showError(t("sampleError"));
  }
}

/* ---------- Analyze ---------- */
async function analyze() {
  showError("");
  const text = $("free-text").value.trim();
  if (!state.images.length && !state.audio && !text) {
    showError(t("needInput"));
    return;
  }
  const fd = new FormData();
  state.images.forEach((f) => fd.append("images", f, f.name));
  if (state.audio) fd.append("audio", state.audio, "voice.wav");
  fd.append("text", text);

  const btn = $("analyze-btn");
  btn.disabled = true;
  $("progress").hidden = false;
  const steps = ["prog1", "prog2"]; // the independent check runs after the first look is shown
  let s = 0;
  $("progress-text").textContent = t(steps[0]);
  const ticker = setInterval(() => { s = Math.min(s + 1, steps.length - 1); $("progress-text").textContent = t(steps[s]); }, 6000);
  const token = ++analyzeToken;
  const stopProgress = () => { clearInterval(ticker); $("progress").hidden = true; };
  try {
    const res = await fetch("/api/analyze?stream=true", { method: "POST", body: fd });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(typeof data.detail === "string" ? data.detail : t("analyzeFailed"));
    }
    let gotAny = false;
    await readLines(res, (msg) => {
      if (token !== analyzeToken) return; // a newer analysis started
      gotAny = true;
      if (msg.phase === "extracted") {
        stopProgress();
        showAnalysis(msg.data, true);
        goTo("verify");
      } else if (msg.phase === "verified") {
        stopProgress();
        const first = state.screen !== "verify";
        const hadFirstLook = !!(state.analysis && state.analysis.verifier_pending);
        showAnalysis(msg.data, false);
        if (hadFirstLook && !msg.data.demo_backup) $("pending").textContent = t("checkDone") + " " + $("pending").textContent;
        if (first) goTo("verify");
      } else if (msg.phase === "error" && state.analysis) {
        // Fail safe: keep the first-pass facts, but nothing counts as verified.
        showAnalysis({ ...state.analysis, verifier_pending: false, verifier_ran: false }, false);
        $("quality").hidden = false;
        $("quality").prepend(el("p", {}, msg.detail));
      }
    });
    if (!gotAny) throw new Error(t("analyzeFailed"));
  } catch (e) {
    if (token === analyzeToken) {
      if (state.screen === "verify" && state.analysis && state.analysis.verifier_pending) {
        showAnalysis({ ...state.analysis, verifier_pending: false, verifier_ran: false }, false);
      } else showError(e.message || t("network"));
    }
  } finally {
    stopProgress();
    btn.disabled = false;
  }
}

let analyzeToken = 0;

/* Read an NDJSON response line by line as it arrives. */
async function readLines(res, onLine) {
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (value) buf += decoder.decode(value, { stream: true });
    let nl;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (line) onLine(JSON.parse(line));
    }
    if (done) break;
  }
  if (buf.trim()) onLine(JSON.parse(buf));
}

function showAnalysis(data, pending) {
  data.verifier_pending = pending;
  state.analysis = data;
  state.decisions = {};
  state.choices = {};
  if (!pending) data.items.forEach((it) => { if (it.status === "verified") state.decisions[it.id] = "keep"; });
  renderVerify();
}

/* ---------- Verify screen ---------- */
function friendlySource(src) {
  if (!src) return "";
  const s = String(src).toLowerCase();
  const m = s.match(/image\s*:?\s*(\d+)/);
  if (m) return t("srcPhoto", { n: m[1] });
  if (s.startsWith("audio")) return t("srcVoice");
  if (s.startsWith("text")) return t("srcMessage");
  return src;
}

const STATUS_KEY = { verified: "stVerified", needs_confirmation: "stConfirm", unverified: "stUnverified", conflict: "stConflict" };
const GROUPS = [
  ["patient", "gPatient"], ["allergy", "gAllergy"], ["medication", "gMedication"], ["condition", "gCondition"],
  ["symptom", "gSymptom"], ["vital", "gVital"], ["missed", "gMissed"],
];

function triageBanner(node, triage, prefix) {
  node.className = `triage ${triage}`;
  node.replaceChildren(el("strong", {}, `${prefix}${t(triage)}`), el("span", {}, t(`${triage}msg`)));
}

function decisionButtons(item) {
  const d = state.decisions[item.id];
  const keepKey = item.category === "missed" ? "addIt" : (item.status === "verified" ? "keep" : "yesCorrect");
  const removeKey = item.category === "missed" ? "dismiss" : "remove";
  const mk = (val, key) => el("button", {
    type: "button", class: "btn small secondary choice", "aria-pressed": String(d === val),
    disabled: state.analysis.verifier_pending,
    "data-focus": `${item.id}:${val}`,
    "aria-label": `${t(key)}: ${item.label}`,
    onclick: () => { state.decisions[item.id] = val; renderVerify(); },
  }, t(key));
  return el("div", { class: "decide" }, mk("keep", keepKey), mk("remove", removeKey));
}

function renderItem(item) {
  const removed = state.decisions[item.id] === "remove";
  const evidenceBits = [t("evidence")];
  if (item.source) evidenceBits.push(`(${t("fromSrc", { n: friendlySource(item.source) })})`);
  if (item.confidence != null) evidenceBits.push(`· ${t("confident", { n: Math.round(item.confidence * 100) })}`);
  return el("div", { class: `item ${item.status}${removed ? " removed" : ""}` },
    el("div", { class: "item-head" },
      el("p", { class: "item-title" }, item.label),
      el("span", {},
        item.high_alert ? el("span", { class: "badge alert-flag" }, t(item.category === "allergy" ? "badgeAllergy" : "badgeHighAlert")) : null,
        " ",
        state.analysis.verifier_pending
          ? el("span", { class: "badge checking" }, t("stChecking"))
          : el("span", { class: `badge ${item.status}` }, t(STATUS_KEY[item.status])))),
    item.detail ? el("p", { class: "item-detail" }, item.detail) : null,
    item.notes.length ? el("ul", { class: "notes" }, item.notes.map((n) => el("li", {}, translateNote(n)))) : null,
    item.evidence_quote ? el("details", {}, el("summary", {}, evidenceBits.join(" ")),
                                         el("blockquote", {}, item.evidence_quote)) : null,
    decisionButtons(item));
}

function renderConflict(c) {
  const name = `choice-${c.id}`;
  const opt = (val, text) => el("label", { class: "option" },
    el("input", { type: "radio", name, value: val, checked: state.choices[c.id] === val, "data-focus": `${c.id}:${val}`,
                  disabled: state.analysis.verifier_pending,
                  onchange: () => { state.choices[c.id] = val; renderVerify(); } }),
    el("span", {}, text));
  return el("div", { class: "conflict-card" },
    el("fieldset", {},
      el("legend", {}, t("conflictLegend", { n: c.field })),
      opt("a", `${c.side_a}  (${t("fromSrc", { n: friendlySource(c.side_a_source) })})`),
      opt("b", `${c.side_b}  (${t("fromSrc", { n: friendlySource(c.side_b_source) })})`),
      opt("unknown", t("notSure"))));
}

function pendingCount() {
  const a = state.analysis;
  const items = a.items.filter((it) => !state.decisions[it.id]).length;
  const conflicts = a.conflicts.filter((c) => !state.choices[c.id]).length;
  return items + conflicts;
}

function renderVerify() {
  const focusKey = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.focus : null;
  drawVerify();
  if (focusKey) {
    const target = document.querySelector(`[data-focus="${CSS.escape(focusKey)}"]`);
    if (target) target.focus({ preventScroll: true });
  }
}

function renderHow(a) {
  const c = a.checks;
  $("how").hidden = !c;
  if (!c) return;
  const v = c.verdicts;
  const step = (cls, title, by, text) => el("li", { class: `how-step ${cls}` },
    el("p", { class: "how-head" }, el("strong", {}, title), " ", el("span", { class: "how-by" }, by)),
    el("p", { class: "how-text" }, text));
  $("how-list").replaceChildren(
    step("ok", t("how1"), t("byAI"), t("how1d", { n: c.facts })),
    step(c.quotes_missing ? "warn" : "ok", t("how2"), t("byCode"),
         t("how2d", { a: c.quotes_matched, b: c.quotes_missing, c: c.quotes_image })),
    c.auditor_ran
      ? step(v.unsupported || v.contradicted || c.conflicts ? "warn" : "ok", t("how3"), t("byAI"),
             t("how3d", { a: v.supported, b: v.partially_supported, c: v.unsupported, d: v.contradicted, e: c.missed, f: c.conflicts }))
      : step("warn", t("how3"), t("byAI"), t("how3off")),
    step(c.meds_known < c.meds_total ? "warn" : "ok", t("how4"), t("byCode"),
         t("how4d", { a: c.meds_known, b: c.meds_total, c: a.safety.fired_rules.length, d: a.safety.interactions.length })),
    step("you", t("how5"), t("byYou"), c.to_confirm ? t("how5d", { n: c.to_confirm }) : t("how5none")));
}

function drawVerify() {
  const a = state.analysis;
  const hi = LANG === "hi";
  triageBanner($("triage-banner"), a.safety.triage, t("preliminary"));
  const hiSummary = /[ऀ-ॿ]/.test(a.situation_summary_hi || "") ? a.situation_summary_hi : "";
  $("summary").textContent = (hi && hiSummary) || a.situation_summary;

  const q = $("quality");
  const issues = [...a.input_quality_issues];
  if (!a.verifier_ran && !a.verifier_pending) issues.push(t("verifierDown"));
  const bk = $("backup-note");
  bk.hidden = !a.demo_backup;
  if (a.demo_backup) {
    const when = new Date(a.demo_backup.recorded_at).toLocaleString(LANG === "hi" ? "hi-IN" : "en-IN");
    bk.replaceChildren(el("strong", {}, t("backupTitle")), el("span", {}, t("backupText", { n: when })));
  }
  $("checking").hidden = !a.verifier_pending;
  q.hidden = !issues.length;
  q.replaceChildren(...issues.map((i) => el("p", {}, i)));

  $("transcript-box").hidden = !a.transcript;
  $("transcript").textContent = a.transcript || "";
  $("transcript-en").textContent = a.transcript_en ? t("englishPrefix") + a.transcript_en : "";

  renderHow(a);
  $("conflicts").replaceChildren(...a.conflicts.map(renderConflict));
  $("items").replaceChildren(...GROUPS.map(([cat, key]) => {
    const list = a.items.filter((it) => it.category === cat);
    if (!list.length) return null;
    return el("section", { class: "group", "aria-label": t(key) }, el("h2", {}, t(key)), list.map(renderItem));
  }).filter(Boolean));

  const s = a.safety;
  $("rules").replaceChildren(
    ...(s.fired_rules.length ? s.fired_rules.map((r) => el("div", { class: `rule ${r.level}` },
      el("p", {}, el("strong", {}, `${t(r.level)} · ${r.id}: ${(hi && r.name_hi) || r.name}`)),
      el("p", { class: "hint" }, t("matchedBy", { n: r.matched_by })))) : [el("p", {}, t("noRules"))]));
  $("interactions").replaceChildren(...s.interactions.map((h) => el("div", { class: `inter ${h.severity}` },
    el("p", {}, el("strong", {}, `${h.severity.toUpperCase()}: ${h.drugs.join(" + ")}`)),
    el("p", {}, h.effect), el("p", {}, (hi && h.advice_hi) || h.advice))));

  if (a.verifier_pending) {
    $("pending").textContent = t("waitCheck");
    $("handoff-btn").disabled = true;
    return;
  }
  const n = pendingCount();
  $("pending").textContent = n === 0 ? t("allChecked") : (n === 1 ? t("pendingOne") : t("pendingMany", { n }));
  $("handoff-btn").disabled = n > 0;
}

/* ---------- Handoff ---------- */
function buildHandoffRequest() {
  const a = state.analysis;
  const kept = (cat) => a.items.filter((it) => it.category === cat && state.decisions[it.id] === "keep");
  const patientItem = a.items.find((it) => it.category === "patient");
  const patient = patientItem && state.decisions[patientItem.id] === "keep" ? patientItem.data : { sex: "Unknown" };
  const notes = a.conflicts.map((c) => {
    const ch = state.choices[c.id];
    if (ch === "a") return `${c.field}: confirmed "${c.side_a}" (${c.side_a_source}); not "${c.side_b}".`;
    if (ch === "b") return `${c.field}: confirmed "${c.side_b}" (${c.side_b_source}); not "${c.side_a}".`;
    return `${c.field}: UNRESOLVED. "${c.side_a}" (${c.side_a_source}) vs "${c.side_b}" (${c.side_b_source}).`;
  });
  // Items the auditor found missing go into their proper section once the user adds them.
  const missed = (cat) => kept("missed").filter((m) => m.data.category === cat).map((m) => m.data.description);
  kept("missed").filter((m) => !["symptom", "condition", "allergy", "medication"].includes(m.data.category))
    .forEach((m) => notes.push(`Added after audit: ${m.label}`));
  const symptoms = kept("symptom");
  return {
    patient: { name: patient.name ?? null, age_years: patient.age_years ?? null, sex: patient.sex || "Unknown", pregnant: patient.pregnant ?? null },
    medications: [...kept("medication").map((m) => m.data), ...missed("medication").map((d) => ({ brand: d }))],
    allergies: [...kept("allergy").map((x) => x.data), ...missed("allergy").map((d) => ({ substance: d }))],
    conditions: [...kept("condition").map((x) => x.data.name), ...missed("condition")],
    symptoms: [...symptoms.map((x) => x.data.name), ...missed("symptom")],
    vitals: kept("vital").map((x) => x.data),
    resolved_notes: notes,
    situation_summary: a.situation_summary,
    onset_time: (symptoms.find((x) => x.data.onset_time) || { data: {} }).data.onset_time || null,
    raw_text: a.raw_text || "",
  };
}

async function generateHandoff() {
  const btn = $("handoff-btn");
  btn.disabled = true;
  try {
    const res = await fetch("/api/handoff", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildHandoffRequest()),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : t("handoffFailed"));
    state.handoff = data;
    renderHandoff();
    goTo("handoff");
  } catch (e) {
    $("pending").textContent = e.message;
  } finally {
    btn.disabled = pendingCount() > 0;
  }
}

function renderHandoff() {
  const h = state.handoff;
  const hi = LANG === "hi";

  // Family checklist in the chosen language (Hindi mode only; in English the SBAR "R" section covers it).
  const family = $("family");
  family.hidden = !hi;
  if (hi) {
    family.replaceChildren(el("h2", {}, t("familyTitle")),
      el("ol", {}, (h.safety.checklist_hi.length ? h.safety.checklist_hi : h.sbar.recommendation).map((l) => el("li", {}, l))));
  }

  const banner = el("div", { class: "triage", role: "status" });
  triageBanner(banner, h.triage, "");
  const section = (key, title) => [el("h2", {}, title), el("ul", { lang: "en" }, h.sbar[key].map((l) => el("li", {}, l)))];
  $("sbar").replaceChildren(...[
    banner,
    hi ? el("p", { class: "doctor-label" }, t("doctorTitle")) : null,
    state.analysis && state.analysis.demo_backup ? el("p", { class: "meta backup-tag" }, t("backupTitle")) : null,
    el("p", { class: "meta" }, t("generated", { n: new Date(h.generated_at).toLocaleString(hi ? "hi-IN" : "en-IN") })),
    ...section("situation", t("sbarS")), ...section("background", t("sbarB")),
    ...section("assessment", t("sbarA")), ...section("recommendation", t("sbarR")),
    el("p", { class: "meta" }, t("disclaimerShort")),
  ].filter(Boolean));
  const svg = new DOMParser().parseFromString(h.qr_svg, "image/svg+xml").documentElement;
  const qr = document.importNode(svg, true);
  qr.setAttribute("aria-hidden", "true"); // #qr already has role="img" and a label
  $("qr").replaceChildren(qr);
}

function pickVoice(langPrefix) {
  const voices = speechSynthesis.getVoices();
  return voices.find((v) => v.lang.toLowerCase().startsWith(langPrefix)) || null;
}

function speakHandoff() {
  if (!("speechSynthesis" in window)) return;
  const h = state.handoff;
  speechSynthesis.cancel();
  const hi = LANG === "hi";
  const lines = hi
    ? [t("speakTriage", { n: t(h.triage) }), ...h.safety.checklist_hi]
    : [t("speakTriage", { n: h.triage }), ...h.sbar.situation, ...h.sbar.recommendation];
  const u = new SpeechSynthesisUtterance(lines.join(". "));
  u.lang = hi ? "hi-IN" : "en-IN";
  const voice = pickVoice(hi ? "hi" : "en-in") || (hi ? null : pickVoice("en"));
  if (voice) u.voice = voice;
  u.rate = 0.95;
  speechSynthesis.speak(u);
}

function downloadFhir() {
  const blob = new Blob([JSON.stringify(state.handoff.fhir, null, 2)], { type: "application/fhir+json" });
  const a = el("a", { href: URL.createObjectURL(blob), download: "sanket-handoff.fhir.json" });
  document.body.append(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}

function restart() {
  state.images = []; state.analysis = null; state.handoff = null;
  setAudio(null);
  $("free-text").value = "";
  $("sample-select").value = "";
  renderThumbs();
  goTo("capture");
}

/* ---------- Language ---------- */
function refreshLanguage() {
  applyStaticText();
  setRecLabel(state.recLabel);
  setRecStatus(state.recStatus.key, state.recStatus.n);
  renderThumbs();
  if (state.analysis) renderVerify();
  if (state.handoff) renderHandoff();
}

function toggleLanguage() {
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  setLang(LANG === "hi" ? "en" : "hi");
  refreshLanguage();
  $("lang-btn").focus();
}

/* ---------- Wire up ---------- */
document.addEventListener("DOMContentLoaded", () => {
  refreshLanguage();
  $("lang-btn").addEventListener("click", toggleLanguage);
  $("rec-btn").addEventListener("click", toggleRecording);
  $("audio-file").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    setRecStatus("audioProcessing");
    try { setAudio(await toWav(f), "audioReady", f.name); }
    catch { setRecStatus("audioFailed"); }
  });
  $("image-btn").addEventListener("click", () => $("image-file").click());
  $("image-file").addEventListener("change", (e) => { addImages([...e.target.files]); e.target.value = ""; });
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
