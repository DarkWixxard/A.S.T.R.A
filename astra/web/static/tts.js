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
  audio: null,
  downUntil: 0,           // nach einem Fehler kurz nicht mehr versuchen
  hinted: false,
  AHEAD: 2,               // so viele Sätze im Voraus erzeugen lassen

  get synth() { return "speechSynthesis" in window ? window.speechSynthesis : null; },
  get available() { return this.server || !!this.synth; },
  /* Auch die kurze Wartezeit auf die Tonspur zählt als „spricht“ (Mikrofon bleibt zu). */
  get speaking() { return !!this.current || !!this.synth?.speaking; },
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
    if (!this.piper) {
      // Reine Browser-Ausgabe: Der Browser hat seine eigene Warteschlange
      if (this.synth) this.synth.speak(this.utterance(item));
      else item.onerror?.();
      return;
    }
    this.queue.push(item);
    this.prefetch();
    if (!this.current) this.next();
  },

  cancel() {
    const dropped = [this.current, ...this.queue].filter(Boolean);
    this.current = null;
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
    this.load(item);
    this.prefetch();
    let ok = true;
    let blob = null;
    try {
      if (!item.wav) throw new Error("");                // Piper gerade außer Betrieb
      blob = await item.wav;
    } catch (e) {
      if (this.current !== item) return;                 // inzwischen abgebrochen
      this.failed(e);
      ok = await this.playBrowser(item);
      if (this.current === item) this.finish(item, ok);
      return;
    }
    if (this.current !== item) return;
    if (blob) {
      ok = await this.playBlob(item, blob);
      // Tonspur nicht abspielbar -> Browser-Stimme
      if (!ok && this.current === item) ok = await this.playBrowser(item);
    }
    if (this.current === item) this.finish(item, ok);
  },

  finish(item, ok) {
    this.current = null;
    // Rückmeldung zuerst: Sie prüft, ob noch etwas in der Warteschlange steht
    try { (ok ? item.onend : item.onerror)?.(); }
    finally { if (!this.current) this.next(); }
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
      const u = this.utterance({ ...item, onend: () => resolve(true), onerror: () => resolve(false) });
      item.utterance = u;                                // Chrome räumt sie sonst mitten im Satz weg
      this.synth.speak(u);
    });
  },
};
