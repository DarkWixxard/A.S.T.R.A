/* =========================================================
   A.S.T.R.A – Web-HUD Logik
   - WebSocket-Verbindung zum Python-Server
   - Spracheingabe (Web Speech API, am besten in Chrome/Edge)
   - Sprachausgabe (Browser-Stimmen oder Piper, siehe tts.js)
   - Farbthema (aus config.yaml)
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
  wakePattern: "",
  busy: 0,
  turn: 0,              // laufende Nummer deiner Nachrichten
  staleTurn: 0,         // Antworten bis zu dieser Nummer sind abgebrochen und werden verworfen
  localOnly: false,
  webStt: "browser",
  current: null,        // aktuelle Antwort-Blase
  speakBuffer: "",
  voice: null,
  recognizing: false,
  followUpUntil: 0,
  // Stimme & Spracheingabe – Standardwerte, werden aus config.yaml überschrieben
  voicePref: "",        // Teil des Stimmennamens, z. B. "Katja" oder "Conrad"
  rate: 1.05,           // Sprechtempo (0.5 – 2)
  pitch: 1.0,           // Tonhöhe (0 – 2)
  pauseMs: 1500,        // so lange Stille, bis ein Satz als fertig gilt
};

/* ------------------------------------------------------------ Hilfen */
function setOrb(s, label) {
  orb.dataset.state = s;
  if (s !== "idle" && typeof Sleep !== "undefined") Sleep.activity();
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
/* Farbthema kommt ausschließlich aus config.yaml -> web.theme */
function applyTheme(name) {
  name = name || "violett";
  document.documentElement.dataset.theme = name;
  localStorage.removeItem("astra-theme");   // alte Auswahl aus dem Browser verwerfen
  document.querySelector("link[rel=icon]").href = `/assets/icon/astra-icon-${name}.svg`;
}

/* ------------------------------------------------------------ Uhr */
function tick() {
  const now = new Date();
  $("clock-time").textContent = now.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  $("clock-date").textContent = now.toLocaleDateString("de-DE", { weekday: "long", day: "2-digit", month: "long" }).toUpperCase();
}

/* ------------------------------------------------------------ Sprachausgabe */
function germanVoices() {
  if (!Tts.synth) return [];
  // Im Nur-lokal-Modus nur Stimmen, die der Browser selbst erzeugt (keine Cloud-Stimmen)
  return speechSynthesis.getVoices().filter((v) => v.lang.startsWith(state.lang.slice(0, 2))
    && (!state.localOnly || v.localService));
}

function voiceLabel(v) {
  return v.name.replace(/Microsoft |Online \(Natural\) - .*/g, "").trim();
}

const PIPER_VOICE = "piper:";

function pickVoice() {
  const voices = germanVoices();
  const saved = localStorage.getItem("astra.voice");
  const prefer = [saved, state.voicePref, "Seraphina", "Katja", "Google Deutsch", "Amala", "Anna", "Hedda"].filter(Boolean);
  state.voice = prefer.map((p) => voices.find((v) => v.name === p || v.name.toLowerCase().includes(p.toLowerCase()))).find(Boolean) || voices[0] || null;
  $("sys-voice").textContent = Tts.piper ? "Piper (lokal)" : state.voice ? voiceLabel(state.voice) : "Standard";

  // Auswahlliste im HUD füllen
  const sel = $("opt-voice");
  if (!sel) return;
  sel.innerHTML = "";
  if (Tts.server) {
    const o = document.createElement("option");
    o.value = PIPER_VOICE;
    o.textContent = "Piper (lokal)";
    o.selected = Tts.piper;
    sel.appendChild(o);
  }
  for (const v of voices) {
    const o = document.createElement("option");
    o.value = v.name;
    o.textContent = voiceLabel(v) + (v.localService ? "" : " (online)");
    if (!Tts.piper && state.voice && v.name === state.voice.name) o.selected = true;
    sel.appendChild(o);
  }
}

// opts (Übersetzer): { lang, voice, tempo, force } – andere Sprache/Stimme als sonst,
// force = auch bei ausgeschaltetem „Antworten vorlesen“ (Knopf „Nochmal“)
function speak(text, onEnd, opts = {}) {
  if (!(opts.force || $("opt-speak").checked) || !Tts.available) { onEnd?.(); return; }
  const clean = text.replace(/https?:\/\/\S+/g, "Link").replace(/[*_#`>]/g, "").trim();
  if (!clean) { onEnd?.(); return; }
  // Lange Texte (Briefing, Recherche-Fazit) satzweise vorlesen: Chrome/Edge brechen
  // eine sehr lange Äußerung sonst oft stumm ab oder beginnen sie gar nicht erst.
  if (clean.length > 220) {
    const parts = chunkSpeech(clean);
    if (parts.length > 1) {
      parts.forEach((p, i) => speakOne(p, i === parts.length - 1 ? onEnd : null, opts));
      return;
    }
  }
  speakOne(clean, onEnd, opts);
}

function chunkSpeech(text) {
  const out = [];
  let cur = "";
  for (const s of text.match(/[^.!?…。！？\n]+[.!?…。！？]*\s*|\n+/g) || [text]) {
    if (cur && (cur + s).length > 200) { out.push(cur.trim()); cur = ""; }
    cur += s;
  }
  if (cur.trim()) out.push(cur.trim());
  return out.filter(Boolean);
}

function speakOne(clean, onEnd, opts = {}) {
  const tempo = opts.tempo || 1;
  const u = {
    text: clean,
    lang: opts.lang || state.lang,
    foreign: !!opts.lang && opts.lang.slice(0, 2) !== state.lang.slice(0, 2),
    tempo,                                  // Faktor zu voice.piper_speed
    rate: state.rate * tempo,
    pitch: state.pitch,
  };
  // Fremde Sprache nie mit der deutschen Stimme (Piper kann ohne Browser-Stimme sprechen)
  u.voice = opts.voice || (u.foreign ? null : state.voice);
  u.onstart = () => { setOrb("speaking"); Translate.ownVoice(); };
  u.onend = () => {
    if (!Tts.speaking && !Tts.pending) {
      setOrb("idle");
      // Antworten ohne „Astra“ nur, wenn ASTRA eine FRAGE gestellt hat. Früher öffnete jede
      // Antwort 8 s lang das Mikrofon – dann rutschten Fernseher/Videos im Hintergrund als
      // Nachricht durch, ASTRA antwortete, das Fenster ging wieder auf … (Kettenreaktion)
      // Eine übersetzte Frage richtet sich an jemand anderen, nicht an dich.
      if (!opts.lang && /\?\s*["“”»]?\s*$/.test(clean)) state.followUpUntil = Date.now() + 8000;
    }
    onEnd?.();
  };
  u.onerror = () => {
    // Sprachausgabe ging nicht: Der Kern darf nicht auf „denkt nach“ stehen bleiben
    if (!state.busy && !Tts.speaking && !Tts.pending && ["thinking", "speaking"].includes(orb.dataset.state)) setOrb("idle");
    onEnd?.();
  };
  Tts.speak(u);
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
// Zugangs-Token: steht in der ausgelieferten Seite und ändert sich bei jedem Serverstart.
let wsToken = document.querySelector('meta[name="astra-token"]')?.content || "";

async function refreshToken() {
  // Nach einem Neustart des Servers ist das alte Token ungültig -> aus der Seite neu lesen.
  try {
    const html = await (await fetch("/", { cache: "no-store" })).text();
    const m = html.match(/<meta name="astra-token" content="([^"]+)">/);
    if (m) wsToken = m[1];
  } catch { /* Server noch nicht erreichbar */ }
}

/* Fehler und wichtige Ereignisse aus dem HUD in die Logdatei des Tages (data/logs/astra-JJJJ-MM-TT.log) */
function hudLog(level, text) {
  try {
    fetch("/api/log", { method: "POST", keepalive: true,
      headers: { "X-Astra-Token": wsToken, "Content-Type": "application/json" },
      body: JSON.stringify({ level, text: String(text).slice(0, 2000) }) }).catch(() => {});
  } catch { /* Logging darf nie stören */ }
}
window.addEventListener("error", (e) =>
  hudLog("error", `JS-Fehler: ${e.message} (${(e.filename || "").split("/").pop()}:${e.lineno})`));
window.addEventListener("unhandledrejection", (e) =>
  hudLog("error", `JS-Fehler (Promise): ${e.reason?.message || e.reason}`));

function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(wsToken)}`);
  let opened = false;
  state.ws = ws;
  ws.onopen = () => { opened = true; $("sys-status").textContent = "Online"; setOrb("idle"); };
  ws.onclose = async (ev) => {
    Translate.setMode(false);        // der Server merkt sich den Dolmetscher nur pro Verbindung
    if (opened) hudLog("warn", `Verbindung zum Server getrennt (Code ${ev?.code ?? "?"})`);
    setBusy(0);
    $("sys-status").textContent = "Getrennt";
    setOrb("idle", "verbindung getrennt");
    if (!opened) await refreshToken();
    setTimeout(connect, 2000);
  };
  ws.onmessage = (ev) => handle(JSON.parse(ev.data));
}

// Nachzügler einer Antwort, der du ins Wort gefallen bist: weder zeigen noch vorlesen
function handleStale(msg) {
  if (msg.type === "confirm_request") {
    state.ws?.send(JSON.stringify({ type: "confirm", id: msg.id, approved: false }));
  } else if (msg.type === "done" || msg.type === "error") {
    setBusy(state.busy - 1);
    if (!state.busy && !Tts.speaking && !Tts.pending && orb.dataset.state === "thinking") setOrb("idle");
  }
}

function handle(msg) {
  if (msg.turn && msg.turn <= state.staleTurn) { handleStale(msg); return; }
  switch (msg.type) {
    case "status":
      if (msg.text === "bereit") break;
      if (!Tts.speaking) setOrb("thinking", msg.text);
      break;
    case "todos":
      Todo.update(msg.items);
      if (msg.show) Todo.open();
      break;
    case "task":
      Activity.update(msg);
      break;
    case "history":
      // Fortgesetztes Gespräch (nach Neustart) – nur einmal pro Seitenaufruf anzeigen
      if (state.historyShown) break;
      state.historyShown = true;
      if (msg.items.length) addMsg("system", "Fortgesetztes Gespräch:");
      for (const it of msg.items) addMsg(it.role === "user" ? "user" : "astra", it.text);
      break;
    case "delta":
      if (!state.current) state.current = addMsg("astra", "");
      state.current.querySelector(".body").textContent += msg.text;
      log.scrollTop = log.scrollHeight;
      Sub.astra(msg.text);
      speakStreaming(msg.text);
      break;
    case "done":
      setBusy(state.busy - 1);
      // Schnellweg (Briefing, Brain) fertig: eine parallel laufende Antwort nicht abschneiden
      if (msg.fast) break;
      speakStreaming("", true);
      state.current = null;
      Sub.done();
      if (!Tts.speaking && !Tts.pending) setOrb("idle");
      break;
    case "confirm_request":
      askConfirm(msg);
      break;
    case "translation":
      Translate.show(msg);
      break;
    case "translate_mode":
      Translate.mode(msg);
      break;
    case "notify_backlog": {
      // Benachrichtigungen, die ankamen, während das HUD geschlossen war
      const items = msg.items || [];
      for (const it of items) {
        const when = (it.created || "").replace("T", " ").slice(0, 16);
        addMsg("system", `⏰ ${it.text}${when ? ` (${when})` : ""}`);
      }
      if (items.length === 1) { toast(items[0].text); speak(items[0].text); }
      else if (items.length > 1) {
        const t = `Du hast ${items.length} verpasste Benachrichtigungen.`;
        toast(t); speak(t);
      }
      break;
    }
    case "notify":
      addMsg("system", "⏰ " + msg.text);
      Sub.say(msg.text);
      toast(msg.text);
      speak(msg.text);
      break;
    case "error":
      setBusy(state.busy - 1);
      hudLog("warn", "Fehler angezeigt: " + msg.text);
      addMsg("astra error", msg.text);
      Sub.say(msg.text);
      state.current = null;
      setOrb("idle", "fehler");
      break;
    default:
      if (msg.type?.startsWith("research_")) ResearchGate.push(msg);
      else if (msg.type?.startsWith("orte_")) Geo.handle(msg);
      else if (msg.type?.startsWith("holo_")) Holo.handle(msg);
  }
}

/* ------------------------------------------------------------ Anhänge */
// Bilder/PDFs werden hochgeladen; die Nachricht verweist mit „upload:…“ darauf,
// ASTRA schaut sie sich dann mit dem Werkzeug look_at_image an.
const Attach = {
  items: [],   // { name, ref | null }
  render() {
    const box = $("attach-chips");
    box.innerHTML = "";
    this.items.forEach((it, i) => {
      const chip = document.createElement("span");
      chip.className = "chip" + (it.ref ? "" : " wait");
      chip.textContent = (it.ref ? "🖼 " : "… ") + it.name;
      chip.title = "Klicken zum Entfernen";
      chip.onclick = () => { this.items.splice(i, 1); this.render(); };
      box.appendChild(chip);
    });
  },
  async add(file) {
    if (!/^(image\/|application\/pdf)/.test(file.type)) { toast("Nur Bilder und PDFs können angehängt werden."); return; }
    if (file.size > 15 * 1024 * 1024) { toast("Datei ist zu groß (höchstens 15 MB)."); return; }
    const item = { name: file.name || "bild.png", ref: null };
    this.items.push(item); this.render();
    const post = () => fetch("/api/upload", { method: "POST", body: file,
      headers: { "X-Astra-Token": wsToken, "X-Filename": encodeURIComponent(item.name) } });
    try {
      let res = await post();
      if (res.status === 403) { await refreshToken(); res = await post(); }
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || res.statusText);
      item.ref = data.ref;
    } catch (err) {
      this.items = this.items.filter((x) => x !== item);
      toast("Anhängen fehlgeschlagen: " + err.message);
    }
    this.render();
  },
  pending() { return this.items.some((it) => !it.ref); },
  take() {
    const done = this.items.filter((it) => it.ref);
    this.items = []; this.render();
    return done;
  },
};

function send(text) {
  text = text.trim();
  if (Confirm.pending && !Attach.items.length) {   // getippte Antwort auf eine Rückfrage
    input.value = "";
    $("transcript").textContent = "";
    if (text) Confirm.answer(text);
    return;
  }
  // Läuft der Dolmetscher, ist auch „schließ die Karte“ nur ein Satz zum Übersetzen
  const own = !Attach.items.length && !Translate.active;
  // „schließ die Karte“ / „zeig die Karte wieder“ – ohne KI, also sofort
  const mc = !own ? null : mapCommand(text);
  if (mc && Geo.command(mc)) {
    input.value = "";
    $("transcript").textContent = "";
    state.followUpUntil = Date.now() + 8000;
    return;
  }
  // „schließ das Hologramm“ / „dreh es nach links“
  const hc = !own ? null : holoCommand(text);
  if (hc && Holo.command(hc)) {
    input.value = "";
    $("transcript").textContent = "";
    state.followUpUntil = Date.now() + 8000;
    return;
  }
  // „schließ die Recherche“ / „zeig die Recherche wieder“ – ebenfalls ohne KI
  const rc = !own ? null : researchCommand(text);
  if (rc && Research.command(rc)) {
    input.value = "";
    $("transcript").textContent = "";
    state.followUpUntil = Date.now() + 8000;
    return;
  }
  // „zeig meine ToDo-Liste“ / „schließ die ToDo-Liste“
  const td = !own ? null : todoCommand(text);
  if (td && Todo.command(td)) {
    input.value = "";
    $("transcript").textContent = "";
    state.followUpUntil = Date.now() + 8000;
    return;
  }
  // „zeig das HUD“ / „versteck das HUD“ erledigt das HUD selbst – ohne KI, also sofort
  const hud = !own ? null : hudCommand(text);
  if (hud) {
    input.value = "";
    $("transcript").textContent = "";
    View.set(hud === "hide", true);
    state.followUpUntil = Date.now() + 8000;
    return;
  }
  // „geh schlafen“ – sofort, ohne auf Gemini zu warten
  if (own && sleepCommand(text)) {
    input.value = "";
    $("transcript").textContent = "";
    Tts.cancel();
    state.speakBuffer = "";
    addMsg("user", text);
    const bye = "Gute Nacht. Sag Bescheid, wenn du mich brauchst.";
    addMsg("astra", bye);
    Sub.say(bye);
    speak(bye, () => { state.followUpUntil = 0; Sleep.sleep(); });
    return;
  }
  if (Attach.pending()) { toast("Anhang wird noch hochgeladen …", 2500); return; }
  const files = Attach.items.length && state.ws?.readyState === 1 ? Attach.take() : [];
  if (files.length) {
    text = (text || "Was siehst du darauf?") + "\n" +
      files.map((f) => `[Angehängt: ${f.ref} (${f.name})]`).join("\n");
  }
  if (!text || !state.ws || state.ws.readyState !== 1) return;
  Tts.cancel();
  state.speakBuffer = "";
  if (!Translate.active) Translate.hide();
  addMsg("user", text);
  Sub.user(text);
  state.ws.send(JSON.stringify({ type: "message", text, turn: ++state.turn }));
  setOrb("thinking");
  setBusy(state.busy + 1);
}

/* ------------------------------------------------------------ Übersetzer & Dolmetscher */
// Karte mit Original und Übersetzung, vorgelesen mit einer Stimme der Zielsprache.
// Erkannt und übersetzt wird auf dem Server (astra/translate.py).
const Translate = {
  active: false,          // Dolmetscher an: jeder Satz wird übersetzt
  language: "",
  last: null,             // letzte Übersetzung für „Nochmal“ / „Langsamer“
  _timer: null,

  voiceFor(lang) {
    const norm = (s) => s.toLowerCase().replace("_", "-");
    const short = lang.slice(0, 2).toLowerCase();
    const bases = short === "nb" ? ["nb", "no"] : [short];
    if (!Tts.synth) return null;
    const all = speechSynthesis.getVoices().filter((v) => bases.includes(norm(v.lang).split("-")[0])
      && (!state.localOnly || v.localService));
    const score = (v) => (norm(v.lang) === norm(lang) ? 4 : 0)
      + (/natural|google|premium|enhanced/i.test(v.name) ? 2 : 0) + (v.default ? 1 : 0);
    return all.sort((a, b) => score(b) - score(a))[0] || null;
  },

  // rate: Faktor zum normalen Tempo; force: auf Knopfdruck immer sprechen
  say(rate = 1, force = false) {
    if (!this.last || !Tts.available) return;
    const { text, lang, language } = this.last;
    const own = lang.slice(0, 2) === state.lang.slice(0, 2);
    const voice = own ? state.voice : this.voiceFor(lang);
    const can = voice || (own && Tts.piper) || Tts.speaks(lang);
    $("tr-note").textContent = can ? "" : `Keine Stimme für ${language} in diesem Browser.`;
    if (!can) {
      // Mit deutscher Stimme wäre es unverständlich – lieber sagen, dass sie fehlt
      speak(`Für ${language} fehlt mir eine Stimme. Du siehst die Übersetzung auf dem Bildschirm.`, null, { force });
      return;
    }
    speak(text, null, { lang, voice, tempo: rate, force });
  },
  again(rate) {
    Tts.cancel();
    this.say(rate, true);
  },

  show(msg) {
    this.last = msg;
    this.setMode(msg.active, this.language, msg.seconds);
    addMsg("astra", `${msg.language}: ${msg.text}`);
    $("tr-lang").textContent = msg.language;
    $("tr-original").textContent = msg.original;
    const out = $("tr-text");
    out.textContent = msg.text;
    out.lang = msg.lang;
    $("translate").hidden = false;
    Sub.clear();                       // steht schon groß auf der Karte
    this.say();
  },
  hide() { $("translate").hidden = true; },

  mode(msg) {
    this.setMode(msg.active, msg.language, msg.seconds);
    if (!msg.active) this.hide();
    addMsg("astra", msg.text);
    Sub.say(msg.text);
    speak(msg.text);
  },
  setMode(active, language = "", seconds = 0) {
    this.active = !!active;
    this.language = active ? language : "";
    $("tr-mode").hidden = $("tr-end").hidden = !this.active;
    clearTimeout(this._timer);
    // Der Server schaltet nach langer Pause ab – hier gleich mit
    if (this.active && seconds > 0) this._timer = setTimeout(() => {
      this.setMode(false);
      this.hide();
      addMsg("system", "Dolmetscher nach langer Pause ausgeschaltet.");
    }, seconds * 1000);
  },
  end() { if (this.active) send("Dolmetscher aus"); },

  // ASTRA fängt an zu sprechen: Beim Dolmetschen gilt jeder Satz – sie darf sich nicht
  // selbst hören, sonst übersetzt sie ihre eigene Übersetzung.
  ownVoice() { if (this.active) recognition?.discard?.(); },
};

/* ------------------------------------------------------------ Aufgaben-Panel */
// Hintergrund-Aufgaben live (Ereignisse "task"), dazu Erinnerungen und letzte Meldungen.
const Activity = {
  tasks: new Map(),
  STATUS: { queued: "wartet", running: "läuft", done: "fertig", failed: "fehler", cancelled: "abgebrochen" },
  KIND: { research: "Recherche" },
  async api(path, opts = {}) {
    const go = () => fetch(path, { ...opts, headers: { "X-Astra-Token": wsToken, ...(opts.headers || {}) } });
    let res = await go();
    if (res.status === 403) { await refreshToken(); res = await go(); }
    if (!res.ok) throw new Error(res.statusText);
    return res.json();
  },
  update(t) {
    const before = this.tasks.get(t.id);
    this.tasks.set(t.id, { ...(before || {}), ...t });
    this.badge();
    if ($("activity").hidden) return;
    // Nur Fortschritt geändert? Dann an Ort und Stelle aktualisieren (Knöpfe bleiben klickbar).
    const item = document.querySelector(`.act-item[data-id="${t.id}"]`);
    if (item && before && before.status === t.status) {
      const small = item.querySelector("small");
      if (small) small.textContent = t.text || "";
      const fill = item.querySelector(".act-bar i");
      if (fill) fill.style.width = `${Math.round((t.progress || 0) * 100)}%`;
      return;
    }
    this.renderTasks();
  },
  badge() {
    const open = [...this.tasks.values()].filter((t) => t.status === "running" || t.status === "queued").length;
    const b = $("tasks-badge");
    b.textContent = open;
    b.hidden = !open;
  },
  el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; },
  renderTasks() {
    const box = $("act-tasks");
    box.innerHTML = "";
    const items = [...this.tasks.values()].sort((a, b) => b.id - a.id).slice(0, 12);
    if (!items.length) box.appendChild(this.el("div", "act-empty", "Keine Hintergrund-Aufgaben. Sag z. B. „Recherchiere gründlich …“."));
    items.forEach((t) => {
      const item = this.el("div", "act-item");
      item.dataset.id = t.id;
      const row = this.el("div", "row");
      row.appendChild(this.el("span", "goal", `${this.KIND[t.kind] || t.kind}: ${t.goal}`));
      const right = this.el("span");
      right.appendChild(this.el("span", "st " + t.status, this.STATUS[t.status] || t.status));
      if (t.status === "running" || t.status === "queued") {
        const btn = this.el("button", "act-cancel", "Abbrechen");
        btn.title = "Aufgabe abbrechen";
        btn.onclick = async () => {
          btn.disabled = true;
          try { await this.api(`/api/tasks/${t.id}/cancel`, { method: "POST" }); } catch { toast("Abbrechen fehlgeschlagen."); }
        };
        right.append(" ", btn);
      }
      row.appendChild(right);
      item.appendChild(row);
      const note = ["abgebrochen", "fertig", "wartet", "startet"].includes(t.text) ? "" : t.text;
      item.appendChild(this.el("small", null, note || ""));
      if (t.status === "running" || t.status === "queued") {
        const bar = this.el("div", "act-bar");
        const fill = this.el("i");
        fill.style.width = `${Math.round((t.progress || 0) * 100)}%`;
        bar.appendChild(fill);
        item.appendChild(bar);
      }
      box.appendChild(item);
    });
  },
  list(id, items, render, empty) {
    const box = $(id);
    box.innerHTML = "";
    if (!items.length) box.appendChild(this.el("div", "act-empty", empty));
    items.forEach((it) => box.appendChild(render(it)));
  },
  async load() {
    const data = await this.api("/api/activity");
    data.aufgaben.forEach((t) => this.tasks.set(t.id, t));
    this.badge();
    this.renderTasks();
    this.list("act-reminders", data.erinnerungen, (r) => {
      const item = this.el("div", "act-item");
      const row = this.el("div", "row");
      row.append(this.el("span", "goal", r.nachricht), this.el("span", "st", `${r.wochentag} ${r.faellig}`));
      item.appendChild(row);
      if (r.wiederholung && r.wiederholung !== "einmalig") item.appendChild(this.el("small", null, r.wiederholung));
      return item;
    }, "Keine offenen Erinnerungen.");
    this.list("act-notes", data.meldungen, (n) => {
      const item = this.el("div", "act-item");
      item.appendChild(this.el("span", "goal", n.text));
      item.appendChild(this.el("small", null, `${(n.zeit || "").replace("T", " ").slice(0, 16)} · ${n.quelle || "astra"}`));
      return item;
    }, "Noch keine Meldungen.");
  },
  async toggle() {
    const pop = $("activity");
    if (!pop.hidden) { pop.hidden = true; return; }
    $("history").hidden = true;
    pop.hidden = false;
    try { await this.load(); } catch { toast("Aufgaben konnten nicht geladen werden."); }
  },
};

/* ------------------------------------------------------------ ToDo-Liste */
// Gefüllt von ASTRA (Werkzeug todo_add) oder von Hand; gespeichert auf dem Server (astra/todo.py).
const Todo = {
  items: [],
  KIND: { soll: "Muss ich", moechte: "Möchte ich" },

  get openItems() { return this.items.filter((t) => t.status === "offen"); },
  isOpen() { return !$("todo").hidden; },
  open() {
    $("activity").hidden = $("history").hidden = true;
    $("todo").hidden = false;
  },
  close() {
    const was = this.isOpen();
    $("todo").hidden = true;
    return was;
  },
  async toggle() {
    if (this.close()) return;
    this.open();
    try { await this.load(); } catch { toast("ToDo-Liste konnte nicht geladen werden."); }
  },
  async load() { this.update(await Activity.api("/api/todos")); },
  async post(path, body) {
    try {
      await Activity.api("/api/todos" + path, { method: "POST", body: JSON.stringify(body),
        headers: { "Content-Type": "application/json" } });
      await this.load();
      return true;
    } catch {
      toast("ToDo-Liste konnte nicht geändert werden.");
      this.render();                     // Häkchen wieder auf den echten Stand
      return false;
    }
  },

  update(items) {
    this.items = items || [];
    const n = this.openItems.length;
    $("todo-badge").textContent = n;
    $("todo-badge").hidden = !n;
    this.render();
  },
  render() {
    const box = $("todo-list");
    const el = Activity.el;
    const top = $("todo").scrollTop;
    box.innerHTML = "";
    for (const [kind, title] of Object.entries(this.KIND)) {
      const part = this.openItems.filter((t) => t.art === kind);
      if (part.length) box.append(el("h3", null, title), ...part.map((t) => this.row(t)));
    }
    if (!box.children.length) {
      box.append(el("div", "act-empty", "Nichts offen. Sag z. B. „Erstelle mir eine ToDo-Liste von den Sachen, die ich noch machen soll oder möchte“."));
    }
    const done = this.items.filter((t) => t.status === "erledigt");
    if (done.length) {
      const clear = el("button", "act-cancel", "Erledigte entfernen");
      clear.onclick = () => this.post("/aufraeumen", {});
      box.append(el("h3", null, "Erledigt"), ...done.map((t) => this.row(t)), clear);
    }
    $("todo").scrollTop = top;
  },
  row(t) {
    const el = Activity.el;
    const done = t.status === "erledigt";
    const item = el("div", "todo-item" + (done ? " done" : ""));
    const label = el("label");
    const check = el("input");
    check.type = "checkbox";
    check.checked = done;
    check.onchange = () => this.post(`/${t.id}`, { status: check.checked ? "erledigt" : "offen" });
    label.append(check, el("span", null, t.text));
    item.append(label);
    if (t.faellig && !done) {
      const d = new Date();
      const today = [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((x) => String(x).padStart(2, "0")).join("-");
      const [y, m, day] = t.faellig.split("-");
      const when = t.faellig === today ? "heute" : `${day}.${m}.${y}`;
      item.append(el("span", "due" + (t.faellig <= today ? " late" : ""), t.faellig < today ? `überfällig (${when})` : when));
    }
    const del = el("button", "act-cancel", "✕");
    del.title = "Streichen";
    del.setAttribute("aria-label", `„${t.text}“ streichen`);
    del.onclick = () => this.post(`/${t.id}`, { status: "geloescht" });
    item.append(del);
    return item;
  },

  // „Zeig meine ToDo-Liste“ / „Schließ die ToDo-Liste“ – erledigt das HUD selbst, ohne KI
  command(action) {
    if (action === "close") {
      if (!this.close()) return false;
      speak("Okay.");
      return true;
    }
    this.open();
    const n = this.openItems.length;
    speak(n ? `Hier ist deine Liste. ${n === 1 ? "Ein Punkt ist" : n + " Punkte sind"} offen.` : "Deine Liste ist leer.");
    return true;
  },
  setup() {
    $("tb-todo").onclick = () => this.toggle();
    $("todo-close").onclick = () => this.close();
    $("todo-new").onsubmit = async (e) => {
      e.preventDefault();
      const text = $("todo-text").value.trim();
      if (text && await this.post("", { text, art: $("todo-kind").value })) $("todo-text").value = "";
    };
    // Leertaste, H und Enter gehören hier der Liste, nicht dem Mikrofon oder der Ansicht
    $("todo").addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Escape") this.close();
    });
  },
};

function todoCommand(text) {
  const t = commandText(text);
  const list = "(die |meine |mir die |mir meine )?(to[ -]?do|tu[ -]?du)s?[ -]?(liste|list)";
  if (new RegExp(`^(zeig|zeige|öffne|oeffne) ${list}( an| wieder)?$`).test(t)) return "open";
  if (new RegExp(`^((schließ|schließe|schliess|schliesse|versteck|verstecke) ${list}( wieder)?|(mach|mache) ${list} (wieder )?zu|${list} (zu|schließen|weg))$`).test(t)) return "close";
  return null;
}

// Solange ASTRA antwortet, wird „Senden“ zu „Stopp“ (Escape geht auch).
function setBusy(n) {
  state.busy = Math.max(0, n);
  const btn = $("btn-send");
  btn.textContent = state.busy ? "Stopp" : "Senden";
  btn.classList.toggle("stop", !!state.busy);
}

function stopAnswer() {
  if (!state.busy || !state.ws || state.ws.readyState !== 1) return;
  state.ws.send(JSON.stringify({ type: "stop" }));
  Tts.cancel();
  state.speakBuffer = "";
  $("confirm").hidden = true;
  Confirm.cancel();
  setOrb("thinking", "bricht ab");
}

// Du bist ASTRA ins Wort gefallen (barge.js): alles Alte beenden, bevor das Neue losgeht.
function interruptAnswer() {
  if (state.busy && state.ws?.readyState === 1) state.ws.send(JSON.stringify({ type: "stop" }));
  state.staleTurn = state.turn;
  Tts.cancel();
  state.speakBuffer = "";
  $("confirm").hidden = true;
  Confirm.cancel();
  if (state.current) state.current.querySelector(".body").textContent += " …";
  state.current = null;
  Sub.clear();
}

/* ------------------------------------------------------------ Erst antworten, dann anzeigen
   Startet ASTRA eine Recherche, soll sie zuerst sagen, dass sie loslegt – erst danach
   öffnet sich das Dashboard. Die Meldungen einer NEUEN Recherche werden deshalb kurz
   zurückgehalten, solange ASTRA noch antwortet oder spricht (höchstens 20 Sekunden). */
const ResearchGate = {
  held: [],
  holdId: null,
  passed: new Set(),
  since: 0,
  timer: null,

  busy() {
    return state.busy > 0 || Tts.speaking || Tts.pending;
  },
  push(msg) {
    if (msg.id && msg.id === this.holdId) { this.held.push(msg); return; }
    const fresh = msg.type === "research_start" && msg.id && msg.id !== Research.id && !this.passed.has(msg.id);
    if (fresh && this.busy()) {
      this.flush();                       // eine ältere zurückgehaltene zuerst zeigen
      this.holdId = msg.id;
      this.held = [msg];
      this.since = Date.now();
      this.timer = setInterval(() => {
        if (!this.busy() || Date.now() - this.since > 20000) this.flush();
      }, 200);
      return;
    }
    if (msg.id) this.passed.add(msg.id);
    Research.handle(msg);
  },
  flush() {
    clearInterval(this.timer);
    this.timer = null;
    const items = this.held;
    if (this.holdId) this.passed.add(this.holdId);
    this.held = [];
    this.holdId = null;
    for (const m of items) Research.handle(m);
  },
};

/* ------------------------------------------------------------ Bestätigung */
// Standard: per Sprache. ASTRA fragt laut, die nächste Äußerung (ohne Aktivierungswort)
// oder eine getippte Antwort gilt als Ja/Nein. Ein Nein hat immer Vorrang, Unklares
// wird nie als Ja gewertet. Was ASTRA während ihrer eigenen Frage hört, zählt nicht.
const YES_WORDS = new Set(["ja", "jawohl", "jo", "jep", "yes", "ok", "okay", "klar", "genau", "gerne",
  "mach", "machs", "bestätigt", "bestätige", "erlaubt", "los"]);
const NO_WORDS = new Set(["nein", "nee", "nö", "ne", "nicht", "no", "nope", "stopp", "stop", "abbrechen",
  "abbruch", "lass", "lieber", "keinesfalls", "niemals", "warte"]);

function parseYesNo(text) {
  const words = (text || "").toLowerCase().match(/[a-zäöüß]+/g) || [];
  if (words.some((w) => NO_WORDS.has(w))) return false;
  if (words.some((w) => YES_WORDS.has(w))) return true;
  return null;
}

const Confirm = {
  queue: [],
  current: null,
  readyAt: Infinity,      // erst nach der eigenen Frage zuhören
  _timer: null,
  get pending() { return !!this.current; },

  // Hört ASTRA gerade sich selbst? Dann Erkanntes verwerfen.
  deaf(startedAt = Date.now()) {
    return this.pending && (Tts.speaking || startedAt < this.readyAt);
  },

  question(req) {
    const v = req.input && typeof req.input.vorschau === "string" ? req.input.vorschau.trim() : "";
    const what = v ? v.replace(/[.!?]+$/, "") : `Ich möchte „${req.tool.replace(/_/g, " ")}“ ausführen`;
    return `${what}. Soll ich das machen?`;
  },

  details(req) {
    const rest = Object.entries(req.input || {}).filter(([k]) => k !== "vorschau");
    return rest.map(([k, val]) => `${k}: ${typeof val === "string" ? val : JSON.stringify(val)}`).join(" · ");
  },

  ask(req) {
    this.queue.push(req);
    if (!this.current) this.next();
  },

  next() {
    this.current = this.queue.shift() || null;
    if (!this.current) return;
    const req = this.current;
    Sleep.activity();
    const q = this.question(req);
    const extra = this.details(req);
    addMsg("system", `⚠ Bestätigung: ${q}${extra ? "\n" + extra : ""}\n(„ja“ oder „nein“ sagen oder tippen)`);
    Sub.say(q);
    Sub.show();
    state.followUpUntil = Date.now() + 120000;    // Antwort ohne Aktivierungswort
    this.sayThenListen(q);
    clearTimeout(this._timer);
    this._timer = setTimeout(() => {               // Server lehnt nach 2 Minuten ohnehin ab
      if (this.current === req) this.finish(false, "Keine Antwort – ich lasse es.");
    }, 115000);
  },

  // Frage vorlesen, danach zuhören. Falls die Sprachausgabe kein Ende meldet,
  // spätestens nach einer geschätzten Sprechdauer.
  sayThenListen(text) {
    const req = this.current;
    this.readyAt = Infinity;
    let done = false;
    const listen = () => {
      if (done || this.current !== req) return;
      done = true;
      clearTimeout(guard);
      this.readyAt = Date.now() + 300;
      setOrb("listening");
      startListening();
    };
    const guard = setTimeout(listen, Math.min(15000, 1500 + text.length * 90));
    speak(text, listen);
  },

  // true = als Antwort verbraucht
  answer(text) {
    if (!this.current) return false;
    const ok = parseYesNo(text);
    if (ok === null) {
      Sub.user(text);
      this.sayThenListen("Das habe ich nicht verstanden. Bitte sag ja oder nein.");
      Sub.say("Bitte „ja“ oder „nein“.");
      Sub.show();
      return true;
    }
    Sub.user(text);
    this.finish(ok, ok ? "Okay." : "Gut, dann nicht.");
    return true;
  },

  finish(ok, reply) {
    const req = this.current;
    clearTimeout(this._timer);
    this.current = null;
    this.readyAt = Infinity;
    state.followUpUntil = Date.now() + 8000;
    if (req && state.ws?.readyState === 1) {
      state.ws.send(JSON.stringify({ type: "confirm", id: req.id, approved: ok }));
    }
    if (req) addMsg("system", ok ? `✔ ${req.tool} erlaubt` : `✖ ${req.tool} abgelehnt`);
    if (reply) { speak(reply); Sub.say(reply); }
    this.next();
  },

  cancel() {
    clearTimeout(this._timer);
    this.queue = [];
    this.current = null;
    this.readyAt = Infinity;
  },
};

// Ohne nutzbares Mikrofon (oder mit bestaetigung: "fenster") bleibt das Fenster.
function voiceConfirmPossible() {
  return state.confirmMode !== "fenster" && !!recognition && !Meter.muted;
}

function askConfirm(req) {
  if (voiceConfirmPossible()) { Confirm.ask(req); return; }
  askConfirmWindow(req);
}

function askConfirmWindow(req) {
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
  if (state.webStt === "server") return setupServerRecognition();
  if (state.localOnly) {
    // Chrome/Edge schicken die Aufnahme zur Erkennung an Google – im Nur-lokal-Modus aus.
    $("sys-mic").textContent = "aus (nur lokal)";
    $("btn-mic").title = "Spracheingabe im HUD ist im Nur-lokal-Modus aus.";
    return;
  }
  if (!SR) {
    $("sys-mic").textContent = "nicht unterstützt";
    $("btn-mic").title = "Spracheingabe wird von diesem Browser nicht unterstützt (Chrome/Edge verwenden)";
    return;
  }
  $("sys-mic").textContent = "bereit";
  recognition = new SR();
  recognition.lang = state.lang;
  recognition.interimResults = true;
  // Dauerhaft zuhören: Der Satz gilt erst als fertig, wenn du state.pauseMs lang
  // nichts mehr sagst. So schickt ASTRA nicht schon bei einer kurzen Denkpause ab.
  recognition.continuous = true;
  recognition.maxAlternatives = 3;

  let finalText = "";
  let interimText = "";
  let pauseTimer = null;

  const resetUtterance = () => { finalText = ""; interimText = ""; clearTimeout(pauseTimer); pauseTimer = null; };

  // ASTRA wurde unterbrochen: Der nächste Satz geht an barge.js statt an handleUtterance
  let onHeard = null;
  let heardTimer = null;
  const heard = (text) => {
    const cb = onHeard;
    onHeard = null;
    clearTimeout(heardTimer);
    cb?.(text);
  };
  recognition.listenNow = (cb) => {
    onHeard = cb;
    clearTimeout(heardTimer);
    heardTimer = setTimeout(() => { heard(""); recognition.abort(); }, 6000);   // kein Wort erkannt
    const start = (tries) => {
      if (onHeard !== cb) return;
      try { recognition.start(); }
      catch { if (tries) setTimeout(start, 200, tries - 1); else heard(""); }   // beendet sich gerade noch
    };
    start(5);
  };

  const finish = () => {
    clearTimeout(pauseTimer);
    pauseTimer = null;
    const text = (finalText + " " + interimText).replace(/\s+/g, " ").trim();
    resetUtterance();
    if (!text) return;
    if (onHeard) { heard(text); return; }
    handleUtterance(text);
  };

  let started = false;     // ein verworfener Durchlauf darf den neuen nicht beenden
  recognition.onstart = () => {
    started = !!onHeard;
    state.recognizing = true;
    resetUtterance();
    $("btn-mic").classList.add("active");
    if (listensFreely()) setOrb("listening");
  };
  // eben Gehörtes verwerfen (ASTRA spricht gerade selbst); onend startet danach neu
  // redest du gerade? (dann nicht verwerfen)
  Object.defineProperty(recognition, "talking", { get: () => !!(finalText || interimText) });
  recognition.discard = () => { resetUtterance(); recognition.abort(); };
  recognition.onresult = (ev) => {
    clearTimeout(heardTimer);
    if (!onHeard && Confirm.deaf()) { finalText = ""; interimText = ""; return; }   // eigene Frage nicht als Antwort werten
    interimText = "";
    for (let i = ev.resultIndex; i < ev.results.length; i++) {
      const res = ev.results[i];
      if (res.isFinal) finalText += " " + bestAlternative(res);
      else interimText += " " + res[0].transcript;
    }
    const shown = (finalText + " " + interimText).replace(/\s+/g, " ").trim();
    $("transcript").textContent = shown;
    // Untertitel live mitschreiben – im Aktivierungswort-Modus erst, wenn ASTRA gemeint ist
    if (listensFreely() || wakeRegex().test(shown)) Sub.live(shown);
    if (Sleep.asleep && wakeRegex().test(shown)) { Sleep.activity(); setOrb("listening"); }
    if (!$("opt-wake").checked) input.value = shown;
    // Bei jedem neuen Wort die Pausen-Uhr neu starten
    clearTimeout(pauseTimer);
    pauseTimer = setTimeout(() => {
      finish();
      // ohne Aktivierungswort: nach dem Satz aufhören zuzuhören
      if (!$("opt-wake").checked) recognition.stop();
    }, state.pauseMs);
  };
  recognition.onerror = (ev) => {
    if (!["no-speech", "aborted"].includes(ev.error)) hudLog("warn", `Spracherkennung: ${ev.error}`);
    if (ev.error === "not-allowed") $("sys-mic").textContent = "blockiert";
  };
  recognition.onend = () => {
    state.recognizing = false;
    if (finalText || interimText) finish();   // Browser hat selbst beendet – Rest nicht verlieren
    else if (started) heard("");
    started = false;
    $("btn-mic").classList.remove("active");
    if (orb.dataset.state === "listening") setOrb("idle");
    // Im Aktivierungswort-Modus dauerhaft weiter zuhören
    if ($("opt-wake").checked) setTimeout(startListening, 300);
  };
}

// Unter den Alternativen der Erkennung die passendste nehmen: im Aktivierungswort-
// Modus bevorzugt eine, die das Aktivierungswort enthält, sonst die sicherste.
function bestAlternative(res) {
  const alts = Array.from(res);
  if ($("opt-wake").checked) {
    const re = wakeRegex();
    const hit = alts.find((a) => re.test(a.transcript));
    if (hit) return hit.transcript;
  }
  return alts[0].transcript;
}

// Muster kommt vom Server (astra/wake.py), damit HUD und Sprachmodus gleich reagieren.
function wakeRegex(extra = "") {
  const flags = "i" + extra;
  if (state.wakePattern) return new RegExp(state.wakePattern, flags);
  const esc = state.wakeWord.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "[\\s,]+");
  return new RegExp(`\\b${esc}\\b[,.!?]?`, flags);
}

/* Befehl nach dem Aktivierungswort: „bla bla. Astra, such mir X“ -> „such mir X“.
   Steht nichts dahinter („Such mir X, Astra“), zählt der Satz direkt davor. */
function wakeCommand(text, m) {
  const tidy = (t) => t.replace(wakeRegex("g"), " ").replace(/^[\s,.!?]+|[\s,]+$/g, "").replace(/\s{2,}/g, " ").trim();
  const after = tidy(text.slice(m.index + m[0].length));
  if (after) return after;
  const before = text.slice(0, m.index).split(/(?<=[.!?])\s+/).filter((x) => tidy(x));
  return before.length ? tidy(before[before.length - 1]) : "";
}

// Gilt gerade jeder Satz ASTRA – auch ohne Aktivierungswort?
function listensFreely() {
  return !$("opt-wake").checked || Translate.active || Date.now() < state.followUpUntil;
}

function closeCommandWithoutWake(text) {
  if (Attach.items.length || Translate.active) return false;
  const rc = researchCommand(text);
  if (rc?.action === "close" && Research.isOpen() && Research.command(rc)) return true;
  const mc = typeof mapCommand === "function" ? mapCommand(text) : null;
  if (mc === "close" && Geo.isOpen?.() && Geo.command(mc)) return true;
  if (Todo.isOpen() && todoCommand(text) === "close") return Todo.command("close");
  if (Holo.isOpen() && holoCommand(text) === "close") return Holo.command("close");
  return false;
}

function handleUtterance(text, startedAt = Date.now(), durationMs = 0) {
  if (Confirm.pending) {
    if (Confirm.deaf(startedAt)) return;
    // „Hey ASTRA, ja“ ist auch eine Antwort
    Confirm.answer(text.replace(wakeRegex(), " "));
    return;
  }
  // Rückfrage ohne Aktivierungswort nur, wenn die Aufnahme im Rückfrage-Fenster BEGANN –
  // sonst rutschte z. B. Fernsehton aus einer langen Aufnahme als Nachricht durch
  // Rückfrage-Antworten sind kurz: eine lange Aufnahme ohne „Astra“ ist Hintergrundton
  // Beim Dolmetschen gilt jeder Satz, auch ein langer
  const followUp = Translate.active
    || (Math.min(startedAt, Date.now()) <= state.followUpUntil && durationMs <= 15000);
  // „Schließe die Recherche“ / „Schließ die Karte“ gehen auch OHNE „Astra“, solange die
  // Ansicht offen ist – kurze, eindeutige Befehle, die sonst nichts auslösen können
  if ($("opt-wake").checked && !followUp && durationMs <= 12000 && closeCommandWithoutWake(text)) return;
  if ($("opt-wake").checked && !followUp) {
    const m = text.match(wakeRegex());
    if (!m) return;
    const cmd = wakeCommand(text, m);
    if (!cmd) { speak("Ja?"); state.followUpUntil = Date.now() + 8000; return; }
    send(cmd);
  } else {
    input.value = "";
    send(text);
  }
}

// Spracherkennung auf dem eigenen Server (Whisper) statt im Browser: Die Aufnahme geht
// nur an ASTRA (POST /api/stt), nie an Google. Aufgenommen wird, solange gesprochen wird;
// nach state.pauseMs Stille ist der Satz fertig. Im Aktivierungswort-Modus läuft das
// dauerhaft weiter, erkannt wird aber nur, was nach Sprache klingt.
const SPEECH_DB = -50;          // mindestens so laut = Sprache (bei Grundrauschen höher, siehe Meter.speechLevel)
function setupServerRecognition() {
  if (!window.MediaRecorder || !navigator.mediaDevices?.getUserMedia) {
    $("sys-mic").textContent = "nicht unterstützt";
    return;
  }
  $("sys-mic").textContent = "bereit (lokal)";
  let recorder = null;
  let stopRequested = false;
  let discarded = false;
  let voiceAt = 0;

  const onEnd = () => {
    state.recognizing = false;
    $("btn-mic").classList.remove("active");
    if (orb.dataset.state === "listening") setOrb("idle");
    if ($("opt-wake").checked && !stopRequested) setTimeout(startListening, 300);
  };

  recognition = {
    // redest du gerade? (dann nicht verwerfen)
    get talking() { return recorder?.state === "recording" && Date.now() - voiceAt < 600; },
    async start() {
      await Meter.start();
      if (!Meter.stream || state.recognizing) return;
      state.recognizing = true;
      stopRequested = false;
      discarded = false;
      $("btn-mic").classList.add("active");
      if (listensFreely()) setOrb("listening");
      const chunks = [];
      recorder = new MediaRecorder(Meter.stream);
      recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      let spoke = false, lastVoice = Date.now();
      const started = Date.now();
      recorder.onstop = async () => {
        const stoppedAt = Date.now();
        clearInterval(watch);
        if (!spoke || stopRequested || discarded) {
          if (!spoke && !stopRequested && !discarded && !$("opt-wake").checked) {
            toast("Nichts gehört – ist das richtige Mikrofon gewählt und laut genug?");
            hudLog("info", "Mikrofon: 8 s nichts gehört (Pegel unter -50 dB)");
          }
          return onEnd();
        }
        // Im Aktivierungswort-Modus still prüfen: Sonst weckt jedes Geräusch den Kern, und die
        // Anzeige springt ständig zwischen „schläft“, „erkennt Sprache“ und „bereit“
        if (listensFreely()) setOrb("thinking", "erkennt Sprache");
        try {
          const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
          const res = await fetch("/api/stt", { method: "POST", body: blob,
            headers: { "X-Astra-Token": wsToken, "Content-Type": blob.type } });
          const data = await res.json();
          if (!res.ok) { toast(data.detail || "Spracherkennung fehlgeschlagen."); stopRequested = true; }
          else if (data.text) {
            $("transcript").textContent = data.text;
            handleUtterance(data.text, started, stoppedAt - started);
          } else if (!$("opt-wake").checked) toast("Nicht verstanden – bitte noch einmal.");
        } catch { toast("Spracherkennung nicht erreichbar."); }
        if (orb.dataset.state === "thinking" && !state.busy) setOrb("idle");
        onEnd();
      };
      const watch = setInterval(() => {
        const now = Date.now();
        if (Meter.rms > Meter.speechLevel()) { spoke = true; lastVoice = voiceAt = now; }
        const silentFor = now - lastVoice;
        if ((spoke && silentFor > state.pauseMs) || now - started > 30000
            || (!spoke && !$("opt-wake").checked && now - started > 8000)
            || (!spoke && $("opt-wake").checked && now - started > 15000)) {
          if (recorder.state !== "inactive") recorder.stop();
        }
      }, 100);
      recorder.start(250);
    },
    // laufende Aufnahme wegwerfen (ASTRA spricht gerade selbst); danach geht es normal weiter
    discard() {
      if (!recorder || recorder.state === "inactive") return;
      discarded = true;
      recorder.stop();
    },
    stop() {
      stopRequested = true;
      if (recorder && recorder.state !== "inactive") recorder.stop();
    },
  };
}

function startListening() {
  if (!recognition || state.recognizing || Meter.muted) return;
  Meter.start();
  if (Tts.speaking) { setTimeout(startListening, 400); return; }
  try { recognition.start(); } catch { /* läuft schon */ }
}

/* ------------------------------------------------------------ Mikrofon-Pegel */
const Meter = {
  muted: false,
  stream: null,
  peak: -90,
  rms: -90,
  noise: -60,

  /* Ab welchem Pegel es als Sprache zählt: 10 dB über dem Grundrauschen, mindestens -50 dB.
     Sonst endet eine Aufnahme bei lauter Umgebung nie (immer 30 s) und sammelt alles ein. */
  speechLevel() { return Math.max(SPEECH_DB, this.noise + 10); },

  async start() {
    if (this.stream || !navigator.mediaDevices?.getUserMedia) return;
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        // Echo-Unterdrückung: ASTRA soll sich beim Sprechen möglichst nicht selbst hören
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    } catch { return; }
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    const source = this.source = ctx.createMediaStreamSource(this.stream);
    source.connect(analyser);
    if (ctx.state === "suspended") {                     // manche Browser warten auf den ersten Klick
      ["pointerdown", "keydown"].forEach((ev) => document.addEventListener(ev, () => ctx.resume(), { once: true }));
    }
    Barge.attach(ctx, source);
    const buf = new Float32Array(analyser.fftSize);
    const loop = () => {
      analyser.getFloatTimeDomainData(buf);
      let sum = 0, max = 0;
      for (const v of buf) { sum += v * v; max = Math.max(max, Math.abs(v)); }
      const rms = this.muted ? -90 : Math.max(-90, 20 * Math.log10(Math.sqrt(sum / buf.length) || 1e-9));
      const pk = this.muted ? -90 : Math.max(-90, 20 * Math.log10(max || 1e-9));
      this.peak = Math.max(pk, this.peak - 0.6);          // Spitzenwert fällt langsam ab
      this.rms = rms;
      // Grundrauschen (Lüfter, Fernseher …) mitlernen: sinkt schnell, steigt langsam
      this.noise = rms < this.noise ? this.noise + (rms - this.noise) * 0.05 : Math.min(-30, this.noise + (rms - this.noise) * 0.0003);
      $("lvl").textContent = rms.toFixed(1);
      $("pk").textContent = this.peak.toFixed(1);
      $("meter-fill").style.width = `${Math.min(100, Math.max(0, (rms + 70) / 60 * 100))}%`;
      requestAnimationFrame(loop);
    };
    loop();
  },

  toggleMute() {
    this.muted = !this.muted;
    $("btn-mute").classList.toggle("active", this.muted);
    $("btn-mute").textContent = this.muted ? "Stumm" : "Mute";
    this.stream?.getAudioTracks().forEach((t) => (t.enabled = !this.muted));
    $("sys-mic").textContent = this.muted ? "stumm" : "bereit";
    if (this.muted) { Barge.abort(); recognition?.stop(); }
    else if ($("opt-wake").checked) startListening();
  },
};

/* ------------------------------------------------------------ Recherche-Dashboard */
const Research = {
  id: null,
  start: 0,
  timer: null,
  blocks: 0,
  ORDER: ["video", "bild", "zahl", "diagramm", "text"],

  /* Orb sanft in die Ecke bzw. zurück in die Mitte bewegen (FLIP-Animation) */
  moveOrb(change) {
    const a = orb.getBoundingClientRect();
    change();
    const b = orb.getBoundingClientRect();
    if (!a.width || !b.width) return;
    orb.style.transformOrigin = "0 0";
    orb.animate([
      { transform: `translate(${a.left - b.left}px, ${a.top - b.top}px) scale(${a.width / b.width})` },
      { transform: "none" },
    ], { duration: 800, easing: "cubic-bezier(.2,.8,.2,1)" });
  },

  enter() {
    if (Holo.isOpen()) Holo.close();
    if (Geo.isOpen()) Geo.close();   // Karte und Recherche teilen sich den Bildschirm nicht
    if (!document.body.classList.contains("research")) this.moveOrb(() => document.body.classList.add("research"));
    document.body.classList.remove("clear");
    $("tb-clear").classList.remove("active");
    $("board").hidden = false;
    $("tb-tidy").disabled = false;
    $("tb-clear").disabled = false;
  },

  isOpen() {
    return !$("board").hidden && document.body.classList.contains("research");
  },

  /* Recherche-Ansicht schließen: Dashboard weg, ASTRA wieder in der Mitte.
     Die Recherche bleibt im Verlauf (und läuft weiter, falls sie noch nicht fertig ist). */
  close() {
    this.unzoom();                       // vergrößerte Karte nicht offen stehen lassen
    if ($("board").hidden && !document.body.classList.contains("research")) return false;
    this.moveOrb(() => document.body.classList.remove("research", "clear"));
    $("board").hidden = true;
    $("rcard").hidden = true;
    $("tb-clear").classList.remove("active");
    $("tb-tidy").disabled = true;
    $("tb-clear").disabled = true;
    return true;
  },

  /* zuletzt angezeigte Recherche wieder einblenden */
  reopen() {
    if (!$("board-grid").children.length) return false;
    this.enter();
    $("rcard").hidden = false;
    requestAnimationFrame(() => this.refit());
    return true;
  },

  /* Sprachbefehl ausführen; false = nicht zuständig (dann geht der Satz normal weiter) */
  command({ action, dash }) {
    if (action === "close") {
      if (this.close()) { addMsg("system", "Recherche geschlossen"); speak("Okay."); return true; }
      if (dash) return false;            // „versteck das Dashboard“ ohne Recherche -> HUD-Befehl
      addMsg("system", "Es ist gerade keine Recherche offen.");
      speak("Es ist gerade keine Recherche offen.");
      return true;
    }
    if (this.isOpen()) return !dash;     // schon offen
    if (this.reopen()) { addMsg("system", "Recherche eingeblendet"); speak("Hier ist sie wieder."); return true; }
    if (dash) return false;
    addMsg("system", "Keine Recherche zum Anzeigen – frühere findest du unter „Verlauf“.");
    speak("Ich habe gerade keine Recherche zum Anzeigen. Frühere findest du im Verlauf.");
    return true;
  },

  toggleClear() {
    const clear = !document.body.classList.contains("clear");
    this.moveOrb(() => {
      document.body.classList.toggle("clear", clear);
      document.body.classList.toggle("research", !clear);
      if (!clear) requestAnimationFrame(() => this.refit());
    });
    $("tb-clear").classList.toggle("active", clear);
  },

  reset(title, keepOld = false) {
    // Neue Recherche über einem alten Dashboard: das alte abdunkeln, bis der erste
    // neue Block kommt, dann ersetzen.
    this.clearOnFirst = keepOld && $("board-grid").children.length > 0;
    if (this.clearOnFirst) $("board").classList.add("dim");
    else { $("board-grid").innerHTML = ""; $("board").classList.remove("dim"); }
    this.blocks = 0;
    const card = $("rcard");
    card.hidden = false;
    card.classList.remove("dock", "done");
    $("rc-state").textContent = "AKTIV";
    $("rc-title").textContent = title;
    $("rc-status").textContent = "Starte Recherche-Agent";
    $("rc-blocks").textContent = "0";
    $("rc-sources").textContent = "0";
    $("rc-hex").textContent = "0x" + Math.floor(Math.random() * 0xffff).toString(16).toUpperCase().padStart(4, "0");
    this.bar(0, true);
  },

  bar(progress, scanning) {
    const box = $("rc-bar");
    if (!box.children.length) for (let i = 0; i < 24; i++) box.appendChild(document.createElement("i"));
    const on = Math.round(progress * 24);
    [...box.children].forEach((seg, i) => {
      seg.className = i < on ? "on" : (scanning && i < on + 4 ? "scan" : "");
      seg.style.animationDelay = `${(i - on) * 0.12}s`;
    });
  },

  tick() {
    const s = Math.floor((Date.now() - this.start) / 1000);
    $("rc-time").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  },

  handle(msg) {
    if (msg.type === "research_start") {
      Sleep.activity();
      if (this.id !== msg.id) {
        this.id = msg.id;
        this.start = Date.now();
        clearInterval(this.timer);
        this.timer = setInterval(() => this.tick(), 1000);
        this.reset(msg.titel, true);
        this.enter();
        addMsg("system", msg.art === "brain" ? `🧠 Aus dem Brain: ${msg.thema}`
          : msg.art === "nextcloud" ? `☁️ Nextcloud-Suche: ${msg.thema}`
          : msg.art === "briefing" ? `📋 ${msg.thema}` : `🔎 Recherche gestartet: ${msg.thema}`);
      } else {
        $("rc-title").textContent = msg.titel;
      }
    } else if (msg.type === "research_status" && msg.id === this.id) {
      $("rc-status").textContent = msg.text;
      $("rc-blocks").textContent = msg.bloecke;
      $("rc-sources").textContent = msg.quellen;
      this.bar(msg.fortschritt, true);
    } else if (msg.type === "research_block" && msg.id === this.id) {
      if (this.clearOnFirst) {
        this.clearOnFirst = false;
        $("board-grid").innerHTML = "";
        $("board").classList.remove("dim");
      }
      this.addTile(msg.block);
      $("rc-blocks").textContent = ++this.blocks;
      $("rc-added").textContent = `ZULETZT: ${msg.block.titel || msg.block.art}`.toUpperCase();
      $("rcard").classList.add("dock");
    } else if (msg.type === "research_done" && msg.id === this.id) {
      clearInterval(this.timer);
      this.tick();
      this.bar(1, false);
      $("rcard").classList.add("dock", "done");
      $("rc-state").textContent = msg.status === "abgebrochen" ? "ABGEBROCHEN" : "FERTIG";
      $("rc-sources").textContent = msg.quellen;
      if (msg.fazit) {
        Sleep.activity();
        addMsg("astra", msg.fazit);
        Sub.say(msg.fazit);
        speak(msg.fazit);
      }
    } else if (msg.type === "research_error" && msg.id === this.id) {
      hudLog("warn", "Recherche-Fehler angezeigt: " + msg.text);
      clearInterval(this.timer);
      $("board").classList.remove("dim");
      $("rc-state").textContent = "FEHLER";
      $("rc-status").textContent = msg.text;
      this.bar(0, false);
      addMsg("astra error", msg.text);
      // Den Grund mit vorlesen (erster Satz nach „Recherche fehlgeschlagen:“)
      const why = (msg.text || "").replace(/^Recherche fehlgeschlagen:\s*/i, "").split(/(?<=[.!?])\s/)[0];
      speak("Die Recherche ist leider fehlgeschlagen." + (why ? " " + why : ""));
    }
  },

  /* ---------- Kacheln */
  el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  },

  safeUrl(url) {
    try { const u = new URL(url); return ["http:", "https:"].includes(u.protocol) ? u.href : null; } catch { return null; }
  },

  footer(block, index) {
    const foot = this.el("footer");
    const src = this.el("span", "src");
    (block.quellen || []).slice(0, 2).forEach((q) => {
      const href = this.safeUrl(q.url);
      if (!href) return;
      const a = this.el("a", null, (q.titel || new URL(href).hostname).replace(/^www\./, ""));
      a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer";
      src.appendChild(a);
    });
    foot.append(src, this.el("span", "hex", `0x${(0x400 + index * 0x2f).toString(16).toUpperCase()} · ${String(index).padStart(2, "0")}.${index % 9}`));
    return foot;
  },

  /* Diagramm-Box; gezeichnet wird in drawChart in echter Pixelgröße (scharfe, unverzerrte Schrift) */
  chart(block) {
    const box = this.el("div", "chart");
    box._block = block;
    return box;
  },

  drawChart(box) {
    const block = box._block;
    const W = Math.round(box.clientWidth), H = Math.round(box.clientHeight);
    if (!block || W < 40 || H < 40) return;
    if (box._size === `${W}x${H}`) return;
    const first = !box._size;
    box._size = `${W}x${H}`;
    const NS = "http://www.w3.org/2000/svg";
    const top = 22, bottom = 30;
    const vals = block.werte, max = Math.max(...vals.map(Math.abs), 1e-9);
    const n = vals.length, slot = W / n, bw = Math.min(90, slot * 0.62);
    const chars = Math.max(6, Math.floor(slot / 7.5));
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.setAttribute("width", W); svg.setAttribute("height", H);
    const mk = (tag, attrs, text) => {
      const e = document.createElementNS(NS, tag);
      Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, v));
      if (text != null) e.textContent = text;
      svg.appendChild(e);
      return e;
    };
    mk("line", { x1: 0, x2: W, y1: H - bottom, y2: H - bottom, class: "axis" });
    vals.forEach((v, i) => {
      const h = Math.max(1, (Math.abs(v) / max) * (H - top - bottom));
      const x = i * slot + (slot - bw) / 2, y = H - bottom - h;
      const bar = mk("rect", { x, y, width: bw, height: h, class: "bar" });
      if (first) bar.animate([{ height: 0, y: H - bottom }, { height: h, y }], { duration: 700, delay: 80 * i, easing: "ease-out" });
      const label = v.toLocaleString("de-DE", { maximumFractionDigits: 1 });
      mk("text", { x: x + bw / 2, y: y - 6, "text-anchor": "middle", class: "val" }, label);
      const name = block.labels[i].length > chars ? block.labels[i].slice(0, chars - 1) + "…" : block.labels[i];
      mk("text", { x: x + bw / 2, y: H - 9, "text-anchor": "middle" }, name).appendChild(
        Object.assign(document.createElementNS(NS, "title"), { textContent: block.labels[i] }));
    });
    box.replaceChildren(svg);
  },

  addTile(block, animate = true) {
    const index = $("board-grid").children.length + 1;
    const tile = this.el("article", `tile t-${block.art}`);
    tile.dataset.art = block.art;
    tile.dataset.seed = `${block.art}|${block.titel || ""}|${block.url || block.video_id || ""}`;
    if (!animate) tile.style.animation = "none";

    if (block.art === "bild" || block.art === "video") {
      if (block.art === "bild") {
        const src = this.safeUrl(block.url);
        if (!src) return;
        const img = this.el("img");
        img.src = src; img.alt = block.titel || ""; img.loading = "lazy"; img.referrerPolicy = "no-referrer";
        img.onerror = () => tile.remove();
        tile.appendChild(img);
      } else {
        if (!/^[\w-]{11}$/.test(block.video_id || "")) return;
        const f = this.el("iframe");
        f.src = `https://www.youtube-nocookie.com/embed/${block.video_id}?autoplay=1&mute=1&loop=1&playlist=${block.video_id}&controls=0&modestbranding=1`;
        f.allow = "autoplay; encrypted-media; picture-in-picture";
        f.title = block.titel || "Video";
        tile.appendChild(f);
      }
      const cap = this.el("div", "media-cap");
      cap.append(this.el("span", null, `${block.art === "video" ? "VIDEO" : "BILD"} // ${block.titel || ""}`), this.el("span", null, block.text || ""));
      tile.appendChild(cap);
    } else {
      const head = this.el("header");
      const lbl = this.el("span", "lbl", `${{ text: "TEXT", zahl: "FAKT", diagramm: "DIAGRAMM" }[block.art]} // `);
      lbl.appendChild(this.el("b", null, block.label || "INFO"));
      head.append(lbl, this.el("span", null, block.art === "diagramm" && block.einheit ? block.einheit : ""));
      tile.appendChild(head);
      if (block.art === "zahl") tile.appendChild(this.el("div", "big", block.wert));
      tile.appendChild(this.breakable(this.el("h4"), block.titel));
      if (block.art === "diagramm") tile.appendChild(this.chart(block));
      if (block.text) tile.appendChild(this.textBody(block.text));
      tile.appendChild(this.footer(block, index));
    }
    tile._block = block;
    tile.title = "Klicken zum Vergrößern";
    tile.addEventListener("click", (e) => {
      if (e.target.closest("a")) return;            // Quellen-Links normal öffnen
      this.zoom(block, index);
    });
    $("board-grid").appendChild(tile);
    this.fit(tile);
    // Eine breite Karte kann die anderen schmaler machen – danach alle noch einmal anpassen
    cancelAnimationFrame(this._refit);
    this._refit = requestAnimationFrame(() => this.refit());
    if (animate) $("board").scrollTo({ top: $("board").scrollHeight, behavior: "smooth" });
  },

  /* Karte groß in der Mitte zeigen – ganzer Text, großes Diagramm/Bild.
     Schließen: Klick daneben, ✕, Escape oder nochmal klicken. */
  zoom(block, index) {
    this.unzoom();
    const back = this.el("div", "tile-zoom");
    back.id = "tile-zoom";
    const grid = $("board-grid");
    // Karte mit derselben Darstellung bauen, aber außerhalb des Rasters
    const before = grid.children.length;
    // Vergrößert den GANZEN Text zeigen (Brain-Karten haben im Dashboard nur einen Auszug)
    this.addTile(block.volltext ? { ...block, text: block.volltext } : block, false);
    const big = grid.children.length > before ? grid.lastElementChild : null;
    if (!big) return;
    big.removeAttribute("title");
    big.style.cssText = "";
    big.classList.add("zoomed");
    const close = this.el("button", "zoom-close", "✕");
    close.title = "Schließen (Esc)";
    close.onclick = (e) => { e.stopPropagation(); this.unzoom(); };
    big.appendChild(close);
    big.addEventListener("click", (e) => {
      if (!e.target.closest("a, iframe")) { e.stopImmediatePropagation(); this.unzoom(); }
    }, true);
    back.appendChild(big);
    back.addEventListener("click", (e) => { if (e.target === back) this.unzoom(); });
    document.body.appendChild(back);
    this._zoomed = { block, index };
    this.fitZoom(big);
    const chart = big.querySelector(".chart");
    if (chart) requestAnimationFrame(() => { chart._size = ""; this.drawChart(chart); });
    Sleep.activity();
  },

  /* Vergrößerte Karte ohne Scrollen: Passt der Text nicht auf den Bildschirm, wird die
     Karte fast bildschirmfüllend und der Text läuft in Spalten nebeneinander (wie in einer
     Zeitung). Reicht das noch nicht, wird die Schrift schrittweise etwas kleiner. */
  fitZoom(big) {
    const p = big.querySelector("p");
    if (!p) return;
    // Natürliche Höhe messen (ohne Höhenbegrenzung) und mit dem Bildschirm vergleichen
    big.style.maxHeight = "none";
    big.style.overflow = "visible";
    const natural = big.offsetHeight;
    big.style.maxHeight = big.style.overflow = "";
    if (natural <= innerHeight * 0.9) return;                           // passt schon
    big.classList.add("spalten");
    const over = () => p.scrollWidth > p.clientWidth + 2 || p.scrollHeight > p.clientHeight + 2;
    for (let size = 18; over() && size > 12; size -= 1) p.style.fontSize = `${size - 1}px`;
    if (over()) p.style.overflowY = "auto";                             // extrem lang: notfalls scrollen
  },

  unzoom() {
    $("tile-zoom")?.remove();
    this._zoomed = null;
  },

  refitZoom() {
    if (this._zoomed) this.zoom(this._zoomed.block, this._zoomed.index);
  },

  /* Text einfügen, der nach „/“ und „_“ umbrechen darf (lange Pfade und Dateinamen) */
  breakable(el, text) {
    String(text ?? "").split(/(?<=[/_])/).forEach((part, i) => el.append(...(i ? [this.el("wbr"), part] : [part])));
    return el;
  },

  /* Text mit Absätzen; Zusatzzeilen (Verknüpfungen usw.) etwas dezenter */
  textBody(text) {
    const p = this.el("p");
    const extra = /^(Verknüpft mit:|Gefunden über:|\(noch nicht von dir bestätigt\))/;
    String(text).split("\n").forEach((line, i) => {
      if (extra.test(line)) p.appendChild(this.breakable(this.el("span", "more"), line));
      else this.breakable(p, i ? "\n" + line : line);
    });
    return p;
  },

  /* Karte so hoch machen, dass der Text ganz hineinpasst (statt zu scrollen) */
  fit(tile) {
    if ($("board-grid").classList.contains("frei")) return this.fitFree(tile);
    tile.style.height = tile.style.marginTop = tile.style.translate = tile.style.gridColumn = tile.style.gridRow = "";
    const chart = tile.querySelector(".chart");
    if (chart && tile.offsetParent) this.drawChart(chart);
    const p = tile.querySelector("p");
    if (chart && p && tile.offsetParent) {            // langer Text unter dem Diagramm: Karte wächst mit
      for (let rows = 3; rows < 12 && chart.clientHeight < 170;) tile.style.gridRow = `span ${++rows}`;
      this.drawChart(chart);
    }
    if (!p || !tile.offsetParent || !/^(text|zahl)$/.test(tile.dataset.art)) return;
    let rows = 2;
    tile.style.gridRow = "span 2";
    while (rows < 40 && p.scrollHeight > p.clientHeight + 2) {
      rows += 1;
      tile.style.gridRow = `span ${rows}`;
    }
  },

  /* Zufallszahlen, die für dieselbe Karte immer gleich sind (Layout springt nicht) */
  rand(tile) {
    let h = 2166136261;
    for (const ch of (tile.dataset.seed || tile.textContent.slice(0, 80))) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
    return () => {
      h = Math.imul(h ^ (h >>> 15), 2246822507);
      h = Math.imul(h ^ (h >>> 13), 3266489909);
      return ((h ^= h >>> 16) >>> 0) / 4294967296;
    };
  },

  /* Freies Layout: Breite je nach Art und Textmenge, Höhe passend zum Inhalt,
     dazu ein kleiner, zufälliger Versatz – Karten überlappen sich aber nie. */
  fitFree(tile) {
    if (!tile.offsetParent) return;
    const grid = $("board-grid");
    const cols = getComputedStyle(grid).gridTemplateColumns.split(" ").length || 1;
    if (grid.classList.contains("mosaik")) return this.fitMosaic();
    const r = this.rand(tile);
    const art = tile.dataset.art;
    const textLen = (tile.querySelector("p")?.textContent || "").length;
    // Feines Raster (Spalten ≈ 42 px + 16 px Abstand): 4 Spalten ≈ 216 px, 6 ≈ 332 px, 8 ≈ 448 px.
    // Durch die feinen Schritte bleibt rechts kaum Platz ungenutzt.
    let c;
    const x = r();
    if (art === "zahl") c = x < 0.5 ? 4 : 5;
    else if (art === "text") c = textLen > 380 ? (x < 0.5 ? 6 : 7) : x < 0.3 ? 6 : x < 0.65 ? 5 : 4;
    else c = x < 0.55 ? 6 : 8;                        // Diagramme, Bilder, Videos größer
    c = Math.max(1, Math.min(c, cols));
    tile.style.gridColumn = `span ${c}`;
    const top = Math.round(r() * 28);
    tile.style.marginTop = `${top}px`;
    tile.style.translate = `${Math.round((r() - 0.5) * 10)}px 0`;

    let h;
    if (art === "text" || art === "zahl") {
      const p = tile.querySelector("p");
      tile.style.height = "auto";
      if (p) { p.style.flex = "none"; p.style.overflow = "visible"; }
      h = tile.offsetHeight;
      if (p) { p.style.flex = ""; p.style.overflow = ""; }
      // Keine Obergrenze: Der Text ist schon gekürzt und soll ohne Scrollen ganz zu sehen sein
      h = Math.max(art === "zahl" ? 170 : 150, h + 2 + Math.round(r() * 46));
    } else {
      // Grafiken: Höhe passend zur Breite (etwa 3:2 bis 4:3), Diagramme etwas höher
      const w = tile.offsetWidth;
      h = Math.round(w * (art === "diagramm" ? 0.72 : 0.6) + r() * 50);
      h = Math.max(art === "diagramm" ? 250 : 200, Math.min(h, 460));
      if (art === "diagramm") h += Math.max(0, (tile.querySelector("p")?.offsetHeight || 0) - 60);
    }
    tile.style.height = `${h}px`;
    tile.style.gridRow = `span ${Math.ceil((h + top + 18) / 8)}`;
    const chart = tile.querySelector(".chart");
    if (chart) this.drawChart(chart);
  },

  /* Mosaik (web.dashboard_layout: "mosaik"): Kacheln in vielen verschiedenen Größen, bündig
     wie ein Kontrollraum-Bildschirm. Die Kacheln werden zu Reihen gruppiert, jede Reihe füllt
     genau die ganze Breite; alle Kacheln einer Reihe sind gleich hoch (keine Lücken).
     Breite: Wunschanteil je nach Art und Textmenge, danach auf die Reihe hochgerechnet. */
  fitMosaic() {
    cancelAnimationFrame(this._mosaicFrame);
    this._mosaicFrame = requestAnimationFrame(() => this.layoutMosaic());
  },

  mosaicShare(tile) {
    const r = this.rand(tile);
    const art = tile.dataset.art;
    const textLen = (tile.querySelector("p")?.textContent || "").length;
    const x = r();
    if (art === "video") return x < 0.5 ? 0.42 : 0.36;
    if (art === "bild") return x < 0.4 ? 0.3 : x < 0.75 ? 0.24 : 0.2;
    if (art === "diagramm") return x < 0.45 ? 0.32 : 0.25;
    if (art === "zahl") return x < 0.5 ? 0.15 : 0.19;
    return textLen > 600 ? 0.32 : textLen > 300 ? (x < 0.5 ? 0.26 : 0.22) : (x < 0.5 ? 0.2 : 0.16);
  },

  layoutMosaic() {
    const grid = $("board-grid");
    if (!grid.classList.contains("mosaik") || !grid.offsetParent) return;
    const cols = getComputedStyle(grid).gridTemplateColumns.split(" ").length || 1;
    const tiles = [...grid.children];
    // 1) Reihen bilden: so viele Kacheln, bis die Wunschbreiten etwa die ganze Breite ergeben
    const rows = [];
    let row = [], sum = 0;
    for (const tile of tiles) {
      const share = this.mosaicShare(tile);
      if (row.length && sum + share > 1.12) { rows.push(row); row = []; sum = 0; }
      row.push({ tile, share });
      sum += share;
    }
    if (row.length) rows.push(row);
    // 2) Spalten verteilen (Summe = alle Spalten), dann Höhe der Reihe messen
    const unit = 8, gap = 10;
    rows.forEach((r, ri) => {
      const total = r.reduce((a, x) => a + x.share, 0);
      // Letzte Reihe mit wenigen Kacheln nicht auf die ganze Breite aufblasen
      const last = ri === rows.length - 1 && total < 0.8;
      const scale = last ? Math.max(total, 0.75) : total;
      let used = 0;
      r.forEach((x, i) => {
        const c = i === r.length - 1 && !last ? cols - used : Math.max(2, Math.round(cols * x.share / scale));
        used += c;
        x.tile.style.gridColumn = `span ${Math.max(1, c)}`;
        x.tile.style.marginTop = x.tile.style.translate = "";
      });
      let need = 0;
      for (const { tile } of r) {
        const art = tile.dataset.art;
        let h;
        if (art === "text" || art === "zahl") {
          const p = tile.querySelector("p");
          tile.style.height = "auto";
          if (p) { p.style.flex = "none"; p.style.overflow = "visible"; }
          h = tile.offsetHeight + 2;
          if (p) { p.style.flex = ""; p.style.overflow = ""; }
          h = Math.max(art === "zahl" ? 150 : 130, h);
        } else {
          const ratio = art === "video" ? 0.5625 : art === "diagramm" ? 0.62 : 0.66;
          h = Math.min(400, Math.max(art === "diagramm" ? 230 : 180, Math.round(tile.offsetWidth * ratio)));
          if (art === "diagramm") h += Math.max(0, (tile.querySelector("p")?.offsetHeight || 0) - 50);
        }
        need = Math.max(need, h);
      }
      const span = Math.ceil((need + gap) / unit);
      for (const { tile } of r) {
        tile.style.height = `${span * unit - gap}px`;   // alle gleich hoch -> bündige Kanten
        tile.style.gridRow = `span ${span}`;
        const chart = tile.querySelector(".chart");
        if (chart) this.drawChart(chart);
      }
    });
  },

  refit() {
    [...$("board-grid").children].forEach((t) => this.fit(t));
  },

  tidy() {
    const grid = $("board-grid");
    [...grid.children]
      .sort((a, b) => this.ORDER.indexOf(a.dataset.art) - this.ORDER.indexOf(b.dataset.art))
      .forEach((t, i) => {
        t.style.animation = "none"; void t.offsetWidth;
        t.style.animation = `tile-in .6s cubic-bezier(.2,.8,.2,1) ${i * 0.03}s both`;
        grid.appendChild(t);
      });
    requestAnimationFrame(() => this.refit());
    $("board").scrollTo({ top: 0, behavior: "smooth" });
  },

  /* gespeicherte oder laufende Recherche komplett anzeigen */
  show(data, running = false) {
    this.id = data.id;
    this.reset(data.titel || data.thema);
    this.enter();
    (data.bloecke || []).forEach((b) => this.addTile(b, false));
    this.blocks = (data.bloecke || []).length;
    $("rc-blocks").textContent = this.blocks;
    $("rc-sources").textContent = (data.quellen || []).length;
    if (this.blocks) $("rcard").classList.add("dock");
    clearInterval(this.timer);
    if (running) {
      this.start = (data.start || Date.now() / 1000) * 1000;
      this.timer = setInterval(() => this.tick(), 1000);
    } else {
      $("rcard").classList.add("done");
      $("rc-state").textContent = data.datum || "GESPEICHERT";
      $("rc-time").textContent = "";
      this.bar(1, false);
    }
    $("board").scrollTo({ top: 0 });
  },

  async toggleHistory() {
    const pop = $("history");
    if (!pop.hidden) { pop.hidden = true; return; }
    const list = $("history-list");
    list.innerHTML = "";
    let items = [];
    try { items = await (await fetch("/api/research")).json(); } catch { /* leer */ }
    if (!items.length) list.appendChild(this.el("div", "msg system", "Noch keine Recherchen gespeichert."));
    items.forEach((it) => {
      const b = this.el("button", "history-item", it.titel || it.thema);
      b.appendChild(this.el("small", null, `${it.datum || ""} · ${it.bloecke} Blöcke · ${it.thema}`));
      b.onclick = async () => {
        pop.hidden = true;
        try { this.show(await (await fetch(`/api/research/${encodeURIComponent(it.id)}`)).json()); } catch { toast("Konnte Recherche nicht laden."); }
      };
      list.appendChild(b);
    });
    pop.hidden = false;
  },

  async restore() {
    try {
      const cur = await (await fetch("/api/research/current")).json();
      if (cur && cur.laeuft) this.show(cur, true);
    } catch { /* egal */ }
  },
};

