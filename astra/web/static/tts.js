/* =========================================================
   A.S.T.R.A – Sprachausgabe
   Eine Warteschlange für zwei Stimmen-Quellen:
   - Browser-Stimmen (speechSynthesis)
   - Piper auf dem ASTRA-Server (POST /api/tts, voice.web_tts: "server") – offline
   Fällt Piper aus, spricht für diesen Satz automatisch die Browser-Stimme.
   ========================================================= */

const Tts = {
  server: false,          // Piper laut config.yaml eingeschaltet?
  langs: [],              // weitere Sprachen mit Piper-Stimme (Kürzel wie "es")
  queue: [],
  current: null,
  run: null,              // Kennung des laufenden Abspielens (angehalten/abgebrochen = ungültig)
  held: false,            // angehalten, weil du ihr ins Wort gefallen bist (barge.js)
  recent: [],             // die letzten gesprochenen Sätze (um das eigene Echo zu erkennen)
  analyse: null,          // Blob -> Lautstärke-Verlauf (setzt barge.js)
  audio: null,
  downUntil: 0,           // nach einem Fehler kurz nicht mehr versuchen
  hinted: false,
  AHEAD: 2,               // so viele Sätze im Voraus erzeugen lassen

  get synth() { return "speechSynthesis" in window ? window.speechSynthesis : null; },
  get available() { return this.server || !!this.synth; },
  /* Auch die kurze Wartezeit auf die Tonspur zählt als „spricht“ (Mikrofon bleibt zu). */
  get speaking() { return !!this.current || this.held || !!this.synth?.speaking; },
  get pending() { return this.queue.length > 0 || !!this.synth?.pending; },

  configure(cfg) {
    this.server = cfg?.web_tts === "server";
    this.langs = cfg?.tts_langs || [];
  },
  /* Im HUD unter „Stimme“ gewählt? Ohne Auswahl gilt config.yaml. */
  get piper() { return this.server && localStorage.getItem("astra.tts") !== "browser"; },
  choose(piper) {
    if (piper) localStorage.removeItem("astra.tts");
    else localStorage.setItem("astra.tts", "browser");
  },
  speaks(lang) { return this.piper && this.langs.includes(lang.slice(0, 2).toLowerCase()); },

  /* item: { text, lang, foreign, voice, rate, pitch, tempo, onstart, onend, onerror } */
  speak(item) {
    this.queue.push(item);
    this.prefetch();
    if (!this.current && !this.held) this.next();
  },

  /* Sofort verstummen, aber nichts vergessen: release() spricht an derselben Stelle weiter. */
  hold() {
    if (this.held || (!this.current && !this.queue.length)) return false;
    this.held = true;
    const item = this.current;
    this.current = this.run = null;
    if (this.audio) {
      if (item) item.offset = this.audio.currentTime;
      this.audio.pause();
      this.audio = null;
    }
    if (item) this.queue.unshift(item);
    this.synth?.cancel();                    // Browser-Stimmen fangen den Satz danach neu an
    return true;
  },
  release() {
    if (!this.held) return;
    this.held = false;
    if (!this.current) this.next();
  },

  /* Ist gerade wirklich etwas zu hören? */
  get audible() {
    return this.audio ? !this.audio.paused && this.audio.currentTime > 0 : !!this.synth?.speaking;
  },
  /* Lauteste Stelle der letzten 0,4 s in dB; Browser-Stimmen verraten ihren Pegel nicht. */
  level() {
    if (!this.audio) return this.synth?.speaking ? -20 : -60;
    const env = this.current?.envelope;
    if (env === undefined) return null;      // wird gerade noch berechnet
    if (!env) return -20;
    const at = Math.floor(this.audio.currentTime / 0.02);
    return Math.max(-60, ...env.slice(Math.max(0, at - 20), at + 3));
  },

  cancel() {
    const dropped = [this.current, ...this.queue].filter(Boolean);
    this.current = this.run = null;
    this.held = false;
    this.queue = [];
    if (this.audio) { this.audio.pause(); this.audio = null; }
    for (const it of dropped) it.abort?.abort();
    this.synth?.cancel();
    // wie beim Browser: abgebrochene Sätze melden sich erst danach
    setTimeout(() => dropped.forEach((it) => it.onerror?.()), 0);
  },

  utterance(item) {
    const u = new SpeechSynthesisUtterance(item.text);
    u.lang = item.lang;
    if (item.voice) u.voice = item.voice;
    u.rate = item.rate;
    u.pitch = item.pitch;
    u.onstart = item.onstart;
    u.onend = item.onend;
    u.onerror = item.onerror;
    return u;
  },

  prefetch() {
    if (!this.piper) return;
    for (const it of this.queue.slice(0, this.AHEAD)) this.load(it);
  },

  load(item) {
    if (item.wav || Date.now() < this.downUntil) return;
    item.abort = new AbortController();
    item.wav = this.fetchWav(item);
    item.wav.catch(() => {});             // Fehler behandelt next()
  },

  async fetchWav(item) {
    const go = () => fetch("/api/tts", {
      method: "POST", signal: item.abort.signal,
      headers: { "X-Astra-Token": wsToken, "Content-Type": "application/json" },
      body: JSON.stringify({ text: item.text, lang: item.foreign ? item.lang : "", tempo: item.tempo }),
    });
    let res = await go();
    if (res.status === 403) { await refreshToken(); res = await go(); }
    if (res.status === 204) return null;                 // nichts zu sprechen
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `HTTP ${res.status}`);
    return res.blob();
  },

  async next() {
    const item = this.current = this.queue.shift() || null;
    if (!item) return;
    // Nach Anhalten oder Abbrechen gehört ein später fertiger Schritt nicht mehr hierher
    const run = this.run = {};
    this.recent = [...this.recent.slice(-3), item.text];
    if (!this.piper) {
      const spoken = await this.playBrowser(item);
      if (this.run === run) this.finish(item, spoken);
      return;
    }
    this.load(item);
    this.prefetch();
    let ok = true;
    let blob = null;
    try {
      if (!item.wav) throw new Error("");                // Piper gerade außer Betrieb
      blob = await item.wav;
    } catch (e) {
      if (this.run !== run) return;                      // inzwischen abgebrochen
      this.failed(e);
      ok = await this.playBrowser(item);
      if (this.run === run) this.finish(item, ok);
      return;
    }
    if (this.run !== run) return;
    if (blob) {
      ok = await this.playBlob(item, blob);
      // Tonspur nicht abspielbar -> Browser-Stimme
      if (!ok && this.run === run) ok = await this.playBrowser(item);
    }
    if (this.run === run) this.finish(item, ok);
  },

  finish(item, ok) {
    this.current = this.run = null;
    // Rückmeldung zuerst: Sie prüft, ob noch etwas in der Warteschlange steht
    try { (ok ? item.onend : item.onerror)?.(); }
    finally { if (!this.current && !this.held) this.next(); }
  },

  failed(e) {
    if (!e?.message || Date.now() < this.downUntil) return;   // schon gemeldet
    this.downUntil = Date.now() + 60000;
    hudLog("warn", `Piper-Sprachausgabe: ${e.message}`);
    if (!this.hinted) { this.hinted = true; toast(`Piper spricht nicht: ${e.message}`, 9000); }
  },

  playBlob(item, blob) {
    return new Promise((resolve) => {
      const url = URL.createObjectURL(blob);
      const audio = this.audio = new Audio(url);
      if (item.offset > 0.3) audio.currentTime = item.offset - 0.3;   // nach einer Unterbrechung
      if (!item.envelope) {
        Promise.resolve(this.analyse?.(blob)).then((env) => { item.envelope = env || false; },
          () => { item.envelope = false; });
      }
      const done = (ok) => {
        URL.revokeObjectURL(url);
        if (this.audio === audio) this.audio = null;
        resolve(ok);
      };
      audio.onplaying = () => { audio.onplaying = null; if (this.current === item) item.onstart?.(); };
      audio.onended = () => done(true);
      audio.onerror = () => done(false);
      audio.play().catch(() => done(false));             // z. B. noch kein Klick auf der Seite
    });
  },

  playBrowser(item) {
    // Fremde Sprache ohne passende Browser-Stimme: lieber still als unverständlich
    if (!this.synth || (item.foreign && !item.voice)) return Promise.resolve(false);
    return new Promise((resolve) => {
      // Manche Browser melden das Ende nie – dann hinge die ganze Warteschlange
      let idle = 0;
      const watch = setInterval(() => {
        idle = this.synth.speaking || this.synth.pending ? 0 : idle + 1;
        if (idle >= 4) done(true);
      }, 500);
      const done = (ok) => { clearInterval(watch); resolve(ok); };
      const u = this.utterance({ ...item, onend: () => done(true), onerror: () => done(false) });
      item.utterance = u;                                // Chrome räumt sie sonst mitten im Satz weg
      this.synth.speak(u);
    });
  },
};
