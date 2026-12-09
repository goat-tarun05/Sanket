"use strict";
/* Sanket front end: capture -> verify (human-in-the-loop) -> handoff. No frameworks. */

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
  ["capture", "verify", "handoff"].forEach((id, i) => {
    $(id).hidden = id !== step;
    const li = $(`step-${i + 1}`);
    const idx = ["capture", "verify", "handoff"].indexOf(step);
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

function setAudio(blob, label) {
  state.audio = blob;
  const player = $("rec-player");
  if (player.src) URL.revokeObjectURL(player.src);
  player.src = blob ? URL.createObjectURL(blob) : "";
  player.hidden = !blob;
  $("rec-status").textContent = blob ? label : "Up to 2 minutes.";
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
      stream.getTracks().forEach((t) => t.stop());
      btn.setAttribute("aria-pressed", "false");
      $("rec-label").textContent = "Record again";
      $("rec-status").textContent = "Processing recording…";
      try {
        const wav = await toWav(new Blob(chunks, { type: recorder.mimeType }));
        setAudio(wav, `Voice note ready (${Math.round((Date.now() - recStart) / 1000)} s).`);
      } catch {
        $("rec-status").textContent = "Could not process the recording. Please try again or upload a file.";
      }
    };
    recorder.start();
    recStart = Date.now();
    btn.setAttribute("aria-pressed", "true");
    $("rec-label").textContent = "Stop recording";
    recTimer = setInterval(() => {
      const ms = Date.now() - recStart;
      $("rec-status").textContent = `Recording… ${Math.floor(ms / 1000)} s`;
      if (ms >= MAX_RECORD_MS) recorder.stop();
    }, 1000);
  } catch {
    $("rec-status").textContent = "Microphone not available. Allow microphone access, or upload an audio file.";
  }
}

/* ---------- Photos ---------- */
function renderThumbs() {
  const list = $("thumbs");
  list.replaceChildren(...state.images.map((f, i) => {
    const url = URL.createObjectURL(f);
    return el("li", {},
      el("img", { src: url, alt: `Photo ${i + 1}` }),
      el("button", { type: "button", "aria-label": `Remove photo ${i + 1}`, onclick: () => { state.images.splice(i, 1); renderThumbs(); } }, "×"));
  }));
}

