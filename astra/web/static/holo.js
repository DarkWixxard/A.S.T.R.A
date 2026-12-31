/* global Research, Geo, Sub, state, addMsg, speak, setOrb, commandText */
/* A.S.T.R.A – 3D-Hologramme (Gegenstück zu astra/hologram.py)

   „Zeig mir das Sonnensystem“ -> drehbares Hologramm mit Faktenkarte. Gezeichnet mit einem
   einfachen 2D-Canvas: keine Bibliothek, kein Internet, keine Grafikkarte nötig. Alles besteht aus
   leuchtenden Punkten und Linien, die sich addieren – darum muss nichts nach Tiefe sortiert werden.

   Bedienung: ziehen = drehen, Mausrad/zwei Finger = Zoom, Klick auf einen Planeten = groß zeigen,
   Pfeiltasten, + und −, Escape schließt. Sprachbefehle dazu: holoCommand() unten.

   Achsen: x rechts, y oben, z zum Betrachter. Namen und Fakten: static/holo.json
*/
"use strict";
// Wird vor app.js geladen; Namen aus app.js (Research, speak …) erst beim Aufruf benutzt.

const HOLO_TAU = Math.PI * 2;
const HOLO_RAD = Math.PI / 180;

// Bahn (Radius im Bild), Größe im Bild, Umlaufzeit in Tagen, mittlere Länge am 1.1.2000 (12 Uhr)
const HOLO_PLANETS = [
  { id: "merkur", orbit: 0.75, size: 0.06, days: 87.97, lon: 252.25 },
  { id: "venus", orbit: 1.05, size: 0.095, days: 224.7, lon: 181.98 },
  { id: "erde", orbit: 1.4, size: 0.1, days: 365.26, lon: 100.46 },
  { id: "mars", orbit: 1.78, size: 0.075, days: 686.98, lon: 355.43 },
  { id: "jupiter", orbit: 2.7, size: 0.24, days: 4332.6, lon: 34.4 },
  { id: "saturn", orbit: 3.45, size: 0.19, days: 10759, lon: 49.94 },
  { id: "uranus", orbit: 4.15, size: 0.14, days: 30685, lon: 313.23 },
  { id: "neptun", orbit: 4.75, size: 0.135, days: 60189, lon: 304.88 },
];
const HOLO_YEAR_S = 24;      // Zeitraffer: ein Erdjahr dauert 24 Sekunden

// Farben (dunkel -> hell), Achsneigung in Grad, Drehung (Umdrehungen je Minute, negativ = rückwärts)
const HOLO_BODIES = {
  sonne: { colors: ["#ff7a1a", "#ffb02e", "#fff0a8"], tilt: 7, spin: 1.2 },
  merkur: { colors: ["#7d7268", "#b3a698", "#e6dccf"], tilt: 0, spin: 0.8 },
  venus: { colors: ["#b9803a", "#e6b866", "#fff0c2"], tilt: 3, spin: -0.6 },
  erde: { colors: ["#1f6fd6", "#46e08a", "#f2fbff"], tilt: 23.4, spin: 1.6, glow: "#3f9bff" },
  mond: { colors: ["#77808c", "#b9c2cd", "#eef3f8"], tilt: 6.7, spin: 0.8 },
  mars: { colors: ["#9c3a1e", "#e8683a", "#ffe6d6"], tilt: 25.2, spin: 1.6 },
  jupiter: { colors: ["#b06a3c", "#e0b083", "#fff0dc"], tilt: 3.1, spin: 2.6 },
  saturn: { colors: ["#b8935a", "#e3c88c", "#fff3cf"], tilt: 26.7, spin: 2.4, ring: [1.24, 2.27] },
  uranus: { colors: ["#4fb4c4", "#8fe3ea", "#e2ffff"], tilt: 97.8, spin: 1.8, ring: [1.95, 2.01] },
  neptun: { colors: ["#2b55d8", "#5b8bff", "#d6e4ff"], tilt: 28.3, spin: 1.8 },
};

// Land/Wasser im 3°-Raster (120 × 60 Bit, ab 90° N / 180° W). Aus Natural Earth 1:110m (gemeinfrei).
const HOLO_LAND = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAf4P+AAAAAAAAAAAAAAAD+P//ADQAAAYAAAAAAAZL8f/+AAAACADgAAAAAAYvsB/+AAAAgH/9BAAA8ADy/g/4AAMADf///+Ah////64/gAB/z/f/////A////7wcBgDv///////+B///+DAMAAPf//////9cAIP/+DoAACLP/////+BAAAD//j8AACCf/////4DAAAB//7+AAF////////CAAAAf//wAAB////////AAAAAf//wAAB/9e////9AAAAAf//gAAF34d////5AAAAAf/+AAAHBz+///9gAAAAAf/+AAAHCX+///+iAAAAAP/8AAAD4A////8MAAAAAH/4AAAH+Y////+QAAAAAB8IAAAP/+9///+AAAAAAA8AAAAf//+P//8AAAAAAAYEAAAf//fx/fwAAAAAAAcggAAf//Pg8egAAAAAAAHgAAA///vA4fCAAAAAAAAwAAA///8AYHAAAAAAAAAR0AAf//+AYBAAAAAAAAAD8AAP//+AAABAAAAAAAAD/gAEP/8AAIMAAAAAAAAD/gAAH/4AAG4AAAAAAAAH/4AAH/wAACaIAAAAAAAH/+AAD/gAACAHAAAAAAAH//AAD/gAAAwDgAAAAAAD//AAD/gAAAAAAAAAAAAB/+AAD/yAAAAZAAAAAAAA/+AAD/mAAAB9gAAAAAAAf+AAD/EAAAD/gAAAAAAAf8AAB/MAAAP/wAAAAAAA/wAAB+AAAAP/4AAAAAAA/wAAB+AAAAP/4AAAAAAA/gAAA8AAAAH/4AAAAAAA/AAAAgAAAAEDwAAAAAAB+AAAAAAAAAABwCAAAAAB4AAAAAAAAAAAACAAAAAAwAAAAAAAAAAAAEAAAAABwAAAAAAAAAAAAIAAAAABgAAAAAAAAAAAAAAAAAABgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAQAAAAADwH///gAAAAAAA4AAALv/+/////AAAAQL08AAf/////////wAB////gAH//////////gAj///8AcP//////////AAH////8////////////g/9//////////////////////////////////////";

