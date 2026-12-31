/* Prüft barge.js + tts.js ohne Browser (aufgerufen von tests/test_barge.py). */
const fs = require("fs"), path = require("path"), vm = require("vm"), assert = require("assert");
const dir = path.join(__dirname, "..", "astra", "web", "static");
const read = (f) => fs.readFileSync(path.join(dir, f), "utf8");
const cut = (src, a, b) => { const i = src.indexOf(a), j = src.indexOf(b, i); assert(i >= 0 && j > i, a); return src.slice(i, j); };

function world(opts = {}) {
  const app = read("app.js");
  const code = [read("tts.js"), read("barge.js"),
    cut(app, "const YES_WORDS", "const Confirm ="), cut(app, "function wakeRegex", "// Gilt gerade jeder Satz"),
    cut(app, "function commandText", "// „Geh schlafen“"), "this.Tts = Tts; this.Barge = Barge;"].join("\n");
  const sent = [], said = [];
  const w = {
    console, setTimeout, clearTimeout, setInterval, clearInterval, AbortController, Blob, DataView, ArrayBuffer, URL,
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {},
    hudLog() {}, toast() {}, setOrb(s) { w.orb.dataset.state = s; }, addMsg() {}, Sub: { user() {}, clear() {} },
    orb: { dataset: { state: "speaking" } }, wsToken: "t",
    state: { recognizing: false, pauseMs: 300, busy: 1, wakePattern: "\\b(?:astra)\\b[,.!?]?", wakeWord: "astra", followUpUntil: 0 },
    Meter: { muted: false, speechLevel: () => -50 }, Translate: { active: false },
    Confirm: { current: null, answer(t) { sent.push("confirm:" + t); this.current = null; } },
    recognition: { talking: false, discarded: 0, discard() { this.discarded++; w.state.recognizing = false; } },
    $: (id) => (w.els[id] ??= { hidden: true, checked: true, textContent: "" }), els: {},
    interruptAnswer() { w.Tts.cancel(); w.stopped = true; }, send(t) { sent.push(t); }, speak(t) { said.push(t); },
    fetch: async () => { if (opts.fail) throw new Error("weg"); return { ok: true, status: 200, json: async () => ({ text: opts.text }) }; },
  };
  vm.createContext(w);
  vm.runInContext(code, w);
  const { Tts, Barge } = w;
  Barge.configure({ barge: opts.mode || "an" });
  // ASTRA spricht gerade Satz 1 (Tonspur mit -15 dB), Satz 2 wartet
  Tts.server = true;
  Tts.playBlob = () => new Promise(() => {});
  Tts.fetchWav = async () => ({});
  const play = () => {
    Tts.current = { text: "Morgen wird es in Hamburg sonnig und warm", envelope: Array(2000).fill(-15) };
    Tts.run = {};
    Tts.recent = [Tts.current.text];
    Tts.audio = { currentTime: 1, paused: false, pause() { this.paused = true; } };
    Tts.queue = [{ text: "Danach regnet es." }];
  };
  play();
  // ms Ton mit einem bestimmten Pegel (dB) einspielen
  const feed = (ms, db) => {
    const v = 10 ** (db / 20);
    for (let t = 0; t < ms; t += 1024 / 48) Barge.frame(new Float32Array(1024).fill(v));
  };
  return { w, Tts, Barge, feed, sent, said, settle: () => new Promise((r) => setTimeout(r, 15)) };
}