/* ------------------------------------------------------------ HUD-Kern laden */
async function loadOrb() {
  try {
    const svg = await (await fetch("/static/orb.svg")).text();
    splitOrb(svg);
  } catch { /* ohne Kern geht es auch */ }
}

/* Den HUD-Kern in einzelne Ebenen zerlegen. Jede Ebene ist ein eigenes SVG
   (gleiche Größe, gleiche defs) und kann so im Schlafmodus in 3D auseinander-
   fliegen. Wach liegen alle Ebenen deckungsgleich übereinander. */
const ORB_DEPTH = {          // Abstand entlang der Achse im Schlafmodus (Anteil der Orb-Breite)
  "spin-b": -0.4, "spin-a": -0.24, frame: -0.12, halo: 0, "core-ring": 0,
  "spin-c": 0.2, "spin-d": 0.36, crosshair: 0.36, disc: 0, word: 0,
};

function splitOrb(svgText) {
  const doc = new DOMParser().parseFromString(svgText, "image/svg+xml");
  const root = doc.documentElement;
  const defs = root.querySelector("defs");
  const emblem = root.querySelector(".astra-emblem");
  const stage = document.createElement("div");
  stage.className = "orb-stage";
  let i = 0;
  for (const part of Array.from(emblem.children)) {
    const cls = part.getAttribute("class") || (part.getAttribute("fill")?.includes("disc") ? "disc" : "part");
    const layer = document.createElement("div");
    layer.className = `orb-layer layer-${cls}`;
    layer.style.setProperty("--z", ORB_DEPTH[cls] ?? 0);
    layer.style.setProperty("--i", i++);
    const svg = root.cloneNode(false);
    if (defs) svg.appendChild(defs.cloneNode(true));
    const g = doc.createElementNS("http://www.w3.org/2000/svg", "g");
    g.setAttribute("class", "astra-emblem");
    g.appendChild(part.cloneNode(true));
    svg.appendChild(g);
    layer.innerHTML = new XMLSerializer().serializeToString(svg);
    stage.appendChild(layer);
  }
  const axis = document.createElement("div");
  axis.className = "orb-axis";
  orb.appendChild(axis);
  orb.appendChild(stage);
}