const Holo = {
  catalog: null,
  id: null,
  model: null,
  yaw: 0, pitch: 0.4, zoom: 1,
  zoomTo: 1,
  vyaw: 0, vpitch: 0,      // Schwung nach dem Loslassen
  turn: 0,                 // noch zu drehender Winkel (Sprachbefehl, Pfeiltasten)
  tilt: 0,
  spinning: true,          // dreht sich von selbst
  time: 0,
  born: 0,
  frame: 0,
  hits: [],                // anklickbare Planeten { id, x, y, r }
  pointers: new Map(),
  sprites: new Map(),

  $(id) { return document.getElementById(id); },
  css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#b47cff"; },
  isOpen() { return document.body.classList.contains("holo"); },

  async load() {
    if (!this.catalog) this.catalog = await (await fetch("/static/holo.json", { cache: "no-cache" })).json();
    return this.catalog;
  },

  /* ---------------------------------------------------------------- Ereignisse vom Server */
  async handle(msg) {
    if (msg.type === "holo_close") { this.close(); return; }
    if (msg.type !== "holo_show") return;
    try {
      await this.show(msg.objekt);
    } catch {
      addMsg("astra error", "Das Hologramm konnte nicht geladen werden.");
      return;
    }
    if (!msg.text) return;                         // das Modell spricht selbst
    addMsg("astra", msg.text);
    Sub.say(msg.text);
    speak(msg.text, () => { if (!state.busy && !speechSynthesis.speaking) setOrb("idle"); });
  },

  async show(id) {
    const run = this.run = (this.run || 0) + 1;
    const item = (await this.load())[id];
    if (!item) throw new Error(`Unbekanntes Hologramm: ${id}`);
    if (run !== this.run) return;                  // inzwischen geschlossen oder ein anderes gewünscht
    this.setup();
    this.id = id;
    this.model = this.build(id);
    this.reset();
    this.born = performance.now();
    Sub.clear();                                   // Untertitel gehört zum vorigen Bild
    this.card(item);
    this.open();
  },

  open() {
    if (!this.isOpen()) {
      if (Geo.isOpen()) Geo.close();               // Karte, Recherche und Hologramm teilen sich den
      if (Research.isOpen()) Research.close();     // Bildschirm nicht
      Research.moveOrb(() => document.body.classList.add("holo"));
      this.$("holo").hidden = false;
    }
    this.resize();
    if (!this.frame) { this.last = performance.now(); this.frame = requestAnimationFrame((t) => this.tick(t)); }
  },

  close() {
    this.run = (this.run || 0) + 1;
    if (!this.isOpen()) return false;
    cancelAnimationFrame(this.frame);
    this.frame = 0;
    this.pointers.clear();
    Research.moveOrb(() => document.body.classList.remove("holo"));
    this.$("holo").hidden = true;
    return true;
  },

  card(item) {
    this.$("holo-name").textContent = item.name;
    this.$("holo-kind").textContent = item.art;
    const list = this.$("holo-facts");
    list.replaceChildren();
    for (const [label, value] of item.fakten) {
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = label;
      dd.textContent = value;
      list.append(dt, dd);
    }
    this.$("holo-note").textContent = item.hinweis || "";
    this.$("holo-back").hidden = this.id === "sonnensystem" || !HOLO_BODIES[this.id];
    this.$("holo-help").textContent = "Ziehen: drehen · Mausrad: Zoom"
      + (this.id === "sonnensystem" ? " · Klick: Planet zeigen" : "");
  },

  /* ---------------------------------------------------------------- Ansicht drehen */
  reset() {
    this.yaw = -0.5;
    this.pitch = this.id === "sonnensystem" ? 0.5 : this.id === "atom" ? 0.35 : 0.18;
    this.zoom = this.zoomTo = 1;
    this.time = 0;             // Sonnensystem: heute; Erde: Europa und Afrika vorn
    this.vyaw = this.vpitch = this.turn = this.tilt = 0;
    this.setSpin(!matchMedia("(prefers-reduced-motion: reduce)").matches);
  },
  setSpin(on) {
    this.spinning = on;
    this.$("holo-spin").classList.toggle("active", on);
    this.$("holo-spin").setAttribute("aria-pressed", String(on));
  },
  zoomBy(factor) { this.zoomTo = Math.min(4, Math.max(0.4, this.zoomTo * factor)); },

  /* Sprachbefehl ausführen (siehe holoCommand) */
  command(action) {
    if (action === "close") {
      if (this.close()) { addMsg("system", "Hologramm geschlossen"); speak("Okay."); }
      else { addMsg("system", "Es ist gerade kein Hologramm offen."); speak("Es ist gerade kein Hologramm offen."); }
      return true;
    }
    ({
      left: () => { this.turn -= Math.PI / 2; },
      right: () => { this.turn += Math.PI / 2; },
      up: () => { this.tilt += 0.6; },
      down: () => { this.tilt -= 0.6; },
      in: () => this.zoomBy(1.5),
      out: () => this.zoomBy(1 / 1.5),
      stop: () => { this.vyaw = this.vpitch = this.turn = this.tilt = 0; this.setSpin(false); },
      spin: () => this.setSpin(true),
      reset: () => this.reset(),
    })[action]?.();
    return true;
  },

  setup() {
    if (this.canvas) return;
    const c = this.canvas = this.$("holo-canvas");
    this.ctx = c.getContext("2d");
    let moved = 0, multi = false, lastMove = 0;
    const spread = () => {
      const [a, b] = [...this.pointers.values()];
      return Math.hypot(a.x - b.x, a.y - b.y) || 1;
    };
    c.addEventListener("pointerdown", (e) => {
      if (e.button) return;
      c.setPointerCapture(e.pointerId);
      if (!this.pointers.size) { moved = 0; multi = false; }
      this.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (this.pointers.size > 1) multi = true;
      this.vyaw = this.vpitch = this.turn = this.tilt = 0;
    });
    c.addEventListener("pointermove", (e) => {
      const p = this.pointers.get(e.pointerId);
      if (!p) { c.style.cursor = this.pick(e.clientX, e.clientY) ? "pointer" : ""; return; }
      const dx = e.clientX - p.x, dy = e.clientY - p.y;
      if (this.pointers.size === 2) {
        const before = spread();
        p.x = e.clientX; p.y = e.clientY;
        this.zoomBy(spread() / before);
        return;
      }
      p.x = e.clientX; p.y = e.clientY;
      moved += Math.abs(dx) + Math.abs(dy);
      const k = 0.006;
      this.yaw += dx * k;
      this.pitch = this.clampPitch(this.pitch + dy * k);
      const now = performance.now(), dt = Math.max(8, now - lastMove) / 1000;
      lastMove = now;
      this.vyaw = Math.max(-6, Math.min(6, dx * k / dt));
      this.vpitch = Math.max(-6, Math.min(6, dy * k / dt));
    });
    const up = (e) => {
      if (!this.pointers.delete(e.pointerId)) return;
      if (multi || performance.now() - lastMove > 80) this.vyaw = this.vpitch = 0;   // erst angehalten, dann losgelassen
      if (e.type === "pointerup" && !multi && moved < 6) {
        const id = this.pick(e.clientX, e.clientY);
        if (id) this.show(id);
      }
    };
    c.addEventListener("pointerup", up);
    c.addEventListener("pointercancel", up);
    c.addEventListener("wheel", (e) => {
      e.preventDefault();
      this.zoomBy(Math.exp(-Math.max(-200, Math.min(200, e.deltaY)) * 0.0015));
    }, { passive: false });
    this.$("holo-close").onclick = () => this.close();
    this.$("holo-back").onclick = () => this.show("sonnensystem");
    this.$("holo-spin").onclick = () => this.setSpin(!this.spinning);
    window.addEventListener("resize", () => { if (this.isOpen()) this.resize(); });
  },

  /* Taste verarbeiten; true = verbraucht */
  key(key) {
    if (!this.isOpen()) return false;
    if (key === "Escape") this.close();
    else if (key === "ArrowLeft") this.turn -= 0.25;
    else if (key === "ArrowRight") this.turn += 0.25;
    else if (key === "ArrowUp") this.tilt += 0.15;
    else if (key === "ArrowDown") this.tilt -= 0.15;
    else if (key === "+") this.zoomBy(1.2);
    else if (key === "-") this.zoomBy(1 / 1.2);
    else return false;
    return true;
  },

  clampPitch(p) { return Math.min(1.5, Math.max(-1.5, p)); },

  pick(x, y) {
    let best = null, dist = Infinity;
    for (const h of this.hits) {
      const d = Math.hypot(h.x - x, h.y - y);
      if (d < Math.max(18, h.r + 8) && d < dist) { best = h.id; dist = d; }
    }
    return best;
  },

  /* ---------------------------------------------------------------- Modelle bauen */
  build(id) {
    if (id === "sonnensystem") return this.buildSystem();
    if (id === "dna") return { kind: "dna", extent: 1.75 };
    if (id === "atom") return this.buildAtom();
    const body = HOLO_BODIES[id];
    return { kind: "body", id, body, extent: body.ring ? (id === "uranus" ? 1.9 : 1.75) : 1.2,
      dots: this.sphere(id, 5200), rings: this.ringDots(id, body) };
  },

  /* gleichmäßig verteilte Punkte auf der Kugel (Fibonacci-Gitter), Farbe je nach Oberfläche */
  sphere(id, n) {
    const out = [], golden = Math.PI * (3 - Math.sqrt(5));
    const craters = Array.from({ length: 26 }, (_, i) => {
      const y = 1 - 2 * (i + 0.5) / 26, a = i * 2.17 + Math.sin(i * 7) * 2, r = Math.sqrt(1 - y * y);
      return [Math.sin(a) * r, y, Math.cos(a) * r, 0.1 + 0.13 * Math.abs(Math.sin(i * 12.9))];
    });
    for (let i = 0; i < n; i++) {
      const y = 1 - 2 * (i + 0.5) / n, r = Math.sqrt(1 - y * y);
      const lon = ((i * golden) % HOLO_TAU) - Math.PI;
      const x = Math.sin(lon) * r, z = Math.cos(lon) * r;
      const [c, a] = this.surface(id, x, y, z, Math.asin(y) / HOLO_RAD, lon / HOLO_RAD, craters);
      if (a > 0) out.push({ x, y, z, c, a });
    }
    return out.sort((p, q) => p.c - q.c);          // gleiche Farben hintereinander = schneller gezeichnet
  },

  /* -> [Farbe 0–2, Helligkeit 0–1] */
  surface(id, x, y, z, lat, lon, craters) {
    const noise = (f, s) => (Math.sin(x * f + s) * Math.cos(y * f * 1.3 - s) + Math.sin(z * f * 0.9 + s * 2)
      * Math.cos(x * f * 0.7 + y * f)) / 2;
    if (id === "erde") {
      if (lat < -66 || (lat > 62 && lon > -56 && lon < -20 && this.isLand(lat, lon))) return [2, 0.85];   // Eis
      return this.isLand(lat, lon) ? [1, 1] : [0, 0.42];
    }
    if (id === "jupiter" || id === "saturn") {
      const spot = id === "jupiter" ? Math.hypot((lon - 20) / 17, (lat + 22) / 9) : 9;
      if (spot < 1) return [0, 1];
      const band = Math.sin(lat * 0.19 + noise(5, 1) * 0.5) + 0.4 * Math.sin(lat * 0.43);
      if (spot < 1.35) return [2, 0.9];
      return band > 0.45 ? [2, 0.9] : band > -0.35 ? [1, 0.55] : [0, 0.4];
    }
    if (id === "uranus" || id === "neptun") {
      const spot = id === "neptun" && Math.hypot((lon + 10) / 15, (lat + 20) / 8) < 1;
      if (spot) return [0, 0.25];
      return noise(3, 2) + Math.sin(lat * 0.12) * 0.5 > 0.55 ? [2, 0.6] : [1, 0.5 + 0.2 * Math.sin(lat * 0.2)];
    }
    if (id === "sonne") { const g = noise(9, 3) + noise(17, 1) * 0.6; return g > 0.35 ? [2, 1] : g > -0.25 ? [1, 0.8] : [0, 0.7]; }
    if (id === "venus") return Math.sin(lat * 0.11 + noise(3, 1) * 2.4) > 0.2 ? [2, 0.6] : [1, 0.55];
    if (id === "mars") {
      if (lat > 78 || lat < -80) return [2, 1];
      return noise(3.4, 1.7) > 0.12 ? [0, 0.45] : [1, 0.9];
    }
    // Mond und Merkur: Krater (heller Rand), auf dem Mond dazu dunkle „Meere“
    for (const [cx, cy, cz, size] of craters) {
      const d = Math.acos(Math.min(1, x * cx + y * cy + z * cz)) / size;
      if (d < 0.75) return [0, 0.25];
      if (d < 1.05) return [2, 1];
    }
    return id === "mond" && noise(2.6, 0.6) > 0.18 ? [0, 0.35] : [1, 0.75];
  },

  isLand(lat, lon) {
    this.land ||= Uint8Array.from(atob(HOLO_LAND), (ch) => ch.charCodeAt(0));
    const row = Math.min(59, Math.floor((90 - lat) / 3)), col = Math.min(119, Math.floor((lon + 180) / 3));
    const bit = row * 120 + col;
    return !!(this.land[bit >> 3] & (128 >> (bit & 7)));
  },

  ringDots(id, body) {
    if (!body.ring) return [];
    const [from, to] = body.ring, out = [], thin = to - from < 0.2;
    for (let i = 0, n = thin ? 420 : 3400; i < n; i++) {
      const r = from + (to - from) * Math.sqrt(Math.random()), a = Math.random() * HOLO_TAU;
      if (!thin && r > 1.95 && r < 2.03) continue;                     // Cassini-Teilung
      const a0 = thin ? 0.5 : r < 1.53 ? 0.25 : r < 1.95 ? 0.75 : 0.45;
      out.push({ x: Math.sin(a) * r, y: 0, z: Math.cos(a) * r, c: r < 1.95 ? 1 : 2, a: a0 });
    }
    return out.sort((p, q) => p.c - q.c);
  },

  buildSystem() {
    const belt = Array.from({ length: 420 }, () => ({
      r: 2.1 + (Math.random() + Math.random()) * 0.14, a: Math.random() * HOLO_TAU,
      y: (Math.random() - 0.5) * 0.06, s: 0.3 + Math.random() * 0.5 }));
    const stars = Array.from({ length: 170 }, () => [Math.random(), Math.random(), Math.random()]);
    // Seit dem 1.1.2000 vergangene Tage -> Planeten starten etwa dort, wo sie heute stehen
    return { kind: "system", extent: 4.9, belt, stars, day0: (Date.now() - Date.UTC(2000, 0, 1, 12)) / 864e5 };
  },

  buildAtom() {
    const golden = Math.PI * (3 - Math.sqrt(5));
    const core = Array.from({ length: 12 }, (_, i) => {
      const y = 1 - 2 * (i + 0.5) / 12, r = Math.sqrt(1 - y * y), a = i * golden;
      return { x: Math.cos(a) * r * 0.17, y: y * 0.17, z: Math.sin(a) * r * 0.17, proton: i % 2 === 0 };
    });
    const shells = [
      { r: 0.72, tilt: 0.5, turn: 0, n: 2, v: 1.5 },
      { r: 1.35, tilt: 1.1, turn: 0.9, n: 2, v: 0.9 },
      { r: 1.35, tilt: 1.1, turn: 0.9 + Math.PI / 2, n: 2, v: -0.8 },
    ];
    return { kind: "atom", extent: 1.5, core, shells };
  },

  /* ---------------------------------------------------------------- Zeichnen */
  resize() {
    const c = this.canvas, dpr = Math.min(2, window.devicePixelRatio || 1);
    this.w = c.clientWidth;
    this.h = c.clientHeight;
    c.width = Math.round(this.w * dpr);
    c.height = Math.round(this.h * dpr);
    this.dpr = dpr;
  },

  tick(now) {
    this.frame = requestAnimationFrame((t) => this.tick(t));
    const dt = Math.min(0.1, Math.max(0, (now - this.last) / 1000));   // nach einer Pause nicht springen
    this.last = now;
    if (this.spinning) this.time += dt;
    if (!this.pointers.size) {
      if (this.spinning) this.yaw += dt * 0.06;
      this.yaw += this.vyaw * dt;
      this.pitch = this.clampPitch(this.pitch + this.vpitch * dt);
      const drag = Math.exp(-dt * 2.6), ease = 1 - Math.exp(-dt * 4);
      this.vyaw *= drag;
      this.vpitch *= drag;
      this.yaw += this.turn * ease;
      this.turn -= this.turn * ease;
      this.pitch = this.clampPitch(this.pitch + this.tilt * ease);
      this.tilt -= this.tilt * ease;
    }
    this.zoom += (this.zoomTo - this.zoom) * (1 - Math.exp(-dt * 9));
    this.draw(now);
  },

  draw(now) {
    const g = this.ctx, m = this.model, { w, h } = this;
    if (!w || !h) return;
    g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    g.globalCompositeOperation = "source-over";
    g.globalAlpha = 1;
    g.clearRect(0, 0, w, h);
    g._holoColor = null;                           // resize() setzt den Canvas zurück
    g.globalCompositeOperation = "lighter";
    this.theme = this.css("--primary");
    this.hits = [];
    // Entstehen: wächst in 1,2 s aus der Projektionsfläche, danach leichtes Flackern
    const t = Math.min(1, Math.max(0, now - this.born) / 1200), grow = 1 - (1 - t) ** 3;
    this.light = grow * (0.96 + 0.04 * Math.sin(now * 0.021) * Math.sin(now * 0.0047));
    this.cx = w / 2;
    this.cy = h * (m.kind === "system" ? 0.45 : 0.43);
    const fit = m.kind === "system" ? Math.min(w * 0.44, h * 0.58) : Math.min(w * 0.3, h * 0.33);
    this.scale = this.zoom * grow * fit / m.extent;
    this.depth = m.extent * 3.4;
    this.sy = Math.sin(this.yaw); this.cyaw = Math.cos(this.yaw);
    this.sp = Math.sin(this.pitch); this.cp = Math.cos(this.pitch);
    if (m.kind === "system") this.drawSystem(m);
    else {
      this.drawBase(m);
      if (m.kind === "body") this.drawBody(m);
      else if (m.kind === "dna") this.drawDna();
      else this.drawAtom(m);
    }
    g.globalAlpha = 1;
  },

  /* Raumpunkt -> Bildschirm (x, y), k = Pixel je Einheit, z = Tiefe (positiv = vorn) */
  project(x, y, z) {
    const x1 = x * this.cyaw + z * this.sy, z1 = z * this.cyaw - x * this.sy;
    const y1 = y * this.cp - z1 * this.sp, z2 = y * this.sp + z1 * this.cp;
    const k = this.scale * this.depth / (this.depth - z2);
    return { x: this.cx + x1 * k, y: this.cy - y1 * k, z: z2, k };
  },

  line(points, color, alpha, width = 1) {
    const g = this.ctx;
    g.strokeStyle = color;
    g.globalAlpha = alpha * this.light;
    g.lineWidth = width;
    g.beginPath();
    points.forEach((p, i) => (i ? g.lineTo(p.x, p.y) : g.moveTo(p.x, p.y)));
    g.stroke();
  },
  circle(r, y, color, alpha, width = 1, steps = 96) {
    const pts = [];
    for (let i = 0; i <= steps; i++) { const a = i / steps * HOLO_TAU; pts.push(this.project(Math.cos(a) * r, y, Math.sin(a) * r)); }
    this.line(pts, color, alpha, width);
  },
  dot(p, size, color, alpha) {
    const g = this.ctx;
    if (g._holoColor !== color) { g.fillStyle = color; g._holoColor = color; }
    g.globalAlpha = alpha * this.light;
    g.fillRect(p.x - size / 2, p.y - size / 2, size, size);
  },

  /* weich leuchtender Ball (einmal gezeichnet, dann nur noch kopiert) */
  glow(p, r, color, alpha) {
    let s = this.sprites.get(color);
    if (!s) {
      s = document.createElement("canvas");
      s.width = s.height = 128;
      const c = s.getContext("2d"), grad = c.createRadialGradient(64, 64, 0, 64, 64, 64);
      grad.addColorStop(0, "#ffffff");
      grad.addColorStop(0.16, color);
      grad.addColorStop(0.42, `color-mix(in srgb, ${color} 32%, transparent)`);
      grad.addColorStop(1, "transparent");
      c.fillStyle = grad;
      c.fillRect(0, 0, 128, 128);
      this.sprites.set(color, s);
    }
    this.ctx.globalAlpha = Math.min(1, alpha * this.light);
    this.ctx.drawImage(s, p.x - r, p.y - r, r * 2, r * 2);
  },

  /* Projektionsfläche unter dem Objekt */
  drawBase(m) {
    const y = -m.extent * 1.12;
    [0.34, 0.6, 0.95].forEach((r, i) => this.circle(r * m.extent * 0.8, y, this.theme, 0.5 - i * 0.12, 1.3));
    const pts = [];
    for (let i = 0; i < 48; i++) {
      const a = i / 48 * HOLO_TAU + this.time * 0.15, r = m.extent * 0.8;
      pts.push([this.project(Math.cos(a) * r * 0.97, y, Math.sin(a) * r * 0.97),
        this.project(Math.cos(a) * r * (i % 4 ? 1 : 1.05), y, Math.sin(a) * r * (i % 4 ? 1 : 1.05))]);
    }
    pts.forEach((p) => this.line(p, this.theme, 0.5));
    // Lichtkegel nach oben
    const g = this.ctx, a = this.project(0, y, 0), top = this.project(0, 0, 0), half = m.extent * 0.8 * this.scale;
    const grad = g.createLinearGradient(0, a.y, 0, top.y);
    grad.addColorStop(0, this.theme);
    grad.addColorStop(1, "transparent");
    g.fillStyle = grad;
    g._holoColor = null;
    g.globalAlpha = 0.13 * this.light;
    g.beginPath();
    g.moveTo(a.x - half * 0.34, a.y); g.lineTo(a.x + half * 0.34, a.y);
    g.lineTo(top.x + half * 1.1, top.y); g.lineTo(top.x - half * 1.1, top.y);
    g.fill();
  },

  drawBody({ id, body, dots, rings }) {
    const g = this.ctx, spin = this.time * body.spin * HOLO_TAU / 60;
    const ct = Math.cos(-body.tilt * HOLO_RAD), st = Math.sin(-body.tilt * HOLO_RAD);
    const cs = Math.cos(spin), ss = Math.sin(spin);
    const place = (x, y, z) => {                   // Eigendrehung, dann Achsneigung
      const x1 = x * cs + z * ss, z1 = z * cs - x * ss;
      return this.project(x1 * ct - y * st, x1 * st + y * ct, z1);
    };
    const c = this.project(0, 0, 0), R = c.k * (id === "sonne" ? 1.02 : 1.012);
    // Schein am Rand
    const edge = id === "sonne" ? 1.7 : 1.2;
    const grad = g.createRadialGradient(c.x, c.y, R * 0.55, c.x, c.y, R * edge);
    const mix = (pct) => `color-mix(in srgb, ${body.glow || body.colors[1]} ${pct}%, transparent)`;
    grad.addColorStop(0, mix(id === "sonne" ? 26 : 3));
    grad.addColorStop(0.45 / (edge - 0.55), mix(id === "sonne" ? 50 : 30));
    grad.addColorStop(1, "transparent");
    g.fillStyle = grad;
    g._holoColor = null;
    g.globalAlpha = this.light;
    g.beginPath(); g.arc(c.x, c.y, R * edge, 0, HOLO_TAU); g.fill();
    // Gradnetz und Achse
    for (let lat = -60; lat <= 60; lat += 30) {
      const r = Math.cos(lat * HOLO_RAD), y = Math.sin(lat * HOLO_RAD), pts = [];
      for (let i = 0; i <= 60; i++) pts.push(place(Math.sin(i / 60 * HOLO_TAU) * r, y, Math.cos(i / 60 * HOLO_TAU) * r));
      this.line(pts, this.theme, lat ? 0.13 : 0.26);
    }
    for (let lon = 0; lon < 180; lon += 30) {
      const sx = Math.sin(lon * HOLO_RAD), sz = Math.cos(lon * HOLO_RAD), pts = [];
      for (let i = 0; i <= 60; i++) { const a = i / 60 * HOLO_TAU; pts.push(place(sx * Math.cos(a), Math.sin(a), sz * Math.cos(a))); }
      this.line(pts, this.theme, 0.13);
    }
    if (id !== "sonne") for (const s of [1, -1]) this.line([place(0, s, 0), place(0, s * 1.22, 0)], this.theme, 0.6);
    // Oberfläche: vorn hell, Rückseite schwach durchscheinend
    const size = Math.max(1.3, c.k * 0.017);
    for (const d of dots) {
      const p = place(d.x, d.y, d.z);
      this.dot(p, size, body.colors[d.c], p.z > 0 ? d.a * (0.5 + 0.5 * p.z) : d.a * 0.06);
    }
    for (const d of rings) {
      const p = place(d.x, d.y, d.z);
      const behind = p.z < 0 && Math.hypot(p.x - c.x, p.y - c.y) < R;
      this.dot(p, size * 0.8, body.colors[d.c], behind ? d.a * 0.12 : d.a);
    }
  },

  drawSystem(m) {
    const g = this.ctx, day = m.day0 + this.time * 365.26 / HOLO_YEAR_S;
    for (const [x, y, s] of m.stars) this.dot({ x: x * this.w, y: y * this.h }, 0.8 + s, "#ffffff", 0.12 + s * 0.35);
    this.circle(5.1, 0, this.theme, 0.12, 1);
    for (let i = 0; i < 12; i++) {                 // Gitterlinien der Bahnebene
      const a = i / 12 * HOLO_TAU;
      this.line([this.project(Math.cos(a) * 0.6, 0, Math.sin(a) * 0.6), this.project(Math.cos(a) * 5.1, 0, Math.sin(a) * 5.1)], this.theme, 0.07);
    }
    for (const b of m.belt) {
      const a = b.a + this.time * HOLO_TAU / HOLO_YEAR_S / 4.6;
      this.dot(this.project(Math.cos(a) * b.r, b.y, -Math.sin(a) * b.r), 1.4, "#c9b79a", b.s);
    }
    const sun = this.project(0, 0, 0);
    this.glow(sun, sun.k * (1.05 + 0.03 * Math.sin(this.time * 2)), HOLO_BODIES.sonne.colors[1], 0.95);
    this.hits.push({ id: "sonne", x: sun.x, y: sun.y, r: sun.k * 0.3 });
    const fs = Math.round(Math.max(10, Math.min(14, this.w / 120)));
    g.textAlign = "center";
    for (const pl of HOLO_PLANETS) {
      const body = HOLO_BODIES[pl.id], tint = body.glow || body.colors[1], a = (pl.lon + 360 * day / pl.days) * HOLO_RAD;
      const at = (ang) => this.project(Math.cos(ang) * pl.orbit, 0, -Math.sin(ang) * pl.orbit);   // von Norden gegen den Uhrzeiger
      this.circle(pl.orbit, 0, this.theme, 0.3, 1, 128);
      const trail = [];
      for (let i = 0; i <= 16; i++) trail.push(at(a - i / 16 * 0.9));
      for (let i = 0; i < 16; i++) this.line([trail[i], trail[i + 1]], tint, 0.8 * (1 - i / 16), 2);
      const p = at(a), r = Math.max(2.5, pl.size * p.k);
      this.glow(p, r * 2.3, tint, 0.85);
      // Kugel: zur Sonne hin hell, abgewandte Seite dunkel
      const d = Math.hypot(sun.x - p.x, sun.y - p.y) || 1;
      const lx = p.x + (sun.x - p.x) / d * r * 0.5, ly = p.y + (sun.y - p.y) / d * r * 0.5;
      const ball = g.createRadialGradient(lx, ly, 0, p.x, p.y, r);
      ball.addColorStop(0, body.colors[2]);
      ball.addColorStop(0.5, tint);
      ball.addColorStop(1, `color-mix(in srgb, ${body.colors[0]} 45%, #000)`);
      g.globalCompositeOperation = "source-over";
      g.fillStyle = ball;
      g._holoColor = null;
      g.globalAlpha = this.light;
      g.beginPath(); g.arc(p.x, p.y, r, 0, HOLO_TAU); g.fill();
      g.globalCompositeOperation = "lighter";
      if (pl.id === "saturn") this.miniRing(pl, a, body, p, r);
      if (pl.id === "erde") {
        const am = a * 13.37, moon = this.project(Math.cos(a) * pl.orbit + Math.cos(am) * 0.19, 0, -Math.sin(a) * pl.orbit - Math.sin(am) * 0.19);
        this.dot(moon, 2.6, "#e6edf5", 0.95);
      }
      g.font = `600 ${fs}px Rajdhani, "Segoe UI", sans-serif`;
      g.fillStyle = "#ffffff";
      g._holoColor = null;
      g.globalAlpha = 0.8 * this.light;
      g.fillText(this.catalog[pl.id].name.toUpperCase(), p.x, p.y + r + fs + (pl.id === "saturn" ? 5 : 3));
      this.hits.push({ id: pl.id, x: p.x, y: p.y, r });
    }
  },

  miniRing(pl, a, body, planet, size) {
    const ct = Math.cos(-body.tilt * HOLO_RAD), st = Math.sin(-body.tilt * HOLO_RAD);
    for (const r of [1.5, 1.75, 2.1]) {
      let run = [];
      const flush = () => { if (run.length > 1) this.line(run, body.colors[1], 0.75, 1.4); run = []; };
      for (let i = 0; i <= 48; i++) {
        const b = i / 48 * HOLO_TAU, x = Math.cos(b) * r * pl.size, z = Math.sin(b) * r * pl.size;
        const p = this.project(Math.cos(a) * pl.orbit + x * ct, x * st, -Math.sin(a) * pl.orbit + z);
        if (p.z < planet.z && Math.hypot(p.x - planet.x, p.y - planet.y) < size) flush();   // hinter der Kugel
        else run.push(p);
      }
      flush();
    }
  },

  drawDna() {
    const N = 34, turn = HOLO_TAU / 10.5, spin = this.time * 0.5, bases = ["#ff6f91", "#ffd166", "#5ee6a8", "#5bb8ff"];
    const at = (i, phase, r = 0.62) => {
      const a = i * turn + spin + phase;
      return this.project(Math.sin(a) * r, (i / (N - 1) - 0.5) * 3.2, Math.cos(a) * r);   // rechtsgängig
    };
    const groove = Math.PI * 0.8;                  // große und kleine Furche
    for (const [phase, color] of [[0, this.theme], [groove, this.css("--accent")]]) {
      for (let i = 0; i < (N - 1) * 5; i++) {
        const p = at(i / 5, phase), q = at((i + 1) / 5, phase);
        this.line([p, q], color, p.z > 0 ? 0.95 : 0.35, Math.max(2, p.k * 0.035));
      }
    }
    for (let i = 0; i < N; i++) {
      const p = at(i, 0), q = at(i, groove), mid = { x: (p.x + q.x) / 2, y: (p.y + q.y) / 2 };
      const pair = (i * 7 + (i >> 2) * 3) % 4;     // 0/1 = A–T, 2/3 = G–C
      const partner = pair ^ 1, width = Math.max(1.5, p.k * 0.028);
      this.line([p, mid], bases[pair], p.z > 0 ? 0.9 : 0.4, width);
      this.line([mid, q], bases[partner], q.z > 0 ? 0.9 : 0.4, width);
      this.glow(p, p.k * 0.085, bases[pair], p.z > 0 ? 0.9 : 0.4);
      this.glow(q, q.k * 0.085, bases[partner], q.z > 0 ? 0.9 : 0.4);
    }
  },

  drawAtom({ core, shells }) {
    const wob = this.time * 0.6, cw = Math.cos(wob), sw = Math.sin(wob);
    this.glow(this.project(0, 0, 0), this.scale * 0.6, this.theme, 0.5);
    for (const n of core) {
      const p = this.project(n.x * cw + n.z * sw, n.y, n.z * cw - n.x * sw);
      this.glow(p, p.k * 0.17, n.proton ? "#ff6b5e" : "#8fb4d9", 0.5);
    }
    for (const s of shells) {
      const ct = Math.cos(s.tilt), st = Math.sin(s.tilt), cr = Math.cos(s.turn), sr = Math.sin(s.turn);
      const at = (a) => {
        const x = Math.cos(a) * s.r, y = Math.sin(a) * s.r * st, z = Math.sin(a) * s.r * ct;
        return this.project(x * cr + z * sr, y, z * cr - x * sr);
      };
      const ring = [];
      for (let i = 0; i <= 96; i++) ring.push(at(i / 96 * HOLO_TAU));
      this.line(ring, this.theme, 0.45, 1.4);
      for (let e = 0; e < s.n; e++) {
        const a = this.time * s.v + e / s.n * HOLO_TAU;
        for (let i = 12; i > 0; i--) { const q = at(a - Math.sign(s.v) * i * 0.05); this.glow(q, q.k * 0.05, "#6ee7ff", 0.35 * (1 - i / 13)); }
        const p = at(a);
        this.glow(p, p.k * 0.12, "#6ee7ff", 1);
      }
    }
  },
};