async function addImages(files) {
  showError("");
  for (const f of files) {
    if (state.images.length >= MAX_IMAGES) { showError(`You can add up to ${MAX_IMAGES} photos.`); break; }
    if (!f.type.startsWith("image/")) continue;
    try { state.images.push(await compressImage(f)); }
    catch { showError(`Could not read ${f.name}. Try a JPEG or PNG photo.`); }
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
  state.images = [];
  for (const name of c.images || []) {
    const blob = await (await fetch(`/samples/${c.id}/${name}`)).blob();
    state.images.push(new File([blob], name, { type: blob.type || "image/jpeg" }));
  }
  renderThumbs();
  let text = c.text || "";
  if (c.text_file) text = await (await fetch(`/samples/${c.id}/${c.text_file}`)).text();
  $("free-text").value = text;
  if (c.audio) {
    const blob = await (await fetch(`/samples/${c.id}/${c.audio}`)).blob();
    setAudio(await toWav(blob), "Sample voice note loaded.");
  } else setAudio(null);
  $("rec-status").textContent = c.audio ? "Sample voice note loaded." : "Up to 2 minutes.";
}

/* ---------- Analyze ---------- */
async function analyze() {
  showError("");
  const text = $("free-text").value.trim();
  if (!state.images.length && !state.audio && !text) {
    showError("Add a voice note, a photo or a message first.");
    return;
  }
  const fd = new FormData();
  state.images.forEach((f) => fd.append("images", f, f.name));
  if (state.audio) fd.append("audio", state.audio, "voice.wav");
  fd.append("text", text);

  const btn = $("analyze-btn");
  btn.disabled = true;
  $("progress").hidden = false;
  const steps = ["Reading photos and listening to the voice note…", "Extracting medicines, allergies and symptoms…",
                 "Independent check: comparing every fact with your inputs…", "Running safety rules…"];
  let s = 0;
  $("progress-text").textContent = steps[0];
  const ticker = setInterval(() => { s = Math.min(s + 1, steps.length - 1); $("progress-text").textContent = steps[s]; }, 6000);
  try {
    const res = await fetch("/api/analyze", { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Analysis failed. Please try again.");
    state.analysis = data;
    state.decisions = {};
    state.choices = {};
    data.items.forEach((it) => { if (it.status === "verified") state.decisions[it.id] = "keep"; });
    renderVerify();
    goTo("verify");
  } catch (e) {
    showError(e.message || "Network problem. Please try again.");
  } finally {
    clearInterval(ticker);
    btn.disabled = false;
    $("progress").hidden = true;
  }
}

/* ---------- Verify screen ---------- */
function friendlySource(src) {
  if (!src) return "";
  const s = String(src).toLowerCase();
  const m = s.match(/image\s*:?\s*(\d+)/);
  if (m) return `photo ${m[1]}`;
  if (s.startsWith("audio")) return "voice note";
  if (s.startsWith("text")) return "message";
  return src;
}

const STATUS_TEXT = {
  verified: "✓ Verified", needs_confirmation: "! Please confirm",
  unverified: "? Not found in inputs", conflict: "✕ Conflict",
};
const GROUPS = [
  ["patient", "Patient"], ["allergy", "Allergies"], ["medication", "Medicines"], ["condition", "Conditions"],
  ["symptom", "Symptoms"], ["vital", "Vital signs"], ["missed", "Possibly missed"],
];
const TRIAGE_TEXT = {
  RED: ["EMERGENCY", "Call 112 / 108 now. Review the checklist below."],
  AMBER: ["URGENT", "See a doctor within hours. Do not ignore the warnings below."],
  GREEN: ["NON-URGENT", "No emergency warning signs matched. If worried, call 112."],
};

function triageBanner(node, triage, prefix) {
  node.className = `triage ${triage}`;
  const [title, msg] = TRIAGE_TEXT[triage];
  node.replaceChildren(el("strong", {}, `${prefix}${title}`), el("span", {}, msg));
}

function decisionButtons(item) {
  const d = state.decisions[item.id];
  const keepText = item.category === "missed" ? "Add it" : (item.status === "verified" ? "Keep" : "Yes, correct");
  const removeText = item.category === "missed" ? "Dismiss" : "Remove";
  const mk = (val, text) => el("button", {
    type: "button", class: "btn small secondary choice", "aria-pressed": String(d === val),
    "data-focus": `${item.id}:${val}`,
    "aria-label": `${text}: ${item.label}`,
    onclick: () => { state.decisions[item.id] = val; renderVerify(); },
  }, text);
  return el("div", { class: "decide" }, mk("keep", keepText), mk("remove", removeText));
}

function renderItem(item) {
  const removed = state.decisions[item.id] === "remove";
  return el("div", { class: `item ${item.status}${removed ? " removed" : ""}` },
    el("div", { class: "item-head" },
      el("p", { class: "item-title" }, item.label),
      el("span", {},
        item.high_alert ? el("span", { class: "badge alert-flag" }, item.category === "allergy" ? "ALLERGY" : "HIGH-ALERT") : null,
        " ",
        el("span", { class: `badge ${item.status}` }, STATUS_TEXT[item.status]))),
    item.detail ? el("p", { class: "item-detail" }, item.detail) : null,
    item.notes.length ? el("ul", { class: "notes" }, item.notes.map((n) => el("li", {}, n))) : null,
    item.evidence_quote ? el("details", {},
      el("summary", {}, `Evidence${item.source ? ` (from ${friendlySource(item.source)})` : ""}${item.confidence != null ? ` · ${Math.round(item.confidence * 100)}% confident` : ""}`),
      el("blockquote", {}, item.evidence_quote)) : null,
    decisionButtons(item));
}

function renderConflict(c) {
  const name = `choice-${c.id}`;
  const opt = (val, text) => el("label", { class: "option" },
    el("input", { type: "radio", name, value: val, checked: state.choices[c.id] === val, "data-focus": `${c.id}:${val}`,
                  onchange: () => { state.choices[c.id] = val; renderVerify(); } }),
    el("span", {}, text));
  return el("div", { class: "conflict-card" },
    el("fieldset", {},
      el("legend", {}, `Conflict: ${c.field}. Which is correct?`),
      opt("a", `${c.side_a}  (from ${friendlySource(c.side_a_source)})`),
      opt("b", `${c.side_b}  (from ${friendlySource(c.side_b_source)})`),
      opt("unknown", "Not sure: tell the doctor both")));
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

function drawVerify() {
  const a = state.analysis;
  triageBanner($("triage-banner"), a.safety.triage, "Preliminary: ");
  $("summary").textContent = a.situation_summary;

  const q = $("quality");
  const issues = [...a.input_quality_issues];
  if (!a.verifier_ran) issues.push("The independent check could not run, so every item needs your confirmation.");
  q.hidden = !issues.length;
  q.replaceChildren(...issues.map((i) => el("p", {}, i)));

  $("transcript-box").hidden = !a.transcript;
  $("transcript").textContent = a.transcript || "";
  $("transcript-en").textContent = a.transcript_en ? `English: ${a.transcript_en}` : "";

  $("conflicts").replaceChildren(...a.conflicts.map(renderConflict));
  $("items").replaceChildren(...GROUPS.map(([cat, title]) => {
    const list = a.items.filter((it) => it.category === cat);
    if (!list.length) return null;
    return el("section", { class: "group", "aria-label": title }, el("h2", {}, title), list.map(renderItem));
  }).filter(Boolean));

  const s = a.safety;
  $("rules").replaceChildren(
    ...(s.fired_rules.length ? s.fired_rules.map((r) => el("div", { class: `rule ${r.level}` },
      el("p", {}, el("strong", {}, `${r.level} · ${r.id}: ${r.name}`)),
      el("p", { class: "hint" }, `Matched by ${r.matched_by}`))) : [el("p", {}, "No red-flag rules matched.")]));
  $("interactions").replaceChildren(...s.interactions.map((h) => el("div", { class: `inter ${h.severity}` },
    el("p", {}, el("strong", {}, `${h.severity.toUpperCase()}: ${h.drugs.join(" + ")}`)),
    el("p", {}, h.effect), el("p", {}, h.advice))));

  const n = pendingCount();
  $("pending").textContent = n ? `${n} item${n > 1 ? "s" : ""} still need${n > 1 ? "" : "s"} your decision.`
                               : "All items checked. You can generate the handoff.";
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
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not build the handoff.");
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
  const banner = el("div", { class: "triage", role: "status" });
  triageBanner(banner, h.triage, "");
  const section = (key, title) => [el("h2", {}, title), el("ul", {}, h.sbar[key].map((l) => el("li", {}, l)))];
  $("sbar").replaceChildren(
    banner,
    el("p", { class: "meta" }, `Generated ${new Date(h.generated_at).toLocaleString()} · only items confirmed by you`),
    ...section("situation", "S · Situation"), ...section("background", "B · Background"),
    ...section("assessment", "A · Assessment"), ...section("recommendation", "R · Recommendation"),
    el("p", { class: "meta" }, "Decision support only. Not a medical diagnosis."));
  const svg = new DOMParser().parseFromString(h.qr_svg, "image/svg+xml").documentElement;
  $("qr").replaceChildren(document.importNode(svg, true));
}

function speakHandoff() {
  if (!("speechSynthesis" in window)) return;
  const h = state.handoff;
  speechSynthesis.cancel();
  const text = [`Triage ${h.triage}.`, ...h.sbar.situation, ...h.sbar.recommendation].join(". ");
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-IN";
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

/* ---------- Wire up ---------- */
document.addEventListener("DOMContentLoaded", () => {
  $("rec-btn").addEventListener("click", toggleRecording);
  $("audio-file").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    $("rec-status").textContent = "Processing audio…";
    try { setAudio(await toWav(f), `Audio file ready: ${f.name}`); }
    catch { $("rec-status").textContent = "Could not read that audio file."; }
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
  loadSampleList();
});
