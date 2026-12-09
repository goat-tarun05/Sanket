"use strict";
/* UI text in English and Hindi. t("key", {n: 3}) fills {n}. Medical handoff for the doctor stays in English. */

const I18N = {
  en: {
    skip: "Skip to main content",
    tagline: "Chaos in. Clarity out.",
    call112: "Call 112",
    call112Aria: "Call 112, India emergency number",
    langBtn: "हिंदी",
    langAria: "हिंदी में बदलें (switch to Hindi)",
    stepCapture: "Capture", stepVerify: "Verify", stepHandoff: "Handoff",
    captureTitle: "What's happening?",
    captureLead: "Add anything you have: a voice note, photos of prescriptions or reports, or a message, in English, Hindi or Hinglish. Sanket organises it, checks it, and prepares a handoff for the doctor.",
    demoLabel: "Try a demo case", demoPlaceholder: "Choose a sample…", demoLoad: "Load",
    demoHint: "Demo cases use fictional patients and watermarked documents.",
    voiceTitle: "Voice note", recStart: "Start recording", recStop: "Stop recording", recAgain: "Record again",
    recIdle: "Up to 2 minutes.", recProcessing: "Processing recording…", recReady: "Voice note ready ({n} s).",
    recFailed: "Could not process the recording. Please try again or upload a file.",
    recRunning: "Recording… {n} s", micDenied: "Microphone not available. Allow microphone access, or upload an audio file.",
    audioUpload: "…or upload an audio file", audioProcessing: "Processing audio…", audioReady: "Audio file ready: {n}",
    audioFailed: "Could not read that audio file.", sampleVoice: "Sample voice note loaded.",
    photosTitle: "Photos", photosAdd: "Add photos (max 4)", photosChoose: "Choose photos", photosSelected: "Selected photos",
    photoAlt: "Photo {n}", photoRemove: "Remove photo {n}", photoMax: "You can add up to {n} photos.",
    photoBad: "Could not read {n}. Try a JPEG or PNG photo.",
    messageTitle: "Message or notes",
    messagePlaceholder: "e.g. Papa fell in the bathroom, hit his head, takes a blood thinner…",
    analyze: "Analyze and verify", needInput: "Add a voice note, a photo or a message first.",
    sampleError: "Could not load the demo case. Check your connection and press Load again.",
    prog1: "Reading photos and listening to the voice note…", prog2: "Extracting medicines, allergies and symptoms…",
    analyzeFailed: "Analysis failed. Please try again.", network: "Network problem. Please try again.",
    verifyTitle: "Check before acting", heard: "What Sanket heard", englishPrefix: "English: ",
    legendAria: "Status legend",
    legendNote: "\"Matches source\" means your photos, voice note or message say this and an independent AI check agreed. It does not mean a doctor has confirmed it is medically correct.",
    stVerified: "✓ Matches source", stConfirm: "! Please confirm", stUnverified: "? Not found in inputs", stConflict: "✕ Conflict",
    safetyTitle: "Safety checks", safetyHint: "(rules engine, not AI)",
    back: "Back", generate: "Generate handoff",
    preliminary: "Preliminary: ",
    RED: "EMERGENCY", AMBER: "URGENT", GREEN: "NON-URGENT",
    REDmsg: "Call 112 / 108 now. Review the checklist below.",
    AMBERmsg: "See a doctor within hours. Do not ignore the warnings below.",
    GREENmsg: "No emergency warning signs matched. If worried, call 112.",
    gPatient: "Patient", gAllergy: "Allergies", gMedication: "Medicines", gCondition: "Conditions",
    gSymptom: "Symptoms", gVital: "Vital signs", gMissed: "Possibly missed",
    keep: "Keep", yesCorrect: "Yes, correct", remove: "Remove", addIt: "Add it", dismiss: "Dismiss",
    badgeAllergy: "ALLERGY", badgeHighAlert: "HIGH-ALERT",
    evidence: "Evidence", fromSrc: "from {n}", confident: "{n}% confident",
    srcPhoto: "photo {n}", srcVoice: "voice note", srcMessage: "message",
    conflictLegend: "Conflict: {n}. Which is correct?", notSure: "Not sure: tell the doctor both",
    noRules: "No red-flag rules matched.", matchedBy: "Matched by {n}",
    pendingOne: "1 item still needs your decision.", pendingMany: "{n} items still need your decision.",
    allChecked: "All items checked. You can generate the handoff.",
    verifierDown: "The independent check could not run, so every item needs your confirmation.",
    handoffFailed: "Could not build the handoff.",
    handoffTitle: "Emergency handoff", sbarAria: "SBAR handoff card",
    familyTitle: "What to do now",
    doctorTitle: "For the doctor",
    generated: "Generated {n} · only items confirmed by you",
    sbarS: "S · Situation", sbarB: "B · Background", sbarA: "A · Assessment", sbarR: "R · Recommendation",
    disclaimerShort: "Decision support only. Not a medical diagnosis.",
    speak: "Read aloud", print: "Print", fhir: "Download FHIR record", hospitals: "Nearest hospitals",
    ambulance: "Call ambulance 108", qrTitle: "Show this at the hospital desk",
    qrAria: "QR code containing the handoff summary", restart: "Start a new case",
    footerStrong: "Decision support only. Not a medical diagnosis.",
    footerRest: " In an emergency call 112 (ambulance 108). Nothing you add is stored on our servers.",
    speakTriage: "Triage {n}.",
    stChecking: "… Checking", waitCheck: "Independent check running. Decisions unlock in a moment.", checkDone: "Independent check finished.",
    checkingTitle: "First look. Independent check running…",
    checkingText: "Gemini is re-reading every input to confirm these facts. You can decide once it finishes.",
    backupTitle: "Demo backup: saved Gemini result",
    backupText: " Gemini did not answer in time, so Sanket is showing the result a real Gemini run produced on {n} for these exact demo inputs. Real cases never use saved results.",
    howTitle: "How Sanket checked this",
    byAI: "Gemini", byCode: "code, not AI", byYou: "you",
    how1: "Read your inputs", how1d: "{n} facts pulled into a strict format, each with the exact words it came from.",
    how2: "Evidence check", how2d: "Quotes from your message or voice note found word-for-word: {a}. Not found, so flagged: {b}. Quotes from photos (checked by the auditor): {c}.",
    how3: "Independent auditor", how3d: "A second Gemini pass re-read every input. Supported: {a}. Partly: {b}. Not found: {c}. Contradicted: {d}. Possibly missed: {e}. Conflicts between sources: {f}.",
    how3off: "The independent check could not run, so nothing is marked as matching the source.",
    how4: "Drug dictionary and safety rules", how4d: "Medicines recognised: {a} of {b}. Red-flag rules matched: {c}. Drug warnings: {d}.",
    how5: "Your decision", how5d: "Waiting for your decision: {n}. Nothing reaches the doctor until you check it.",
    how5none: "Everything passed. You still approve the final handoff.",
  },
  hi: {
    skip: "मुख्य सामग्री पर जाएँ",
    tagline: "उलझन से साफ़ कदम तक।",
    call112: "112 पर कॉल",
    call112Aria: "112 पर कॉल करें, भारत का इमरजेंसी नंबर",
    langBtn: "English",
    langAria: "Switch to English (अंग्रेज़ी में बदलें)",
    stepCapture: "जानकारी", stepVerify: "जाँच", stepHandoff: "हैंडऑफ़",
    captureTitle: "क्या हुआ है?",
    captureLead: "जो कुछ भी आपके पास है, जोड़ें: वॉइस नोट, पर्चे या रिपोर्ट की फ़ोटो, या मैसेज, अंग्रेज़ी, हिंदी या हिंग्लिश में। Sanket इसे व्यवस्थित करता है, जाँचता है, और डॉक्टर के लिए हैंडऑफ़ तैयार करता है।",
    demoLabel: "डेमो केस आज़माएँ", demoPlaceholder: "एक सैंपल चुनें…", demoLoad: "लोड",
    demoHint: "डेमो केस में काल्पनिक मरीज़ और वॉटरमार्क वाले दस्तावेज़ हैं।",
    voiceTitle: "वॉइस नोट", recStart: "रिकॉर्डिंग शुरू करें", recStop: "रिकॉर्डिंग रोकें", recAgain: "फिर से रिकॉर्ड करें",
    recIdle: "2 मिनट तक।", recProcessing: "रिकॉर्डिंग तैयार हो रही है…", recReady: "वॉइस नोट तैयार ({n} सेकंड)।",
    recFailed: "रिकॉर्डिंग नहीं हो सकी। फिर से कोशिश करें या फ़ाइल अपलोड करें।",
    recRunning: "रिकॉर्डिंग… {n} सेकंड", micDenied: "माइक्रोफ़ोन उपलब्ध नहीं है। माइक की अनुमति दें, या ऑडियो फ़ाइल अपलोड करें।",
    audioUpload: "…या ऑडियो फ़ाइल अपलोड करें", audioProcessing: "ऑडियो तैयार हो रहा है…", audioReady: "ऑडियो फ़ाइल तैयार: {n}",
    audioFailed: "यह ऑडियो फ़ाइल पढ़ी नहीं जा सकी।", sampleVoice: "सैंपल वॉइस नोट लोड हो गया।",
    photosTitle: "फ़ोटो", photosAdd: "फ़ोटो जोड़ें (अधिकतम 4)", photosChoose: "फ़ोटो चुनें", photosSelected: "चुनी गई फ़ोटो",
    photoAlt: "फ़ोटो {n}", photoRemove: "फ़ोटो {n} हटाएँ", photoMax: "आप अधिकतम {n} फ़ोटो जोड़ सकते हैं।",
    photoBad: "{n} पढ़ी नहीं जा सकी। JPEG या PNG फ़ोटो आज़माएँ।",
    messageTitle: "मैसेज या नोट्स",
    messagePlaceholder: "जैसे: पापा बाथरूम में गिर गए, सिर पर चोट लगी, खून पतला करने की दवा लेते हैं…",
    analyze: "जाँचें और सत्यापित करें", needInput: "पहले वॉइस नोट, फ़ोटो या मैसेज जोड़ें।",
    sampleError: "डेमो केस लोड नहीं हो सका। इंटरनेट जाँचें और फिर से Load दबाएँ।",
    prog1: "फ़ोटो पढ़ रहे हैं और वॉइस नोट सुन रहे हैं…", prog2: "दवाएँ, एलर्जी और लक्षण निकाल रहे हैं…",
    analyzeFailed: "जाँच नहीं हो सकी। फिर से कोशिश करें।", network: "नेटवर्क की समस्या। फिर से कोशिश करें।",
    verifyTitle: "कदम उठाने से पहले जाँचें", heard: "Sanket ने क्या सुना", englishPrefix: "अंग्रेज़ी में: ",
    legendAria: "स्थिति के निशान",
    legendNote: "\"स्रोत से मेल\" का मतलब है कि आपकी फ़ोटो, वॉइस नोट या मैसेज में यही लिखा है और एक अलग AI जाँच ने भी इसे सही पाया। इसका मतलब यह नहीं कि किसी डॉक्टर ने इसे मेडिकल रूप से सही माना है।",
    stVerified: "✓ स्रोत से मेल", stConfirm: "! कृपया पुष्टि करें", stUnverified: "? इनपुट में नहीं मिला", stConflict: "✕ विरोधाभास",
    safetyTitle: "सुरक्षा जाँच", safetyHint: "(नियमों से, AI से नहीं)",
    back: "वापस", generate: "हैंडऑफ़ बनाएँ",
    preliminary: "शुरुआती आकलन: ",
    RED: "इमरजेंसी", AMBER: "जल्दी दिखाएँ", GREEN: "इमरजेंसी नहीं",
    REDmsg: "अभी 112 / 108 पर कॉल करें। नीचे दी गई सूची देखें।",
    AMBERmsg: "कुछ घंटों में डॉक्टर को दिखाएँ। नीचे दी गई चेतावनियों को नज़रअंदाज़ न करें।",
    GREENmsg: "कोई इमरजेंसी संकेत नहीं मिला। चिंता हो तो 112 पर कॉल करें।",
    gPatient: "मरीज़", gAllergy: "एलर्जी", gMedication: "दवाएँ", gCondition: "बीमारियाँ",
    gSymptom: "लक्षण", gVital: "वाइटल साइन", gMissed: "शायद छूट गया",
    keep: "रखें", yesCorrect: "हाँ, सही है", remove: "हटाएँ", addIt: "जोड़ें", dismiss: "छोड़ें",
    badgeAllergy: "एलर्जी", badgeHighAlert: "हाई-अलर्ट दवा",
    evidence: "सबूत", fromSrc: "{n} से", confident: "{n}% भरोसा",
    srcPhoto: "फ़ोटो {n}", srcVoice: "वॉइस नोट", srcMessage: "मैसेज",
    conflictLegend: "विरोधाभास: {n}। कौन सा सही है?", notSure: "पक्का नहीं: डॉक्टर को दोनों बताएँ",
    noRules: "कोई खतरे का नियम लागू नहीं हुआ।", matchedBy: "मिलान: {n}",
    pendingOne: "1 चीज़ पर अभी आपका फ़ैसला बाकी है।", pendingMany: "{n} चीज़ों पर अभी आपका फ़ैसला बाकी है।",
    allChecked: "सब जाँच लिया गया। अब आप हैंडऑफ़ बना सकते हैं।",
    verifierDown: "स्वतंत्र जाँच नहीं चल सकी, इसलिए हर चीज़ की पुष्टि आपको करनी होगी।",
    handoffFailed: "हैंडऑफ़ नहीं बन सका।",
    handoffTitle: "इमरजेंसी हैंडऑफ़", sbarAria: "SBAR हैंडऑफ़ कार्ड",
    familyTitle: "अभी क्या करें",
    doctorTitle: "डॉक्टर के लिए (अंग्रेज़ी में)",
    generated: "{n} पर बना · सिर्फ़ आपकी पुष्टि की गई जानकारी",
    sbarS: "S · स्थिति", sbarB: "B · पृष्ठभूमि", sbarA: "A · आकलन", sbarR: "R · सुझाव",
    disclaimerShort: "सिर्फ़ निर्णय में मदद के लिए। यह मेडिकल डायग्नोसिस नहीं है।",
    speak: "पढ़कर सुनाएँ", print: "प्रिंट करें", fhir: "FHIR रिकॉर्ड डाउनलोड करें", hospitals: "नज़दीकी अस्पताल",
    ambulance: "एम्बुलेंस 108 पर कॉल", qrTitle: "अस्पताल के काउंटर पर यह दिखाएँ",
    qrAria: "हैंडऑफ़ सारांश वाला QR कोड", restart: "नया केस शुरू करें",
    footerStrong: "सिर्फ़ निर्णय में मदद के लिए। यह मेडिकल डायग्नोसिस नहीं है।",
    footerRest: " इमरजेंसी में 112 (एम्बुलेंस 108) पर कॉल करें। आपकी कोई जानकारी हमारे सर्वर पर सेव नहीं होती।",
    speakTriage: "स्थिति: {n}।",
    stChecking: "… जाँच जारी", waitCheck: "स्वतंत्र जाँच चल रही है। थोड़ी देर में आप फ़ैसला कर सकेंगे।", checkDone: "स्वतंत्र जाँच पूरी हुई।",
    checkingTitle: "पहली झलक। स्वतंत्र जाँच चल रही है…",
    checkingText: "Gemini हर इनपुट दोबारा पढ़कर इन जानकारियों की पुष्टि कर रहा है। जाँच पूरी होने पर आप फ़ैसला कर सकेंगे।",
    backupTitle: "डेमो बैकअप: सेव किया गया Gemini नतीजा",
    backupText: " Gemini ने समय पर जवाब नहीं दिया, इसलिए Sanket इन्हीं डेमो इनपुट पर {n} को चले असली Gemini का नतीजा दिखा रहा है। असली केस में सेव किए नतीजे कभी इस्तेमाल नहीं होते।",
    howTitle: "Sanket ने इसे कैसे जाँचा",
    byAI: "Gemini", byCode: "कोड, AI नहीं", byYou: "आप",
    how1: "आपके इनपुट पढ़े", how1d: "{n} जानकारियाँ तय फ़ॉर्मेट में निकाली गईं, हर एक के साथ वे शब्द जहाँ से वह मिली।",
    how2: "सबूत की जाँच", how2d: "मैसेज या वॉइस नोट में हूबहू मिले वाक्य: {a}। नहीं मिले, इसलिए चिह्नित: {b}। फ़ोटो वाले वाक्य (जाँचकर्ता ने जाँचे): {c}।",
    how3: "स्वतंत्र जाँचकर्ता", how3d: "Gemini ने दूसरी बार हर इनपुट फिर से पढ़ा। सही: {a}। आंशिक: {b}। नहीं मिले: {c}। उलटे: {d}। शायद छूटे: {e}। स्रोतों में विरोधाभास: {f}।",
    how3off: "स्वतंत्र जाँच नहीं चल सकी, इसलिए किसी भी चीज़ को स्रोत से मेल नहीं माना गया।",
    how4: "दवा-सूची और सुरक्षा नियम", how4d: "पहचानी गई दवाएँ: {b} में से {a}। लागू खतरे के नियम: {c}। दवा-चेतावनियाँ: {d}।",
    how5: "आपका फ़ैसला", how5d: "आपके फ़ैसले का इंतज़ार: {n}। आपकी जाँच के बिना डॉक्टर तक कुछ नहीं जाता।",
    how5none: "सब कुछ जाँच में पास हुआ। आख़िरी हैंडऑफ़ फिर भी आप ही मंज़ूर करते हैं।",
  },
};

