/* =========================================================
   A.S.T.R.A – Web-HUD Logik
   - WebSocket-Verbindung zum Python-Server
   - Spracheingabe (Web Speech API, am besten in Chrome/Edge)
   - Sprachausgabe (speechSynthesis des Browsers)
   - Farbthemen
   ========================================================= */

const $ = (id) => document.getElementById(id);
const orb = $("orb");
const log = $("log");
const input = $("input");

const state = {
  ws: null,
  name: "ASTRA",
  lang: "de-DE",
  wakeWord: "astra",
  current: null,        // aktuelle Antwort-Blase
  speakBuffer: "",
  voice: null,
  recognizing: false,
  followUpUntil: 0,
};

/* ------------------------------------------------------------ Hilfen */
function setOrb(s, label) {
  orb.dataset.state = s;
  $("state-label").textContent = label ?? {
    idle: "bereit", listening: "hört zu", thinking: "denkt nach", speaking: "spricht",
  }[s] ?? s;
}

function addMsg(kind, text) {
  const div = document.createElement("div");
  div.className = `msg ${kind}`;
  if (kind === "user" || kind === "astra") {
    const who = document.createElement("span");
    who.className = "who";
    who.textContent = kind === "user" ? "DU" : state.name.toUpperCase();
    div.appendChild(who);
  }
  const body = document.createElement("span");
  body.className = "body";
  body.textContent = text;
  div.appendChild(body);
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
  return div;
}

function toast(text, ms = 6000) {
  const t = $("toast");
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), ms);
}

/* ------------------------------------------------------------ Themen */
async function setupThemes(defaultTheme) {
  let themes = [];
  try { themes = await (await fetch("/static/themes.json")).json(); } catch { /* egal */ }
  const saved = localStorage.getItem("astra-theme") || defaultTheme || "cyan";
  const box = $("themes");
  const apply = (name) => {
    document.documentElement.dataset.theme = name;
    localStorage.setItem("astra-theme", name);
    [...box.children].forEach((b) => b.classList.toggle("active", b.dataset.name === name));
    document.querySelector("link[rel=icon]").href = `/assets/icon/astra-icon-${name}.svg`;
  };
  themes.forEach((t) => {
    const b = document.createElement("button");
    b.dataset.name = t.name;
    b.title = t.label;
    b.style.setProperty("--c1", t.primary);
    b.style.setProperty("--c2", t.secondary);
    b.onclick = () => apply(t.name);
    box.appendChild(b);
  });
  apply(saved);
}

/* ------------------------------------------------------------ Uhr */
function tick() {
  const now = new Date();
  $("clock-time").textContent = now.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  $("clock-date").textContent = now.toLocaleDateString("de-DE", { weekday: "long", day: "2-digit", month: "long" }).toUpperCase();
}

/* ------------------------------------------------------------ Sprachausgabe */
function pickVoice() {
  const voices = speechSynthesis.getVoices().filter((v) => v.lang.startsWith(state.lang.slice(0, 2)));
  const prefer = ["Seraphina", "Katja", "Google Deutsch", "Amala", "Anna", "Hedda"];
  state.voice = prefer.map((p) => voices.find((v) => v.name.includes(p))).find(Boolean) || voices[0] || null;
  $("sys-voice").textContent = state.voice ? state.voice.name.replace(/Microsoft |Online \(Natural\) - .*/g, "") : "Standard";
}