// Erkennt „schließ das Hologramm“ und, solange eines offen ist, „dreh es nach links“, „näher“,
// „stopp die Drehung“ … (nur ganze Sätze). Zum Zeigen siehe astra/hologram.py.
function holoCommand(text) {
  const t = commandText(text);
  if (!t || t.length > 60) return null;
  const obj = "(das |dieses )?(3d |3d-)?(hologramm|sonnensystem|modell)";
  const shut = "(schließ|schliess|schließe|schliesse|beende|versteck|verstecke)";
  if ([
    new RegExp(`^${shut} (das |dieses )?(3d |3d-)?hologramm( wieder)?$`),
    /^(mach|blende) (das |dieses )?(3d |3d-)?hologramm (wieder )?(zu|aus|weg)$/,
    /^(das )?(3d |3d-)?hologramm (wieder )?(zu|weg|aus|schließen|schliessen|beenden|ausblenden|verstecken)$/,
  ].some((r) => r.test(t))) return "close";
  if (!Holo.isOpen()) return null;
  if (new RegExp(`^${shut} (es|${obj})( wieder)?$`).test(t)) return "close";
  const it = `(es |ihn |sie |die ansicht |${obj} )?`;
  const dir = t.match(new RegExp(`^(dreh|drehe|kipp|kippe) ${it}(weiter |etwas |ein bisschen |ein stück )?(nach )?(links|rechts|oben|unten)$`));
  if (dir) return { links: "left", rechts: "right", oben: "up", unten: "down" }[dir[dir.length - 1]];
  if (/^(geh |zoom |zoome )?(etwas |noch |ein bisschen )*(näher|naeher|größer|groesser)( ran| heran)?$/.test(t)
    || /^(zoom|zoome) (rein|ran|heran|hinein)$/.test(t) || new RegExp(`^(mach|zoom|zoome) ${it}(größer|groesser|näher|naeher)$`).test(t)) return "in";
  if (/^(geh |zoom |zoome )?(etwas |noch |ein bisschen )*(weiter weg|kleiner)$/.test(t)
    || /^(zoom|zoome) (raus|heraus|hinaus)$/.test(t) || new RegExp(`^mach ${it}kleiner$`).test(t)) return "out";
  if (/^(stopp|stop|stoppe|halt|halte) (die )?(drehung|rotation)( an)?$/.test(t)
    || new RegExp(`^(halt|halte) ${it}an$`).test(t) || /^nicht (mehr |weiter )?drehen$/.test(t)) return "stop";
  if (new RegExp(`^(dreh|drehe) ${it}(weiter|wieder|von selbst|automatisch)$`).test(t)
    || new RegExp(`^(lass|lasse) ${it}(wieder |weiter )?(drehen|rotieren)$`).test(t)) return "spin";
  if (/^(ansicht zurücksetzen|setz die ansicht zurück|setze die ansicht zurück)$/.test(t)) return "reset";
  return null;
}

window.Holo = Holo;
window.holoCommand = holoCommand;