/* ------------------------------------------------------------ Schlafmodus
   ASTRA "schläft", wenn sie auf das Aktivierungswort wartet oder eine Weile
   nichts passiert ist. Dann spaltet sich der Kern auf. Wird sie geweckt
   (Aktivierungswort, Klick, Nachricht), baut er sich wieder zusammen. */
const Sleep = {
  asleep: false,
  lastActivity: Date.now(),
  afterMs: 120000,

  activity() {
    this.lastActivity = Date.now();
    if (this.asleep) this.wake();
  },
  sleep() {
    if (this.asleep) return;
    this.asleep = true;
    orb.classList.remove("waking");
    orb.classList.add("asleep");
    document.body.classList.add("sleeping");
    $("state-label").textContent = "schläft";
  },
  wake() {
    if (!this.asleep) return;
    this.asleep = false;
    orb.classList.remove("asleep");
    document.body.classList.remove("sleeping");
    orb.classList.add("waking");
    clearTimeout(this._t);
    this._t = setTimeout(() => orb.classList.remove("waking"), 2600);
    if (orb.dataset.state === "idle") setOrb("idle");
  },
  shouldSleep() {
    if (orb.dataset.state !== "idle" || Tts.speaking || Confirm.pending || Translate.active) return false;
    // Wach bleiben, solange eine Antwort als Untertitel zu lesen ist
    if (View.minimal && $("subtitle").classList.contains("show")) return false;
    if ($("opt-wake")?.checked && Date.now() > state.followUpUntil + 1500) return true;
    return this.afterMs > 0 && Date.now() - this.lastActivity > this.afterMs;
  },
  tick() {
    if (!this.asleep && this.shouldSleep()) this.sleep();
  },
};
window.__sleep = (on) => (on === "wake" ? Sleep.activity() : Sleep.sleep());