function speak(text) {
  if (!$("opt-speak").checked || !("speechSynthesis" in window)) return;
  const clean = text.replace(/https?:\/\/\S+/g, "Link").replace(/[*_#`>]/g, "").trim();
  if (!clean) return;
  const u = new SpeechSynthesisUtterance(clean);
  u.lang = state.lang;
  if (state.voice) u.voice = state.voice;
  u.rate = 1.05;
  u.onstart = () => setOrb("speaking");
  u.onend = () => {
    if (!speechSynthesis.speaking && !speechSynthesis.pending) {
      setOrb("idle");
      state.followUpUntil = Date.now() + 8000;
    }
  };
  speechSynthesis.speak(u);
}

/* Während des Streamens satzweise vorlesen → ASTRA spricht schneller los */
function speakStreaming(delta, final = false) {
  state.speakBuffer += delta;
  const re = /^([\s\S]*?[.!?…:])(\s|$)/;
  let m;
  while ((m = state.speakBuffer.match(re))) {
    speak(m[1]);
    state.speakBuffer = state.speakBuffer.slice(m[0].length);
  }
  if (final && state.speakBuffer.trim()) {
    speak(state.speakBuffer);
    state.speakBuffer = "";
  }
}

/* ------------------------------------------------------------ WebSocket */
function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  state.ws = ws;
  ws.onopen = () => { $("sys-status").textContent = "Online"; setOrb("idle"); };
  ws.onclose = () => {
    $("sys-status").textContent = "Getrennt";
    setOrb("idle", "verbindung getrennt");
    setTimeout(connect, 2000);
  };
  ws.onmessage = (ev) => handle(JSON.parse(ev.data));
}

function handle(msg) {
  switch (msg.type) {
    case "status":
      if (msg.text === "bereit") break;
      if (!speechSynthesis.speaking) setOrb("thinking", msg.text);
      break;
    case "delta":
      if (!state.current) state.current = addMsg("astra", "");
      state.current.querySelector(".body").textContent += msg.text;
      log.scrollTop = log.scrollHeight;
      speakStreaming(msg.text);
      break;
    case "done":
      speakStreaming("", true);
      state.current = null;
      if (!speechSynthesis.speaking && !speechSynthesis.pending) setOrb("idle");
      break;
    case "confirm_request":
      askConfirm(msg);
      break;
    case "notify":
      addMsg("system", "⏰ " + msg.text);
      toast(msg.text);
      speak(msg.text);
      break;
    case "error":
      addMsg("astra error", msg.text);
      state.current = null;
      setOrb("idle", "fehler");
      break;
  }
}

function send(text) {
  text = text.trim();
  if (!text || !state.ws || state.ws.readyState !== 1) return;
  speechSynthesis.cancel();
  state.speakBuffer = "";
  addMsg("user", text);
  state.ws.send(JSON.stringify({ type: "message", text }));
  setOrb("thinking");
}

/* ------------------------------------------------------------ Bestätigung */
function askConfirm(req) {
  $("confirm-tool").textContent = req.tool;
  $("confirm-input").textContent = JSON.stringify(req.input, null, 2);
  $("confirm").hidden = false;
  speak("Dafür brauche ich deine Bestätigung.");
  const answer = (ok) => {
    $("confirm").hidden = true;
    state.ws.send(JSON.stringify({ type: "confirm", id: req.id, approved: ok }));
    addMsg("system", ok ? `✔ ${req.tool} erlaubt` : `✖ ${req.tool} abgelehnt`);
  };
  $("confirm-yes").onclick = () => answer(true);
  $("confirm-no").onclick = () => answer(false);
}

/* ------------------------------------------------------------ Spracheingabe */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let recognition = null;

function setupRecognition() {
  if (!SR) {
    $("sys-mic").textContent = "nicht unterstützt";
    $("btn-mic").title = "Spracheingabe wird von diesem Browser nicht unterstützt (Chrome/Edge verwenden)";
    return;
  }
  $("sys-mic").textContent = "bereit";
  recognition = new SR();
  recognition.lang = state.lang;
  recognition.interimResults = true;
  recognition.continuous = false;

  recognition.onstart = () => {
    state.recognizing = true;
    $("btn-mic").classList.add("active");
    if (!$("opt-wake").checked || Date.now() < state.followUpUntil) setOrb("listening");
  };
  recognition.onresult = (ev) => {
    const res = ev.results[ev.results.length - 1];
    const text = res[0].transcript;
    if (!$("opt-wake").checked) input.value = text;
    if (!res.isFinal) return;

    if ($("opt-wake").checked && Date.now() > state.followUpUntil) {
      const re = new RegExp(`\\b(${state.wakeWord}|aster|astro|estra)\\b[,.!?]?`, "i");
      const m = text.match(re);
      if (!m) return;
      const cmd = (text.slice(0, m.index) + text.slice(m.index + m[0].length)).trim();
      if (!cmd) { speak("Ja?"); state.followUpUntil = Date.now() + 8000; return; }
      send(cmd);
    } else {
      input.value = "";
      send(text);
    }
  };
  recognition.onerror = (ev) => {
    if (ev.error === "not-allowed") $("sys-mic").textContent = "blockiert";
  };
  recognition.onend = () => {
    state.recognizing = false;
    $("btn-mic").classList.remove("active");
    if (orb.dataset.state === "listening") setOrb("idle");
    // Im Aktivierungswort-Modus dauerhaft weiter zuhören
    if ($("opt-wake").checked) setTimeout(startListening, 300);
  };
}

function startListening() {
  if (!recognition || state.recognizing) return;
  if (speechSynthesis.speaking) { setTimeout(startListening, 400); return; }
  try { recognition.start(); } catch { /* läuft schon */ }
}

/* ------------------------------------------------------------ HUD-Kern laden */
async function loadOrb() {
  try {
    const svg = await (await fetch("/static/orb.svg")).text();
    orb.insertAdjacentHTML("beforeend", svg);
  } catch { /* ohne Kern geht es auch */ }
}

/* ------------------------------------------------------------ Start */
async function init() {
  await loadOrb();
  try {
    const cfg = await (await fetch("/api/config")).json();
    state.name = cfg.name || "ASTRA";
    state.lang = cfg.language === "en" ? "en-US" : "de-DE";
    state.wakeWord = (cfg.wake_word || "astra").toLowerCase();
    $("sys-core").textContent = cfg.provider || "–";
    $("wake-word").textContent = state.wakeWord[0].toUpperCase() + state.wakeWord.slice(1);
    $("brand-name").textContent = state.name.split("").join(".").replace(/\.\./g, ".");
    await setupThemes(cfg.theme);
    const greet = cfg.user_name ? `Willkommen zurück, ${cfg.user_name}.` : "Systeme online.";
    addMsg("system", `${greet} Schreib mir oder klick auf den Kern, um zu sprechen.`);
  } catch {
    await setupThemes("cyan");
  }

  tick(); setInterval(tick, 1000);
  if ("speechSynthesis" in window) { pickVoice(); speechSynthesis.onvoiceschanged = pickVoice; }
  setupRecognition();
  connect();

  $("btn-send").onclick = () => { send(input.value); input.value = ""; };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { send(input.value); input.value = ""; } });
  $("btn-mic").onclick = startListening;
  orb.onclick = startListening;
  $("btn-reset").onclick = () => {
    state.ws?.send(JSON.stringify({ type: "reset" }));
    log.innerHTML = "";
    addMsg("system", "Neues Gespräch gestartet.");
  };
  $("opt-wake").onchange = (e) => { if (e.target.checked) startListening(); else recognition?.stop(); };
  document.querySelectorAll(".chip").forEach((c) => (c.onclick = () => send(c.textContent)));

  // Leertaste gedrückt halten = sprechen (wenn nicht im Textfeld)
  document.addEventListener("keydown", (e) => {
    if (e.code === "Space" && document.activeElement !== input && !e.repeat) { e.preventDefault(); startListening(); }
  });
}

init();