const tests = {
  async "verstummt sofort und schickt den Satz"() {
    const x = world({ text: "Wie spät ist es?" });
    x.feed(1500, -60);
    assert(!x.Tts.held);
    const audio = x.Tts.audio;
    x.feed(260, -25);
    assert(x.Tts.held && audio.paused && x.Barge.phase === "capture");
    assert.equal(x.Tts.queue[0].offset, 1);
    x.feed(800, -25); x.feed(400, -70);
    await x.settle();
    assert.deepEqual(x.sent, ["Wie spät ist es?"]);
    assert(x.w.stopped && !x.Tts.held && !x.Tts.queue.length);
  },
  async "kurzer Knall und eigenes Echo lösen nicht aus"() {
    const x = world({ text: "" });
    x.feed(1500, -60); x.feed(90, -10); x.feed(500, -60);
    assert(!x.Tts.held);
    const y = world({ text: "" });
    for (let i = 0; i < 200; i++) { y.feed(60, -28); y.feed(60, -22); y.feed(60, -35); }   // laute Lautsprecher
    assert(!y.Tts.held);
    y.feed(300, -8);                                                                       // du bist lauter
    assert(y.Tts.held);
  },
  async "Geräusch, Fehler oder Echo: spricht an derselben Stelle weiter"() {
    for (const opts of [{ text: "" }, { text: "Hm, mhm." }, { fail: true }]) {
      const x = world(opts);
      x.feed(1500, -60); x.feed(400, -25); x.feed(400, -70);
      await x.settle();
      assert(!x.Tts.held && !x.w.stopped && !x.sent.length, JSON.stringify(opts));
      assert.equal(x.Tts.current.offset, 1);
      assert.equal(x.Tts.queue.length, 1);
    }
  },
  async "Stopp schweigt nur"() {
    for (const text of ["Stopp!", "Astra, sei still.", "Okay, danke, das reicht.", "Hör auf", "Warte mal kurz", "Moment"]) {
      const x = world({ text });
      x.feed(1500, -60); x.feed(400, -25); x.feed(400, -70);
      await x.settle();
      assert(x.w.stopped && !x.sent.length && !x.said.length, text + " " + x.sent);
    }
    const { Barge } = world();
    for (const t of ["Stopp die Drehung", "Warte nicht auf mich", "Danke, und wie wird das Wetter?", "Mach das Licht aus"])
      assert.equal(Barge.stopCommand(t), null, t);
  },
  async "Rückfrage: nur ein Nein zählt sofort"() {
    for (const [text, want] of [["Ja, mach das", []], ["Nein, lass das", ["confirm:Nein, lass das"]]]) {
      const x = world({ text });
      x.w.Confirm.current = { id: 1 };
      x.feed(1500, -60); x.feed(400, -25); x.feed(400, -70);
      await x.settle();
      assert.deepEqual(x.sent, want);
      assert(!x.Tts.held && !x.w.stopped);
    }
  },
  async "nur mit Aktivierungswort"() {
    for (const [text, want] of [["Und jetzt zum Sport.", []], ["Astra, wie spät ist es?", ["wie spät ist es?"]]]) {
      const x = world({ text, mode: "astra" });
      x.feed(1500, -60); x.feed(400, -25); x.feed(400, -70);
      await x.settle();
      assert.deepEqual(x.sent, want);
    }
  },
  async "Dauerton (Fernseher) unterbricht nicht auf Dauer"() {
    const x = world({ text: "und nun die Nachrichten" });
    x.feed(1500, -60); x.feed(21000, -25);
    await x.settle();
    assert(!x.Tts.held && !x.sent.length);
  },
  async "inzwischen getippt: Gesprochenes verfällt"() {
    const x = world({ text: "alt" });
    x.feed(1500, -60); x.feed(400, -25);
    x.Tts.cancel();
    x.feed(500, -70);
    await x.settle();
    assert(!x.sent.length && !x.Barge.active && !x.Tts.held);
  },
  async "aus, stumm und Dolmetscher"() {
    for (const off of [(x) => (x.Barge.enabled = false), (x) => (x.w.Meter.muted = true), (x) => (x.w.Translate.active = true)]) {
      const x = world({ text: "x" });
      off(x);
      x.feed(1500, -60); x.feed(500, -20);
      assert(!x.Tts.held);
    }
  },
  async "normale Aufnahme: verwerfen, außer du redest gerade"() {
    const x = world();
    x.w.state.recognizing = true;
    x.feed(100, -60);
    assert.equal(x.w.recognition.discarded, 1);
    const y = world();
    y.w.state.recognizing = y.w.recognition.talking = true;
    y.feed(1500, -60); y.feed(400, -20);
    assert(!y.w.recognition.discarded && !y.Tts.held);
  },
  async "Echo-Text wird abgeschnitten"() {
    const { Barge } = world();
    const said = "Morgen wird es in Hamburg sonnig und warm";
    assert.equal(Barge.withoutEcho("in Hamburg sonnig und warm", said), "");
    assert.match(Barge.withoutEcho("wird es im Hamburg sonnig. Und wie ist es in Köln?", said), /wie ist es in Köln\?$/);
    assert.equal(Barge.withoutEcho("Wie ist es in Köln?", said), "Wie ist es in Köln?");
  },
  async "WAV-Kopf stimmt"() {
    const { Barge } = world();
    const buf = Buffer.from(await Barge.wav([new Float32Array(1024).fill(0.5)]).arrayBuffer());
    assert.equal(buf.length, 44 + 2048);
    assert.equal(buf.toString("latin1", 0, 4) + buf.toString("latin1", 8, 16), "RIFFWAVEfmt ");
    assert.equal(buf.readUInt32LE(40), 2048);
    assert.equal(buf.readInt16LE(44), 16383);
  },
};

(async () => {
  let bad = 0;
  for (const [name, fn] of Object.entries(tests)) {
    try { await fn(); console.log("ok   " + name); } catch (e) { bad++; console.log(`FEHLER ${name}: ${e.stack}`); }
  }
  process.exit(bad ? 1 : 0);
})();
