/* =========================================================
   A.S.T.R.A – Ins Wort fallen
   Redest du los, während ASTRA spricht, verstummt sie sofort und hört zu.

   1. Während ASTRA spricht, wird der Mikrofon-Pegel mit dem verglichen, was von ihrer
      eigenen Stimme zu erwarten ist (Tonspur + gelernte Lautstärke im Raum).
   2. Deutlich lauter, etwa 0,2 s lang -> Sprachausgabe anhalten, Satz aufnehmen
      (samt der letzten Sekunde davor, damit der Anfang nicht fehlt).
   3. Erst der erkannte Text entscheidet: War es Husten, ein Geräusch oder ihr eigenes Echo,
      spricht sie an derselben Stelle weiter. Sonst wird die alte Antwort abgebrochen.
   ========================================================= */

const Barge = {
  mode: "aus",            // "an" | "astra" (nur mit Aktivierungswort) | "aus"
  enabled: false,
  phase: "idle",          // "idle" | "capture" (nimmt auf) | "check" (Text wird erkannt)
  rate: 48000,
  ready: false,

  PRE_MS: 1000,           // so viel Ton vor dem Auslösen gehört mit zur Aufnahme
  WINDOW_MS: 400,         // in diesem Zeitraum …
  VOICED_MS: 220,         // … muss es so lange laut sein
  MARGIN: 9,              // dB über dem erwarteten Echo
  MAX_MS: 20000,          // länger redet niemand am Stück -> Hintergrundton (Fernseher)

  ring: [], hits: [], chunks: [],
  source: "",
  echo: null,             // gelernt: Mikrofon-Pegel minus Pegel der Tonspur (dB)
  calib: [],
  strikes: 0, strikeAt: 0,
  audibleAgo: Infinity, wasAudible: false, deferred: false, discardedAt: 0,
  silent: 0, length: 0, lastFrame: 0, echoPossible: false, confirm: null, run: 0,

  configure(cfg) {
    this.mode = ["an", "astra"].includes(cfg?.barge) ? cfg.barge : "aus";
    const saved = localStorage.getItem("astra.barge");
    this.enabled = saved === null ? this.mode !== "aus" : saved === "an";
    if (this.mode === "aus") this.mode = "an";       // im HUD eingeschaltet
  },
  choose(on) {
    this.enabled = on;
    localStorage.setItem("astra.barge", on ? "an" : "aus");
    if (!on) this.abort();
  },
  get active() { return this.phase !== "idle"; },

  async attach(ctx, source) {
    if (!ctx.audioWorklet) return;
    try {
      await ctx.audioWorklet.addModule("/static/barge-worklet.js");
      const node = new AudioWorkletNode(ctx, "barge-tap");
      node.port.onmessage = (e) => this.frame(e.data);
      source.connect(node);
      node.connect(ctx.destination);                 // sonst rechnet der Browser ihn nicht; bleibt stumm
      this.node = node;                              // festhalten, sonst räumt der Browser ihn weg
      this.rate = ctx.sampleRate;
      Tts.analyse = (blob) => this.envelope(ctx, blob);
      this.ready = true;
      // Mikrofon abgezogen o. Ä.: ASTRA darf nie stumm hängen bleiben
      setInterval(() => {
        if (this.phase === "capture" && Date.now() - this.lastFrame > 2500) this.abort();
      }, 1000);
    } catch (e) { hudLog("warn", `Ins Wort fallen nicht verfügbar: ${e.message || e}`); }
  },

  /* Lautstärke der Tonspur in 20-ms-Schritten (dB) */
  async envelope(ctx, blob) {
    const audio = await ctx.decodeAudioData(await blob.arrayBuffer());
    const data = audio.getChannelData(0);
    const step = Math.max(1, Math.round(audio.sampleRate * 0.02));
    const out = [];
    for (let i = 0; i < data.length; i += step) out.push(this.db(data.subarray(i, i + step)));
    return out;
  },
  db(buf) {
    let sum = 0;
    for (const v of buf) sum += v * v;
    return Math.max(-90, 20 * Math.log10(Math.sqrt(sum / (buf.length || 1)) || 1e-9));
  },

  /* Darf ASTRA gerade unterbrochen werden? */
  watching() {
    if (!this.enabled || !recognition || Meter.muted || Translate.active || !$("confirm").hidden) return false;
    return (Tts.speaking || Tts.pending) && !Tts.held && this.audibleAgo < 600;
  },

  frame(pcm) {
    const ms = pcm.length / this.rate * 1000;
    const level = this.db(pcm);
    this.lastFrame = Date.now();
    this.ring.push(pcm);
    if (this.ring.length * ms > this.PRE_MS) this.ring.shift();
    if (this.phase === "check") return;
    if (this.phase === "capture") return this.record(pcm, level, ms);

    this.audibleAgo = Tts.audible ? 0 : this.audibleAgo + ms;
    if (!this.watching()) { this.hits = []; this.wasAudible = false; this.deferred = false; return; }

    // Läuft noch eine normale Aufnahme? Redest du dort gerade, darf sie zu Ende gehen; sonst
    // verwerfen, damit ASTRA sich darin nicht selbst hört.
    if (!this.wasAudible) {
      this.wasAudible = true;
      this.deferred = state.recognizing && (recognition.talking || !$("opt-wake").checked);
    }
    if (this.deferred && !state.recognizing) this.deferred = false;
    if (this.deferred) return;
    if (state.recognizing && Date.now() - this.discardedAt > 500) {
      this.discardedAt = Date.now();
      recognition.discard?.();
    }

    const expected = this.expectedEcho(level);
    if (expected === null) return;                   // lernt gerade noch die eigene Stimme kennen
    if (Date.now() - this.strikeAt > 60000) this.strikes = 0;
    const extra = Math.min(9, this.strikes * 3);     // nach Fehlalarmen eine Weile vorsichtiger
    const limit = Math.max(Meter.speechLevel(), expected + this.MARGIN) + extra;
    this.hits.push(level > limit);
    if (this.hits.length * ms > this.WINDOW_MS) this.hits.shift();
    if (this.hits.filter(Boolean).length * ms >= this.VOICED_MS) {
      this.echoPossible = expected > Meter.speechLevel() - 6;
      this.begin();
    }
  },

  /* Wie laut darf ASTRAs eigene Stimme gerade im Mikrofon ankommen? Lernt laufend mit. */
  expectedEcho(level) {
    const out = Tts.level();                         // lauteste Stelle der letzten 0,4 s
    if (out === null) return null;
    const source = Tts.audio ? "piper" : "browser";  // klingen verschieden laut
    if (source !== this.source) { this.source = source; this.echo = null; this.calib = []; }
    if (out > -40) {
      const diff = level - out;
      if (this.echo === null) {
        this.calib.push(diff);
        if (this.calib.length < 25) return null;     // rund eine halbe Sekunde
        this.echo = this.calib.sort((a, b) => a - b)[20];
        this.calib = [];
      } else this.echo += diff > this.echo ? 0.06 : -0.006;
    }
    return this.echo === null ? null : this.echo + out;
  },

  begin() {
    if (!Tts.hold()) return;
    this.hits = [];
    this.confirm = Confirm.current;
    this.phase = "capture";
    this.silent = 0;
    this.length = 0;
    this.chunks = [...this.ring];
    const run = ++this.run;
    if (state.recognizing) recognition.discard?.();
    setOrb("listening");
    if (recognition.listenNow) {                     // Spracherkennung des Browsers
      this.phase = "check";
      recognition.listenNow((text) => { if (run === this.run) this.verdict(text); });
    }
  },

  record(pcm, level, ms) {
    if (!Tts.held) { this.reset(); return; }         // inzwischen getippt, gestoppt …
    this.chunks.push(pcm);
    this.length += ms;
    this.silent = level > Meter.speechLevel() ? 0 : this.silent + ms;
    if (this.silent >= state.pauseMs || this.length >= this.MAX_MS) this.recognize();
  },

  async recognize() {
    const run = this.run;
    const endless = this.length >= this.MAX_MS;
    const wav = this.wav(this.chunks);
    this.phase = "check";
    this.chunks = [];
    setOrb("thinking", "erkennt Sprache");
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), 20000);
    const post = () => fetch("/api/stt", { method: "POST", body: wav, signal: stop.signal,
      headers: { "X-Astra-Token": wsToken, "Content-Type": "audio/wav" } });
    let text = "";
    try {
      let res = await post();
      if (res.status === 403) { await refreshToken(); res = await post(); }
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      text = data.text || "";
    } catch (e) {
      if (run !== this.run) return;
      hudLog("warn", `Ins Wort fallen, Spracherkennung: ${e.message || e}`);
      toast("Ich konnte dich gerade nicht verstehen.");
    } finally { clearTimeout(timer); }
    if (run === this.run) this.verdict(text, endless);
  },

  /* Der erkannte Text entscheidet: weitersprechen oder unterbrechen. */
  verdict(raw, endless = false) {
    const confirm = this.confirm;
    this.reset();
    if (!Tts.held) return;
    let text = (raw || "").trim();
    if (this.echoPossible) text = this.withoutEcho(text, Tts.recent.join(" "));
    const wake = text.match(wakeRegex());
    const filler = /^(?:(?:h+m+|m+h+m*|aha+|ä+h*m*|öh*m*|uh+|ah+|oh+)[\s,.!?…-]*)*$/i.test(text);
    if (filler || ((this.mode === "astra" || endless) && !wake)) return this.falseAlarm(raw);

    if (confirm && Confirm.current === confirm) {
      // Mitten in einer Rückfrage zählt nur ein Nein sofort. Ein Ja gilt erst, wenn du die
      // ganze Frage gehört hast – sonst würde versehentlich etwas Heikles erlaubt.
      if (parseYesNo(text) !== false) return this.resume();
      Tts.cancel();
      Confirm.answer(text);
      return;
    }
    this.strikes = 0;
    hudLog("info", "Ins Wort gefallen – Antwort abgebrochen");
    interruptAnswer();
    $("transcript").textContent = text;
    const cmd = wake ? wakeCommand(text, wake) : text;
    if (!cmd) { speak("Ja?"); state.followUpUntil = Date.now() + 8000; return; }
    const quiet = this.stopCommand(cmd);
    if (!quiet) { send(cmd); return; }
    addMsg("user", cmd);
    Sub.user(cmd);
    setOrb("idle");
    if (quiet === "warte") state.followUpUntil = Date.now() + 8000;   // da kommt gleich noch etwas
  },

  /* „Stopp“, „Sei still“ … – einfach nur schweigen, ohne KI. */
  stopCommand(text) {
    const t = commandText(text) || text.toLowerCase().replace(/[^a-zäöüß ]/g, "").trim();
    if (/^((warte|wart|moment|sekunde|augenblick)( kurz| einen moment)?|(einen |eine )?(moment|sekunde|augenblick)|mal)$/.test(t)) return "warte";
    const one = "(stopp?|halt|aus|ruhe|still|leise|psst|pst|schluss|genug|danke|nein danke|sei (still|ruhig|leise)|"
      + "hör auf|halt an|das reicht|reicht|es reicht|schon gut|alles klar|danke (das )?reicht|abbrechen|abbruch)";
    return new RegExp(`^${one}( ${one})*( astra)?$`).test(t) ? "stopp" : null;
  },

  /* Schneidet vorne ab, was ASTRA gerade selbst gesagt hat (Echo aus den Lautsprechern). */
  withoutEcho(heard, spoken) {
    const words = (s) => [...s.toLowerCase().matchAll(/[\p{L}\p{N}]+/gu)];
    const h = words(heard), s = words(spoken).map((m) => m[0]).slice(-120);
    let cut = 0;
    for (let start = 0; start < s.length; start++) {
      let i = 0, j = start, same = 0, end = 0;
      while (i < h.length && j < s.length) {
        if (h[i][0] === s[j]) { i++; j++; same++; end = i; }
        else if (h[i][0] === s[j + 1]) j++;                               // Wort überhört
        else if (h[i + 1]?.[0] === s[j]) i++;                             // Wort dazuerfunden
        else if (h[i + 1] && h[i + 1][0] === s[j + 1]) { i++; j++; }      // Wort verhört
        else break;
      }
      if ((same >= 3 || same === h.length) && same >= end * 0.7) cut = Math.max(cut, end);
    }
    if (cut >= h.length) return "";
    return cut ? heard.slice(h[cut].index) : heard;
  },

  falseAlarm(raw) {
    this.strikes++;
    this.strikeAt = Date.now();
    if (raw && this.echoPossible && this.echo !== null) this.echo += 3;
    hudLog("info", "Ins Wort fallen: nur ein Geräusch oder Echo – ASTRA spricht weiter");
    this.resume();
  },
  resume() {
    this.audibleAgo = Infinity;
    Tts.release();
    if (!Tts.speaking && orb.dataset.state !== "idle") setOrb(state.busy ? "thinking" : "idle");
  },
  reset() {
    this.run++;
    this.phase = "idle";
    this.chunks = [];
    this.hits = [];
    this.confirm = null;
  },
  abort() {
    if (!this.active) return;
    this.reset();
    if (Tts.held) this.resume();
  },

  wav(chunks) {
    const n = chunks.reduce((sum, c) => sum + c.length, 0);
    const view = new DataView(new ArrayBuffer(44 + n * 2));
    const str = (at, s) => [...s].forEach((c, i) => view.setUint8(at + i, c.charCodeAt(0)));
    str(0, "RIFF"); view.setUint32(4, 36 + n * 2, true); str(8, "WAVEfmt ");
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, this.rate, true); view.setUint32(28, this.rate * 2, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    str(36, "data"); view.setUint32(40, n * 2, true);
    let at = 44;
    for (const c of chunks) for (const v of c) {
      view.setInt16(at, Math.max(-1, Math.min(1, v)) * 32767, true);
      at += 2;
    }
    return new Blob([view], { type: "audio/wav" });
  },
};