/* ------------------------------------------------------------ Minimal-Ansicht
   Nur der ASTRA-Kern ist zu sehen (web.ansicht: "minimal" in config.yaml).
   „Hey Astra, zeig das HUD“, Taste H, Enter oder Doppelklick blenden alles ein;
   „Hey Astra, versteck das HUD“, Taste H oder der Knopf „Minimal“ wieder aus. */
const View = {
  minimal: false,
  set(minimal, announce = false) {
    this.minimal = !!minimal;
    document.body.classList.toggle("minimal", this.minimal);
    $("tb-minimal")?.classList.toggle("active", this.minimal);
    if (!this.minimal) { Sub.clear(); Sleep.activity(); }
    if (announce) {
      addMsg("system", this.minimal ? "Minimal-Ansicht" : "HUD eingeblendet");
      speak(this.minimal ? "Okay." : "Hier ist das HUD.");
    }
  },
  toggle() { this.set(!this.minimal); },
};

// Satz für die HUD-Befehle aufbereiten: Aktivierungswort am Anfang („Astra, …“,
// „Hey Astra …“) und Füllwörter weg. Nötig, weil das Aktivierungswort nur abgeschnitten
// wird, wenn ASTRA darauf gewartet hat – nicht im Nachfrage-Fenster nach einer Antwort.
function commandText(text) {
  let t = String(text || "");
  const m = t.match(wakeRegex());
  if (m && /^[\s,.!?]*((hey|hei|hallo|hi|ok|okay)[\s,]+)?$/i.test(t.slice(0, m.index))) {
    t = t.slice(m.index + m[0].length);
  }
  t = t.toLowerCase().replace(/[.,!?;:„“"']/g, " ").replace(/\s+/g, " ").trim();
  t = t.replace(/^(hey|hallo|ok|okay|so|und|jetzt|dann)( |$)/, "");
  t = t.replace(/^(kannst|könntest|koenntest|würdest|wuerdest) du( mir)? /, "");
  return t.replace(/\b(bitte|mal|jetzt|einfach)\b/g, " ").replace(/\s+/g, " ").trim();
}

// „Geh schlafen“, „Gute Nacht“, „Schlafmodus“ … – erledigt das HUD selbst, ohne KI.
function sleepCommand(text) {
  const t = commandText(text);
  if (!t || t.length > 50) return false;
  return [
    /^(geh|gehe|ab) (jetzt )?(ins bett|in den schlafmodus|schlafen|ruhen|pennen)( bitte)?$/,
    /^(schlaf|schlafe|schlaf ein|schlafe ein|leg dich schlafen|ruh dich aus)( gut| jetzt| bitte)*$/,
    /^(schlafen gehen|zeit zum schlafen|schlafenszeit)$/,
    /^(gute nacht|nacht|schlaf gut|schlafmodus( an| ein)?|ruhemodus( an| ein)?|ab ins bett)$/,
    /^(du kannst|kannst du) (jetzt )?(schlafen|schlafen gehen)$/,
    /^(geh|gehe) (in den )?(schlafmodus|ruhemodus|standby)$/,
  ].some((r) => r.test(t));
}

// Erkennt kurze Befehle zum Ein-/Ausblenden. Nur ganze Sätze, damit z. B.
// „zeig mir alles über Tesla“ ganz normal an ASTRA geht.
function hudCommand(text) {
  const t = commandText(text);
  if (!t || t.length > 60) return null;
  const obj = "(das |die |den )?(hud|oberfläche|oberflaeche|dashboard|protokoll|panels?|alles|menü|menue)";
  const tail = "( bitte| wieder)*";
  const show = [
    new RegExp(`^(bitte )?(zeig|zeige|öffne|oeffne) (mir )?(wieder )?${obj}${tail}$`),
    new RegExp(`^(bitte )?(mach|blende) ${obj} (wieder )?(an|auf|ein)${tail}$`),
    new RegExp(`^${obj} (an|anzeigen|einblenden|zeigen)${tail}$`),
  ];
  const hide = [
    new RegExp(`^(bitte )?(versteck|verstecke|schließ|schliess|schließe|schliesse|minimier|minimiere) ${obj}${tail}$`),
    new RegExp(`^(bitte )?(mach|blende) ${obj} (wieder )?(aus|zu|weg|ab)${tail}$`),
    new RegExp(`^${obj} (aus|weg|verstecken|ausblenden|schließen|schliessen)${tail}$`),
    /^(nur du|minimal|minimalmodus|minimale ansicht)( bitte)?$/,
  ];
  if (show.some((r) => r.test(t))) return "show";
  if (hide.some((r) => r.test(t))) return "hide";
  return null;
}

// Erkennt „schließ die Recherche“, „Recherche zu“, „zeig die Recherche wieder“ usw.
// Gibt {action: "close"|"open", dash: true, wenn nur „Dashboard“ gesagt wurde} zurück.
function researchCommand(text) {
  const whole = researchCommandOf(commandText(text));
  if (whole) return whole;
  // „Hast du es? Schließe die Recherche.“ – dann zählt der letzte Satz
  const parts = String(text || "").split(/(?<=[.!?])\s+/).filter((x) => x.trim());
  return parts.length > 1 ? researchCommandOf(commandText(parts[parts.length - 1])) : null;
}

function researchCommandOf(t) {
  if (!t || t.length > 70) return null;
  const obj = "(die |das |den |der )?(letzte |aktuelle )?(recherche( hud| ansicht| fenster)?|recherche-hud|recherchehud|recherchen|ergebnisse|ergebnis|brain ansicht|brain-ansicht|brainansicht|dashboard)";
  const tail = "( bitte| wieder| jetzt)*";
  const close = [
    new RegExp(`^(bitte )?(schließ|schliess|schließe|schliesse|beende|versteck|verstecke) ${obj}${tail}$`),
    new RegExp(`^(bitte )?(mach|blende) ${obj} (wieder )?(zu|aus|weg)${tail}$`),
    new RegExp(`^${obj} (zu|weg|aus|schließen|schliessen|beenden|ausblenden|verstecken)${tail}$`),
    new RegExp(`^(okay |ok |danke )?weg mit ${obj}${tail}$`),
  ];
  const open = [
    new RegExp(`^(bitte )?(zeig|zeige|öffne|oeffne|hol) (mir )?(wieder )?${obj}${tail}( wieder)?( her)?$`),
    new RegExp(`^(bitte )?(mach|blende) ${obj} (wieder )?(auf|ein)${tail}$`),
  ];
  const dash = /dashboard/.test(t);
  if (close.some((r) => r.test(t))) return { action: "close", dash };
  if (open.some((r) => r.test(t))) return { action: "open", dash };
  return null;
}

/* Untertitel unter dem Kern (nur in der Minimal-Ansicht sichtbar) */
const Sub = {
  text: "",
  show() { clearTimeout(this._t); $("subtitle").classList.add("show"); },
  later(ms = 7000) {
    clearTimeout(this._t);
    this._t = setTimeout(() => $("subtitle").classList.remove("show"), ms);
  },
  tail(s, max = 240) {
    if (s.length <= max) return s;
    const cut = s.slice(-max);
    return "… " + cut.slice(cut.indexOf(" ") + 1);
  },
  user(text) {
    this.text = "";
    $("sub-you").textContent = this.tail(text, 120);
    $("sub-astra").textContent = "";
    this.show();
  },
  astra(delta) {
    this.text += delta;
    $("sub-astra").textContent = this.tail(this.text);
    this.show();
  },
  done() { this.text = ""; this.later(); },
  /* was gerade gesprochen wird, live mitschreiben */
  live(text) {
    if (!text) return;
    this.text = "";
    $("sub-you").textContent = this.tail(text, 120);
    $("sub-astra").textContent = "";
    this.show();
    this.later(6000);
  },
  say(text) {
    $("sub-you").textContent = "";
    // unten im Recherche-Modus ist Platz für mehr Text – dort den ganzen Satz zeigen
    $("sub-astra").textContent = this.tail(text, document.body.classList.contains("research") ? 460 : 240);
    this.show();
    this.later(9000);
  },
  clear() {
    clearTimeout(this._t);
    this.text = "";
    $("subtitle").classList.remove("show");
  },
};

/* ------------------------------------------------------------ Start */
async function init() {
  await loadOrb();
  try {
    const cfg = await (await fetch("/api/config")).json();
    state.name = cfg.name || "ASTRA";
    state.lang = cfg.language === "en" ? "en-US" : "de-DE";
    state.wakeWord = (cfg.wake_word || "astra").toLowerCase();
    state.wakePattern = cfg.wake_pattern || "";
    state.localOnly = !!cfg.local_only;
    state.webStt = cfg.web_stt || "browser";
    Tts.configure(cfg);
    Barge.configure(cfg);
    $("opt-barge").checked = Barge.enabled;
    if (cfg.web_voice) state.voicePref = cfg.web_voice;
    if (cfg.web_rate) state.rate = Number(cfg.web_rate) || state.rate;
    if (cfg.web_pitch) state.pitch = Number(cfg.web_pitch) || state.pitch;
    state.view = cfg.view === "voll" ? "voll" : "minimal";
    $("board-grid").classList.toggle("frei", cfg.layout !== "raster");
    $("board-grid").classList.toggle("mosaik", cfg.layout === "mosaik");
    Research.refit();
    state.wakeOnStart = cfg.wake_on_start !== false;
    state.confirmMode = cfg.confirm === "fenster" ? "fenster" : "sprache";
    if (Number(cfg.orb_size) > 0)
      document.documentElement.style.setProperty("--orb-scale", Math.min(150, Math.max(30, Number(cfg.orb_size))) / 100);
    if (cfg.sleep_after_seconds !== undefined) Sleep.afterMs = Math.max(0, Number(cfg.sleep_after_seconds) || 0) * 1000;
    if (cfg.pause_seconds) state.pauseMs = Math.max(500, Number(cfg.pause_seconds) * 1000) || state.pauseMs;
    $("sys-core").textContent = cfg.provider || "–";
    $("wake-word").textContent = state.wakeWord.replace(/(^|\s)\S/g, (c) => c.toUpperCase());
    $("brand-name").textContent = state.name.split("").join(".").replace(/\.\./g, ".");
    applyTheme(cfg.theme);
    Geo.configure(cfg.orte);
    const greet = cfg.user_name ? `Willkommen zurück, ${cfg.user_name}.` : "Systeme online.";
    addMsg("system", `${greet} Schreib mir oder klick auf den Kern, um zu sprechen.`);
  } catch {
    applyTheme("violett");
  }

  tick(); setInterval(tick, 1000);
  pickVoice();
  if (Tts.synth) speechSynthesis.onvoiceschanged = pickVoice;
  View.set(state.view !== "voll");
  setupRecognition();
  connect();
  // Aktivierungswort gleich einschalten, damit ASTRA auf „Hey Astra“ hört
  if (state.wakeOnStart && recognition) {
    $("opt-wake").checked = true;
    startListening();
  } else if (View.minimal && !recognition) {
    Sub.say("Spracheingabe ist hier aus. Taste H zeigt das HUD.");
  }

  $("btn-send").onclick = () => {
    if (state.busy && !input.value.trim()) { stopAnswer(); return; }
    send(input.value); input.value = "";
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { send(input.value); input.value = ""; } });
  $("btn-attach").onclick = () => $("file-attach").click();
  $("file-attach").onchange = (e) => { [...e.target.files].forEach((f) => Attach.add(f)); e.target.value = ""; };
  input.addEventListener("paste", (e) => {
    const files = [...(e.clipboardData?.files || [])];
    if (files.length) { e.preventDefault(); files.forEach((f) => Attach.add(f)); }
  });
  document.addEventListener("dragover", (e) => { e.preventDefault(); document.body.classList.add("dragging"); });
  document.addEventListener("dragleave", (e) => { if (!e.relatedTarget) document.body.classList.remove("dragging"); });
  document.addEventListener("drop", (e) => {
    e.preventDefault(); document.body.classList.remove("dragging");
    [...(e.dataTransfer?.files || [])].forEach((f) => Attach.add(f));
  });
  const micClick = () => (!recognition && state.localOnly)
    ? toast("Spracheingabe im HUD ist im Nur-lokal-Modus aus.")
    : startListening();
  $("btn-mic").onclick = micClick;
  orb.onclick = micClick;
  $("btn-reset").onclick = () => {
    state.ws?.send(JSON.stringify({ type: "reset" }));
    Translate.setMode(false);
    Translate.hide();
    log.innerHTML = "";
    addMsg("system", "Neues Gespräch gestartet.");
  };
  setInterval(() => Sleep.tick(), 1000);
  ["keydown", "pointerdown"].forEach((ev) => document.addEventListener(ev, () => Sleep.activity()));
  $("opt-voice")?.addEventListener("change", (e) => {
    const piper = e.target.value === PIPER_VOICE;
    Tts.cancel();
    if (Tts.server) Tts.choose(piper);
    if (!piper) localStorage.setItem("astra.voice", e.target.value);
    pickVoice();
    speak("So klinge ich jetzt.");
  });
  $("opt-wake").onchange = (e) => { if (e.target.checked) startListening(); else recognition?.stop(); };
  $("opt-barge").onchange = (e) => Barge.choose(e.target.checked);
  document.querySelectorAll(".chip").forEach((c) => (c.onclick = () => send(c.textContent)));
  $("tr-again").onclick = () => Translate.again(1);
  $("tr-slow").onclick = () => Translate.again(0.65);
  $("tr-end").onclick = () => Translate.end();
  $("tr-close").onclick = () => Translate.hide();
  $("btn-mute").onclick = () => Meter.toggleMute();
  $("tb-history").onclick = () => { $("activity").hidden = true; Todo.close(); Research.toggleHistory(); };
  $("tb-tasks").onclick = () => { Todo.close(); Activity.toggle(); };
  Todo.setup();
  Todo.load().catch(() => { /* Server evtl. noch nicht bereit */ });
  Activity.load().catch(() => { /* Server evtl. noch nicht bereit */ });
  $("tb-tidy").onclick = () => Research.tidy();
  $("tb-clear").onclick = () => Research.toggleClear();
  $("tb-minimal").onclick = () => View.set(true);
  document.addEventListener("dblclick", (e) => {
    if (e.target.closest("#orb, .modal, .translate, .board, .rcard, .history-pop, .inputbar, .panel, .topbar, .geo, .holo")) return;
    View.toggle();
  });
  Research.restore();
  Geo.restore();

  // Leertaste gedrückt halten = sprechen (wenn nicht im Textfeld)
  document.addEventListener("keydown", (e) => {
    if (document.activeElement?.closest(".translate") && ["Enter", " "].includes(e.key)) return;   // Knöpfe der Karte
    if (e.code === "Space" && document.activeElement !== input && !e.repeat) { e.preventDefault(); startListening(); }
    if (e.key === "Escape" && $("tile-zoom")) { e.preventDefault(); Research.unzoom(); return; }
    if (e.key === "Escape" && state.busy) { e.preventDefault(); stopAnswer(); }
    else if (e.key === "Escape" && !$("translate").hidden) { e.preventDefault(); Translate.hide(); }
    else if (e.key === "Escape" && Holo.key(e.key)) { e.preventDefault(); return; }
    const typing = ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName);
    if (!typing && !e.repeat && !e.ctrlKey && !e.altKey && !e.metaKey && e.key.toLowerCase() === "h") {
      e.preventDefault(); View.toggle();
    }
    if (!typing && !e.ctrlKey && !e.altKey && !e.metaKey && e.key !== "Escape" && Holo.key(e.key)) e.preventDefault();
    // In der Minimal-Ansicht: Enter blendet das HUD ein und setzt den Cursor ins Eingabefeld
    if (View.minimal && !typing && e.key === "Enter" && !document.activeElement?.closest(".holo")) { e.preventDefault(); View.set(false); input.focus(); }
  });
}

init();

/* Kartenhöhen neu anpassen, wenn sich das Fenster oder die Schrift ändert */
{
  let t;
  window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(() => { Research.refit(); Research.refitZoom(); }, 150); });
  if (document.fonts) {
    document.fonts.ready.then(() => Research.refit());
    // Schriften laden erst bei der ersten Karte – danach stimmen die gemessenen Höhen nicht mehr
    document.fonts.addEventListener("loadingdone", () => Research.refit());
  }
}