/* Fixed notes produced by the server's verifier, matched by their English start. */
const NOTE_HI = [
  ["Independent check unavailable", "स्वतंत्र जाँच उपलब्ध नहीं। कृपया पुष्टि करें।"],
  ["Low confidence", (note) => note.replace("Low confidence", "कम भरोसा")],
  ["Evidence quote not found", "सबूत का वाक्य स्रोत में हूबहू नहीं मिला।"],
  ["Not checked by the auditor", "जाँचकर्ता ने इसे नहीं जाँचा।"],
  ["Auditor could not find this", (note) => "जाँचकर्ता को यह इनपुट में नहीं मिला: " + afterFirstColon(note)],
  ["Auditor found a contradiction", (note) => "जाँचकर्ता को विरोधाभास मिला: " + afterFirstColon(note)],
  ["Auditor:", (note) => "जाँचकर्ता: " + note.slice("Auditor:".length).trim()],
  ["Not in Sanket's drug dictionary", "यह दवा Sanket की दवा-सूची में नहीं है। स्ट्रिप पर नाम जाँचें।"],
  ["Closest dictionary match", (note) => note.replace("Closest dictionary match:", "सबसे नज़दीकी दवा:")],
  ["From an older document", "पुराने दस्तावेज़ से। क्या यह दवा अभी भी चल रही है?"],
  ["The auditor thinks", "जाँचकर्ता के अनुसार पहली बार में यह छूट गया था। सही हो तो जोड़ें।"],
];

const LANG_STORAGE_KEY = "sanket-lang";

/**
 * Everything after the first ": " (the server's reason text).
 * @param {string} note
 * @returns {string}
 */
function afterFirstColon(note) {
  return note.split(": ").slice(1).join(": ");
}

/**
 * The saved language, else Hindi when the browser prefers it, else English.
 * @returns {"en"|"hi"}
 */
function initialLanguage() {
  try {
    const saved = localStorage.getItem(LANG_STORAGE_KEY);
    if (saved === "hi" || saved === "en") return saved;
  } catch {
    /* private mode */
  }
  return (navigator.language || "").toLowerCase().startsWith("hi") ? "hi" : "en";
}

let LANG = initialLanguage();

/**
 * Translate a key into the current language, filling {placeholders} from params.
 * Falls back to English, then to the key itself.
 * @param {string} key
 * @param {Object<string, *>} [params]
 * @returns {string}
 */
function t(key, params = {}) {
  const template = (I18N[LANG] && I18N[LANG][key]) ?? I18N.en[key] ?? key;
  return template.replace(/\{(\w+)\}/g, (_, name) => (params[name] ?? ""));
}

/**
 * Hindi version of a fixed server note (other notes pass through unchanged).
 * @param {string} note
 * @returns {string}
 */
function translateNote(note) {
  if (LANG !== "hi") return note;
  for (const [prefix, hindi] of NOTE_HI) {
    if (note.startsWith(prefix)) return typeof hindi === "function" ? hindi(note) : hindi;
  }
  return note;
}

/** Static text in index.html: data-i18n (text), data-i18n-placeholder, data-i18n-aria (aria-label). */
function applyStaticText() {
  document.documentElement.lang = LANG;
  document.querySelectorAll("[data-i18n]").forEach((node) => {
    node.textContent = t(node.dataset.i18n);
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((node) => {
    node.placeholder = t(node.dataset.i18nPlaceholder);
  });
  document.querySelectorAll("[data-i18n-aria]").forEach((node) => {
    node.setAttribute("aria-label", t(node.dataset.i18nAria));
  });
}

/**
 * Switch language, remember it and redraw the static text.
 * @param {"en"|"hi"} lang
 */
function setLang(lang) {
  LANG = lang;
  try {
    localStorage.setItem(LANG_STORAGE_KEY, lang);
  } catch {
    /* private mode */
  }
  applyStaticText();
}
