/* global Research, Holo, wsToken, addMsg, speak, toast */
/* A.S.T.R.A – Orte-Suche mit 3D-Karte (Gegenstück zu astra/places.py)

   „Such mir Restaurants in Erlangen“ -> Globus zoomt aus dem All auf die Stadt, die Treffer
   erscheinen als leuchtende Marker, rechts die Liste. „Zeig mir Nummer 3“ -> schräger Anflug
   mit Detailkarte. „Zeig mir eine Route dorthin“ -> leuchtende Route mit Dauer.
   „Such mir Wanderwege in Kemnath“ -> dieselbe Karte, Treffer zusätzlich mit Wegverlauf
   (typ "wanderung": linien, marker, laenge_m, auf_m, dauer_s – siehe astra/trails.py).

   Karte: CesiumJS (3D-Globus, Open Source) mit Esri-Satellitenbildern – frei, ohne Schlüssel.
   Optional CESIUM_ION_TOKEN in der .env (kostenloses Konto, keine Zahlungsmethode): echtes
   Gelände und 3D-Gebäude. Cesium wird erst geladen, wenn die Karte das erste Mal aufgeht.

   Ereignisse vom Server: orte_start, orte_ergebnisse, orte_fokus, orte_route, orte_schliessen, orte_fehler
*/
"use strict";
// Wird vor app.js geladen; Namen aus app.js (Research, speak …) erst beim Aufruf benutzt.

const Geo = {
  cfg: { cesium_url: "", satellit_url: "", ion_token: "" },
  viewer: null,
  loading: null,
  data: null,          // letzte Suche (wie /api/orte/current)
  id: null,
  entities: [],
  trails: [],          // Wegverläufe: { nr, ent }
  entry: null,         // Einstieg des gezeigten Wanderwegs
  routeEntity: null,
  homeEntity: null,
  orbit: null,
  focusNr: null,
  ready: false,        // Kamera ist angekommen, Marker dürfen erscheinen
  failed: false,

  $(id) { return document.getElementById(id); },
  el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; },
  css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#b47cff"; },
  color(alpha = 1) { return Cesium.Color.fromCssColorString(this.css("--primary")).withAlpha(alpha); },

  /* ---------------------------------------------------------------- Laden */
  configure(cfg) { if (cfg) Object.assign(this.cfg, cfg); },

  load() {
    if (window.Cesium) return Promise.resolve();
    if (this.loading) return this.loading;
    const base = (this.cfg.cesium_url || "").replace(/\/?$/, "/");
    window.CESIUM_BASE_URL = base;
    this.loading = new Promise((resolve, reject) => {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = base + "Widgets/widgets.css";
      document.head.appendChild(link);
      const s = document.createElement("script");
      s.src = base + "Cesium.js";
      s.onload = () => (window.Cesium ? resolve() : reject(new Error("Cesium fehlt")));
      s.onerror = () => reject(new Error("Kartenbibliothek nicht erreichbar"));
      document.head.appendChild(s);
    });
    this.loading.catch(() => { this.loading = null; });
    return this.loading;
  },

  /* Nur EINE Karte erzeugen, auch wenn Start und Ergebnisse gleichzeitig ankommen */
  ensureViewer() {
    if (this.viewer) return Promise.resolve(true);
    if (this.failed) return Promise.resolve(false);
    if (!this.creating) this.creating = this.createViewer().finally(() => { this.creating = null; });
    return this.creating;
  },

  async createViewer() {
    try {
      await this.load();
    } catch (err) {
      this.failed = true;
      document.body.classList.add("geo-nomap");
      toast("3D-Karte konnte nicht geladen werden – ich zeige nur die Liste.", 7000);
      return false;
    }
    const C = window.Cesium;
    C.Ion.defaultAccessToken = this.cfg.ion_token || "";
    const imagery = new C.UrlTemplateImageryProvider({
      url: this.cfg.satellit_url || "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      maximumLevel: 19,
      credit: new C.Credit("Satellitenbild: Esri, Maxar, Earthstar Geographics · Daten: © OpenStreetMap-Mitwirkende · Höhen: Terrain Tiles (AWS Open Data)"),
    });
    const layer = new C.ImageryLayer(imagery);
    const viewer = new C.Viewer(this.$("geo-map"), {
      baseLayer: layer,
      animation: false, timeline: false, baseLayerPicker: false, geocoder: false, homeButton: false,
      sceneModePicker: false, navigationHelpButton: false, fullscreenButton: false, infoBox: false,
      selectionIndicator: false, creditContainer: this.$("geo-credits"),
      contextOptions: { webgl: { alpha: false } },
      msaaSamples: 4,
    });
    const scene = viewer.scene;
    scene.backgroundColor = C.Color.BLACK;
    scene.globe.baseColor = C.Color.fromCssColorString("#16243a");   // sichtbar, bevor die Bilder da sind
    scene.globe.enableLighting = false;
    scene.globe.showGroundAtmosphere = true;
    scene.globe.maximumScreenSpaceError = 1.5;      // schärfere Satellitenbilder
    scene.fog.enabled = true;
    scene.fog.density = 1.2e-4;
    scene.skyAtmosphere.show = true;
    scene.highDynamicRange = false;
    scene.postProcessStages.fxaa.enabled = true;
    viewer.resolutionScale = Math.min(window.devicePixelRatio || 1, 2);
    viewer.cesiumWidget.creditContainer.style.display = "";
    // Satellitenbild in natürlichen Farben, nur leicht kräftiger; die Themenfarbe
    // liegt nur noch ganz dezent darüber (#geo-tint)
    layer.saturation = 1.08;
    layer.contrast = 1.06;
    layer.brightness = 1.0;
    layer.gamma = 1.0;
    this.layer = layer;
    if (this.cfg.ion_token) {
      try {
        viewer.terrainProvider = await C.createWorldTerrainAsync();
        const buildings = await C.createOsmBuildingsAsync();
        buildings.style = new C.Cesium3DTileStyle({ color: "color('#c9d6e3', 0.92)" });
        scene.primitives.add(buildings);
        this.terrain = true;
      } catch (err) {
        console.warn("Cesium ion nicht verfügbar", err);
      }
    }
    // Eigene Mausbedienung hält die Kreisfahrt an
    const stop = () => this.stopOrbit();
    viewer.screenSpaceEventHandler.setInputAction(stop, C.ScreenSpaceEventType.LEFT_DOWN);
    viewer.screenSpaceEventHandler.setInputAction(stop, C.ScreenSpaceEventType.WHEEL);
    // Klick auf einen Marker = Ort zeigen
    viewer.screenSpaceEventHandler.setInputAction((ev) => {
      const picked = scene.pick(ev.position);
      const nr = picked?.id?.astraNr;
      if (nr) this.requestFocus(nr);
    }, C.ScreenSpaceEventType.LEFT_CLICK);
    scene.postRender.addEventListener(() => this.placeBadge());
    this.viewer = viewer;
    return true;
  },

  /* ---------------------------------------------------------------- Ereignisse */
  handle(msg) {
    switch (msg.type) {
      case "orte_start": this.start(msg); break;
      case "orte_ergebnisse": this.results(msg); break;
      case "orte_fokus":
        if (!this.data || msg.id !== this.data.id) break;
        if (this.localFocus === msg.nr) { this.localFocus = null; break; }   // selbst angeklickt
        if (!this.isOpen()) { this.data.fokus = msg.nr; this.data.route = null; this.results(this.data, true); break; }
        this.focus(msg.nr);
        break;
      case "orte_route": {
        if (!this.data || msg.id !== this.data.id) break;
        const r = this.data.route;
        const shown = r && this.routeEntity && r.nr === msg.nr && r.modus === msg.modus && r.dauer_s === msg.dauer_s;
        if (!this.isOpen()) { this.data.route = msg; this.results(this.data, true); break; }
        if (!shown) this.route(msg);
        break;
      }
      case "orte_google": {
        const p = this.data && msg.id === this.data.id && this.data.orte.find((o) => o.nr === msg.nr);
        if (!p) break;
        p.google = msg.google;
        if (this.focusNr === msg.nr && !this.$("geo-card").hidden) this.card(p, false);
        break;
      }
      case "orte_schliessen": this.close(); break;
      case "orte_fehler":
        this.$("geo-status").textContent = "FEHLER";
        this.$("geo-sub").textContent = msg.text;
        document.body.classList.remove("geo-busy");
        break;
    }
  },

  async start(msg) {
    this.id = msg.id;
    this.data = null;
    this.ready = false;
    this.open();
    this.clear();
    this.$("geo-title").textContent = msg.titel;
    this.$("geo-place").textContent = msg.ort;
    this.$("geo-status").textContent = "SCANNE";
    this.$("geo-sub").textContent = `Suche ${{ wandern: "Wanderwege", sehenswert: "Sehenswürdigkeiten" }[msg.art] || "Orte"} in OpenStreetMap …`;
    this.$("geo-count").textContent = "--";
    this.$("geo-coords").textContent = this.coordText(msg.zentrum);
    document.body.classList.add("geo-busy");
    document.body.dataset.geoPhase = "globe";
    if (!(await this.ensureViewer())) return;
    this.fly(msg, true);
  },

  async results(msg, instant = false) {
    // Schon genau diese Suche auf dem Schirm (z. B. Echo vom Server nach „zeig die Karte wieder“)?
    if (this.isOpen() && this.data && this.data.id === msg.id && this.entities.length) return;
    const same = this.id === msg.id && this.data === null;
    this.data = msg;
    this.id = msg.id;
    this.focusNr = msg.fokus || null;    // Auswahl der vorigen Suche gilt nicht mehr
    this.open();
    document.body.classList.remove("geo-busy");
    this.$("geo-title").textContent = msg.titel;
    this.$("geo-place").textContent = msg.ort;
    this.$("geo-status").textContent = "ERGEBNISSE";
    this.$("geo-sub").textContent = msg.orte.length
      ? msg.filter?.kategorie === "ort" ? (msg.orte[0].adresse || msg.orte[0].art)
      : `${msg.orte.length} ${msg.art === "wandern" ? "Wege" : "Treffer"} im Umkreis von ${(msg.radius_m / 1000).toLocaleString("de-DE")} km`
      : "Keine Treffer – größerer Umkreis?";
    this.$("geo-count").textContent = String(msg.orte.length).padStart(2, "0");
    this.$("geo-coords").textContent = this.coordText(msg.zentrum);
    this.renderList();
    this.$("geo-card").hidden = true;
    this.$("geo-route").hidden = true;
    if (!(await this.ensureViewer())) return;
    this.clear();
    if (!same) { this.ready = false; this.fly(msg, !instant, instant); }
    // Marker erst, wenn die Kamera angekommen ist (arrived() holt das nach)
    if (instant || this.ready) this.addMarkers(instant);
  },

  /* ---------------------------------------------------------------- Kamera */
  fly(search, fromSpace, instant = false) {
    const center = search.zentrum;
    // Wanderwege und Sehenswürdigkeiten brauchen mehr Überblick: Höhe wächst mit dem Suchradius
    const far = search.art === "wandern" || search.art === "sehenswert";
    const wide = far ? Math.max(1, search.radius_m / 2500) : 1;
    const C = window.Cesium;
    const cam = this.viewer.camera;
    this.stopOrbit();
    const target = C.Cartesian3.fromDegrees(center.lon, center.lat - (far ? 0.047 : 0.055) * wide, 6200 * wide);
    const orientation = { heading: 0, pitch: C.Math.toRadians(-52), roll: 0 };
    if (instant) {
      cam.setView({ destination: target, orientation });
      this.arrived();
      return;
    }
    if (fromSpace) {
      // aus dem All: Globus von weit weg, leicht versetzt, dann hinein
      cam.setView({ destination: C.Cartesian3.fromDegrees(center.lon - 38, center.lat - 12, 2.4e7),
                    orientation: { heading: 0, pitch: -C.Math.PI_OVER_TWO, roll: 0 } });
      document.body.dataset.geoPhase = "globe";
      cam.flyTo({
        destination: C.Cartesian3.fromDegrees(center.lon, center.lat, 1.6e6),
        orientation: { heading: 0, pitch: -C.Math.PI_OVER_TWO, roll: 0 },
        duration: 2.6, easingFunction: C.EasingFunction.CUBIC_IN_OUT,
        complete: () => {
          document.body.dataset.geoPhase = "city";
          cam.flyTo({ destination: target, orientation, duration: 3.2,
                      easingFunction: C.EasingFunction.QUARTIC_OUT, complete: () => this.arrived() });
        },
      });
    } else {
      document.body.dataset.geoPhase = "city";
      cam.flyTo({ destination: target, orientation, duration: 2.5, complete: () => this.arrived() });
    }
  },

  arrived() {
    document.body.dataset.geoPhase = "city";
    this.ready = true;
    if (this.data && !this.entities.length) this.addMarkers(false);
  },

  /* ---------------------------------------------------------------- Marker */
  markerImage(nr, active = false) {
    const key = `${nr}-${active}-${this.css("--primary")}`;
    this._img = this._img || {};
    if (this._img[key]) return this._img[key];
    const s = 2, w = 60 * s, h = 92 * s;
    const c = document.createElement("canvas");
    c.width = w; c.height = h;
    const g = c.getContext("2d");
    const col = this.css("--primary"), acc = this.css("--accent");
    g.scale(s, s);
    // Stiel mit Bodenpunkt
    const grad = g.createLinearGradient(0, 40, 0, 88);
    grad.addColorStop(0, col); grad.addColorStop(1, "rgba(255,255,255,0)");
    g.strokeStyle = grad; g.lineWidth = 2;
    g.beginPath(); g.moveTo(30, 44); g.lineTo(30, 86); g.stroke();
    g.fillStyle = col; g.shadowColor = col; g.shadowBlur = 10;
    g.beginPath(); g.ellipse(30, 87, 5, 2.4, 0, 0, Math.PI * 2); g.fill();
    // Raute
    g.shadowBlur = active ? 22 : 14;
    g.beginPath(); g.moveTo(30, 2); g.lineTo(52, 24); g.lineTo(30, 46); g.lineTo(8, 24); g.closePath();
    g.fillStyle = active ? col : "rgba(6,10,16,.78)"; g.fill();
    g.lineWidth = active ? 3 : 2; g.strokeStyle = active ? acc : col; g.stroke();
    g.shadowBlur = 0;
    g.fillStyle = active ? "#05070a" : acc;
    g.font = "700 15px Orbitron, Rajdhani, sans-serif";
    g.textAlign = "center"; g.textBaseline = "middle";
    g.fillText(String(nr), 30, 25);
    return (this._img[key] = c.toDataURL());
  },

  addMarkers(instant) {
    const C = window.Cesium;
    if (!this.viewer || !this.data) return;
    this.clear();
    const height = this.terrain ? C.HeightReference.CLAMP_TO_GROUND : C.HeightReference.NONE;
    this.data.orte.forEach((p, i) => {
      const show = () => {
        if (!this.data || !this.data.orte.includes(p)) return;
        if (p.linien) this.addTrail(p);
        const at = p.marker || p;
        const ent = this.viewer.entities.add({
          position: C.Cartesian3.fromDegrees(at.lon, at.lat, 0),
          billboard: {
            image: this.markerImage(p.nr, p.nr === this.focusNr),
            verticalOrigin: C.VerticalOrigin.BOTTOM,
            heightReference: height,
            scale: 1,
            scaleByDistance: new C.NearFarScalar(1000, 0.56, 40000, 0.34),
            disableDepthTestDistance: Number.POSITIVE_INFINITY,
          },
        });
        ent.astraNr = p.nr;
        this.entities.push(ent);
        this.$(`geo-item-${p.nr}`)?.classList.add("in");
      };
      if (instant) show(); else setTimeout(show, 120 * i);
    });
    if (this.data.heimat) {
      this.homeEntity = this.viewer.entities.add({
        position: C.Cartesian3.fromDegrees(this.data.heimat.lon, this.data.heimat.lat, 0),
        point: { pixelSize: 11, color: C.Color.WHITE, outlineColor: this.color(1), outlineWidth: 3,
                 heightReference: height, disableDepthTestDistance: Number.POSITIVE_INFINITY },
        label: { text: this.data.art === "wandern" ? "ZUHAUSE" : "START", font: "600 13px Orbitron, sans-serif", fillColor: C.Color.WHITE,
                 pixelOffset: new C.Cartesian2(0, -18), showBackground: true,
                 backgroundColor: C.Color.fromCssColorString("rgba(5,8,12,.7)"),
                 heightReference: height, disableDepthTestDistance: Number.POSITIVE_INFINITY,
                 distanceDisplayCondition: new C.DistanceDisplayCondition(0, 60000) },
      });
    }
    if (this.data.route) this.route({ ...this.data.route, quiet: true });
    else if (this.data.fokus) this.focus(this.data.fokus, true);
  },

  /* Wegverlauf eines Wanderwegs, anklickbar wie der Marker */
  addTrail(p) {
    p.linien.filter((l) => l.length > 1).forEach((l) => {
      const ent = this.viewer.entities.add({ polyline: {
        positions: window.Cesium.Cartesian3.fromDegreesArray(l.flat()), clampToGround: !!this.terrain } });
      ent.astraNr = p.nr;
      this.trails.push({ nr: p.nr, ent });
      this.styleTrail(p.nr, ent);
    });
  },

  // Ausgewählter Weg leuchtet, die anderen treten zurück
  styleTrail(nr, ent) {
    const C = window.Cesium;
    const active = nr === this.focusNr;
    const alpha = active ? 1 : this.focusNr ? 0.3 : 0.9;
    ent.polyline.width = active ? 8 : 4.5;
    ent.polyline.zIndex = active ? 1 : 0;
    ent.polyline.material = new C.PolylineOutlineMaterialProperty({
      color: active ? C.Color.fromCssColorString(this.css("--accent")) : this.color(alpha),
      outlineColor: active ? this.color(1) : C.Color.BLACK.withAlpha(alpha * 0.7), outlineWidth: active ? 2.5 : 1.5 });
  },

  // Der Marker sitzt irgendwo auf dem Weg; hier beginnt die Tour (und endet „Route dorthin“)
  markEntry() {
    if (this.entry) this.viewer?.entities.remove(this.entry);
    this.entry = null;
    const p = this.data?.orte.find((o) => o.nr === this.focusNr);
    if (!this.viewer || !p?.linien) return;
    const C = window.Cesium;
    const height = this.terrain ? C.HeightReference.CLAMP_TO_GROUND : C.HeightReference.NONE;
    this.entry = this.viewer.entities.add({
      position: C.Cartesian3.fromDegrees(p.lon, p.lat, 0),
      point: { pixelSize: 13, color: this.color(1), outlineColor: C.Color.WHITE, outlineWidth: 3,
               heightReference: height, disableDepthTestDistance: Number.POSITIVE_INFINITY },
      label: { text: "EINSTIEG", font: "600 13px Orbitron, sans-serif", fillColor: C.Color.WHITE,
               pixelOffset: new C.Cartesian2(0, 22), showBackground: true,
               backgroundColor: C.Color.fromCssColorString("rgba(5,8,12,.7)"),
               heightReference: height, disableDepthTestDistance: Number.POSITIVE_INFINITY },
    });
    this.entry.astraNr = p.nr;
  },

  refreshMarkers() {
    this.trails.forEach((t) => this.styleTrail(t.nr, t.ent));
    this.markEntry();
    this.entities.forEach((e) => { e.billboard.image = this.markerImage(e.astraNr, e.astraNr === this.focusNr); });
    document.querySelectorAll(".geo-item").forEach((li) => li.classList.toggle("active", Number(li.dataset.nr) === this.focusNr));
  },

  clear() {
    if (!this.viewer) return;
    this.stopOrbit();
    this.entities.forEach((e) => this.viewer.entities.remove(e));
    this.entities = [];
    this.trails.forEach((t) => this.viewer.entities.remove(t.ent));
    this.trails = [];
    if (this.entry) this.viewer.entities.remove(this.entry);
    this.entry = null;
    if (this.homeEntity) this.viewer.entities.remove(this.homeEntity);
    if (this.routeEntity) this.routeEntity.forEach((e) => this.viewer.entities.remove(e));
    this.homeEntity = null;
    this.routeEntity = null;
    this.routeMid = null;
  },

  /* ---------------------------------------------------------------- Liste + Detailkarte */
  renderList() {
    const box = this.$("geo-list");
    box.innerHTML = "";
    this.data.orte.forEach((p) => {
      const li = this.el("li", "geo-item" + (p.typ === "wanderung" ? " trail" : ""));
      li.id = `geo-item-${p.nr}`;
      li.dataset.nr = p.nr;
      li.append(this.el("span", "nr", String(p.nr).padStart(2, "0")));
      const mid = this.el("span", "info");
      mid.append(this.el("b", null, p.name));
      mid.append(this.el("small", null, (p.typ === "wanderung"
        ? [this.dist(p.laenge_m), `${this.hours(p.dauer_s)} h`, p.art]
        : [p.kueche.join(", ") || p.art, this.dist(p.entfernung_m)]).join(" · ")));
      li.append(mid);
      if (p.typ !== "wanderung" && !(p.typ === "sehenswuerdigkeit" && p.offen == null)) li.append(this.el("i", "dot " + (p.offen === true ? "on" : p.offen === false ? "off" : "unk"),
                        null));
      li.title = p.typ === "wanderung" ? p.name : p.status || "Öffnungszeiten unbekannt";
      li.onclick = () => this.requestFocus(p.nr);
      box.append(li);
    });
  },

  card(p, animate = true) {
    const box = this.$("geo-card");
    box.hidden = false;
    if (animate) { box.classList.remove("show"); void box.offsetWidth; box.classList.add("show"); }
    this.$("gc-nr").textContent = `#${String(p.nr).padStart(2, "0")} // ${p.art.toUpperCase()}`;
    this.$("gc-name").textContent = p.name;
    this.cardLinks(p);
    if (p.typ === "wanderung") { this.trailCard(p); return; }
    // Entfernung von zu Hause (sonst vom Suchmittelpunkt), Fußweg grob geschätzt
    const h = this.data.heimat;
    const meters = h ? this.haversine(h.lat, h.lon, p.lat, p.lon) : p.entfernung_m;
    const km = meters / 1000;
    const walk = Math.max(1, Math.round(meters * 1.3 / 80));
    const distText = km < 1 ? `${Math.round(meters)} m` : `${km.toFixed(1).replace(".", ",")} km`;
    const g = p.google;
    const sight = p.typ === "sehenswuerdigkeit";
    const single = p.typ === "ort" || (sight && !g && p.offen == null);                 // einzelner Ort („zeig mir X auf der Karte“)
    this.$("gc-r3").hidden = single;
    this.$("gc-status").hidden = single;
    if (single) {
      // weit weg: Fahrzeit mit dem Auto grob geschätzt statt stundenlangem Fußweg
      const car = Math.max(1, Math.round(km * 1.3 / 70 * 60));
      this.ring("gc-r1", Math.min(1, km / 50), km < 1 ? String(Math.round(meters)) : km.toFixed(km < 100 ? 1 : 0).replace(".", ","),
                (km < 1 ? "METER" : "KM") + (h ? " ENTFERNT" : ""));
      if (km < 3) this.ring("gc-r2", Math.min(1, walk / 60), String(walk), "MIN ZU FUSS");
      else this.ring("gc-r2", Math.min(1, car / 120), car >= 120 ? `${Math.round(car / 60)}h` : String(car),
                     car >= 120 ? "CA. MIT AUTO" : "MIN CA. AUTO");
      this.$("gc-kind").textContent = p.art;
      this.$("gc-addr").textContent = p.beschreibung || p.adresse || "";
      this.$("gc-hours").textContent = p.oeffnungszeiten || "";
      this.$("gc-google").hidden = true;
      return;
    }
    if (g) {
      // mit Google-Bewertung: Sterne, Anzahl, Status – wie im Film
      this.ring("gc-r1", g.bewertung / 5, g.bewertung.toFixed(1).replace(".", ","), "★ GOOGLE");
      this.ring("gc-r2", Math.min(1, Math.log10(g.anzahl + 1) / 4), this.compact(g.anzahl), "BEWERTUNGEN");
    } else {
      this.ring("gc-r1", Math.min(1, km / 5), km < 1 ? String(Math.round(meters)) : km.toFixed(1).replace(".", ","),
                (km < 1 ? "METER" : "KM") + (h ? " ENTFERNT" : ""));
      this.ring("gc-r2", Math.min(1, walk / 60), String(walk), "MIN ZU FUSS");
    }
    const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
    this.$("gc-kind").textContent = (p.kueche.length ? p.kueche.map(cap).join(" · ") : p.art) +
      (g?.preis ? ` · ${g.preis}` : "") + (g ? ` · ${distText} · ${walk} min zu Fuß` : "");
    const src = this.$("gc-google");
    src.hidden = !g;
    src.href = g?.maps_url || "#";
    const open = p.offen === true ? "OFFEN" : p.offen === false ? "ZU" : "?";
    this.ring("gc-r3", p.offen === true ? 1 : p.offen === false ? 0.08 : 0.4, open, "STATUS", p.offen === false);
    this.$("gc-status").textContent = (p.status || "Öffnungszeiten unbekannt").toUpperCase();
    this.$("gc-status").className = "gc-status " + (p.offen === true ? "on" : p.offen === false ? "off" : "");
    this.$("gc-addr").textContent = (sight && p.beschreibung) || p.adresse || (sight ? "" : "Adresse nicht hinterlegt");
    this.$("gc-hours").textContent = p.oeffnungszeiten || "";
  },

  cardLinks(p) {
    const tags = this.$("gc-tags");
    tags.innerHTML = "";
    p.merkmale.forEach((m) => tags.append(this.el("span", null, m)));
    const web = this.$("gc-web");
    web.hidden = !p.website;
    web.href = p.website || "#";
    web.textContent = /\.wikipedia\.org\//.test(p.website || "") ? "Wikipedia-Artikel" : (p.website || "").replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "").slice(0, 40);
  },

  /* Detailkarte eines Wanderwegs: Länge, Gehzeit, Höhenmeter */
  trailCard(p) {
    const km = p.laenge_m / 1000;
    this.ring("gc-r1", Math.min(1, km / 20), km.toFixed(1).replace(".", ","), "KM");
    this.ring("gc-r2", Math.min(1, p.dauer_s / 21600), this.hours(p.dauer_s), "STUNDEN");
    this.ring("gc-r3", Math.min(1, (p.auf_m || 0) / 800), p.auf_m == null ? "?" : String(p.auf_m), "HM AUF");
    this.$("gc-kind").textContent = p.von && p.nach ? `${p.von} → ${p.nach}` : p.art;
    this.$("gc-status").textContent = p.auf_m == null ? "GEHZEIT OHNE STEIGUNGEN" : "GEHZEIT OHNE PAUSEN";
    this.$("gc-status").className = "gc-status";
    this.$("gc-addr").textContent = p.beschreibung || "";
    this.$("gc-hours").textContent = p.markierung ? `Markierung: ${p.markierung}` : "";
    this.$("gc-google").hidden = true;
  },

  ring(id, frac, value, label, warn = false) {
    const box = this.$(id);
    const r = 27, len = 2 * Math.PI * r;
    box.innerHTML = `<svg viewBox="0 0 64 64"><circle class="bg" cx="32" cy="32" r="${r}"/>` +
      `<circle class="fg${warn ? " warn" : ""}" cx="32" cy="32" r="${r}" stroke-dasharray="${len}" ` +
      `stroke-dashoffset="${len}" transform="rotate(-90 32 32)"/></svg><b></b><small></small>`;
    box.querySelector("b").textContent = value;
    box.querySelector("small").textContent = label;
    requestAnimationFrame(() => requestAnimationFrame(() => {
      box.querySelector(".fg").style.strokeDashoffset = String(len * (1 - frac));
    }));
  },

  /* ---------------------------------------------------------------- Fokus + Route */
  async requestFocus(nr) {
    this.localFocus = nr;
    this.focus(nr);
    try {
      await fetch(`/api/orte/fokus/${nr}`, { method: "POST", headers: { "X-Astra-Token": wsToken } });
    } catch { /* nur Anzeige */ }
  },

  focus(nr, quiet = false) {
    const p = this.data?.orte.find((o) => o.nr === nr);
    if (!p) return;
    this.data.fokus = nr;
    this.focusNr = nr;
    this.card(p);
    this.refreshMarkers();
    this.$(`geo-item-${nr}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    if (!this.viewer) return;
    const C = window.Cesium;
    this.stopOrbit();
    document.body.dataset.geoPhase = "focus";
    let pos = C.Cartesian3.fromDegrees(p.lon, p.lat, 0);
    const heading = C.Math.toRadians(25);
    let pitch = C.Math.toRadians(-32);
    let range = 520;
    if (p.linien) {   // Wanderweg: die ganze Tour im Bild, etwas steiler von oben
      const sphere = C.BoundingSphere.fromPoints(C.Cartesian3.fromDegreesArray(p.linien.flat(2)));
      pos = sphere.center;
      pitch = C.Math.toRadians(-52);
      range = Math.max(900, sphere.radius * 2.8);
    }
    if (quiet) {
      this.viewer.camera.lookAt(pos, new C.HeadingPitchRange(heading, pitch, range));
      this.viewer.camera.lookAtTransform(C.Matrix4.IDENTITY);
      this.startOrbit(pos, heading, pitch, range);
      return;
    }
    this.viewer.camera.flyToBoundingSphere(new C.BoundingSphere(pos, 40), {
      offset: new C.HeadingPitchRange(heading, pitch, range), duration: 3.2,
      easingFunction: C.EasingFunction.QUARTIC_IN_OUT,
      complete: () => this.startOrbit(pos, heading, pitch, range),
    });
  },

  startOrbit(pos, heading, pitch, range) {
    const C = window.Cesium;
    this.stopOrbit();
    let h = heading;
    let last = performance.now();
    const tick = () => {
      const now = performance.now();
      h += (now - last) / 1000 * C.Math.toRadians(3.2);   // langsame Kreisfahrt wie im Film
      last = now;
      this.viewer.camera.lookAt(pos, new C.HeadingPitchRange(h, pitch, range));
    };
    this.orbit = this.viewer.clock.onTick.addEventListener(tick);
  },

  stopOrbit() {
    if (this.orbit) {
      this.orbit();
      this.orbit = null;
      this.viewer?.camera.lookAtTransform(window.Cesium.Matrix4.IDENTITY);
    }
  },

  route(msg) {
    const p = this.data?.orte.find((o) => o.nr === msg.nr);
    if (!p) return;
    this.data.route = { ...msg, quiet: undefined };
    this.focusNr = msg.nr;
    this.data.fokus = msg.nr;
    this.card(p);
    this.refreshMarkers();
    const mins = Math.max(1, Math.round(msg.dauer_s / 60));
    const label = mins >= 60 ? `${Math.floor(mins / 60)} H ${mins % 60} MIN` : `${mins} MIN`;
    const mode = { auto: "AUTO", fuss: "ZU FUSS", rad: "RAD" }[msg.modus] || "AUTO";
    this.$("geo-route-time").textContent = label;
    this.$("geo-route-info").textContent =
      `${mode} · ${(msg.distanz_m / 1000).toFixed(1).replace(".", ",")} KM · ${p.name.toUpperCase()}`;
    this.$("geo-route").hidden = false;
    this.$("geo-badge").textContent = label;
    if (!this.viewer || !msg.linie?.length) return;
    const C = window.Cesium;
    this.stopOrbit();
    if (this.routeEntity) this.routeEntity.forEach((e) => this.viewer.entities.remove(e));
    const positions = C.Cartesian3.fromDegreesArray(msg.linie.flat());
    const ground = !!this.terrain;
    this.routeEntity = [
      this.viewer.entities.add({ polyline: { positions, width: 14, clampToGround: ground,
        material: new C.PolylineGlowMaterialProperty({ glowPower: 0.3, taperPower: 1, color: this.color(0.9) }) } }),
      this.viewer.entities.add({ polyline: { positions, width: 3.5, clampToGround: ground,
        material: C.Color.fromCssColorString(this.css("--accent")).withAlpha(0.95) } }),
    ];
    this.routeMid = positions[Math.floor(positions.length / 2)];
    document.body.dataset.geoPhase = "route";
    // Start, Route und Ziel ganz im Bild
    const sphere = C.BoundingSphere.fromPoints([...positions, C.Cartesian3.fromDegrees(p.lon, p.lat, 0)]);
    const opts = { offset: new C.HeadingPitchRange(C.Math.toRadians(10), C.Math.toRadians(-58),
                                                   Math.max(900, sphere.radius * 3.0)) };
    if (msg.quiet) {
      this.viewer.camera.viewBoundingSphere(sphere, opts.offset);
      this.viewer.camera.lookAtTransform(C.Matrix4.IDENTITY);
    } else {
      this.viewer.camera.flyToBoundingSphere(sphere, { ...opts, duration: 2.8 });
    }
  },

  placeBadge() {
    const badge = this.$("geo-badge");
    if (!this.routeMid || this.$("geo").hidden) { badge.hidden = true; return; }
    const xy = window.Cesium.SceneTransforms.worldToWindowCoordinates(this.viewer.scene, this.routeMid);
    if (!xy) { badge.hidden = true; return; }
    badge.hidden = false;
    badge.style.transform = `translate(${Math.round(xy.x)}px, ${Math.round(xy.y)}px) translate(-50%, -140%)`;
  },

  /* ---------------------------------------------------------------- Ansicht */
  isOpen() { return document.body.classList.contains("geo"); },

  open() {
    if (this.isOpen()) return;
    if (Research.isOpen()) Research.close();
    if (Holo.isOpen()) Holo.close();
    const enter = () => document.body.classList.add("geo");
    Research.moveOrb(enter);
    this.$("geo").hidden = false;
    if (this.viewer) this.viewer.useDefaultRenderLoop = true;
  },

  close() {
    if (!this.isOpen()) return false;
    this.stopOrbit();
    const leave = () => document.body.classList.remove("geo", "geo-busy");
    Research.moveOrb(leave);
    this.$("geo").hidden = true;
    this.$("geo-badge").hidden = true;
    if (this.viewer) this.viewer.useDefaultRenderLoop = false;   // GPU schonen
    return true;
  },

  /* „schließ die Karte“ / „zeig die Karte wieder“ – ohne KI, auch für andere Fenster */
  command(action) {
    const say = (t) => { addMsg("system", t); speak(t); };
    const post = (path) => fetch(path, { method: "POST", headers: { "X-Astra-Token": wsToken } }).catch(() => {});
    if (action === "close") {
      if (this.close()) { addMsg("system", "Karte geschlossen"); speak("Okay."); post("/api/orte/close"); }
      else say("Es ist gerade keine Karte offen.");
      return true;
    }
    if (this.isOpen()) return true;
    if (this.data) { this.results(this.data, true); post("/api/orte/reopen"); say("Hier ist die Karte wieder."); }
    else say("Ich habe noch keine Suche. Sag zum Beispiel: Such mir Restaurants in der Nähe.");
    return true;
  },

  async restore() {
    try {
      const data = await (await fetch("/api/orte/current")).json();
      if (!data) return;
      this.data = data;
      this.id = data.id;
      if (data.offen) this.results(data, true);
    } catch { /* Server noch nicht bereit */ }
  },

  /* ---------------------------------------------------------------- Hilfen */
  compact(n) {
    return n >= 10000 ? `${Math.round(n / 1000)}K` : n >= 1000 ? `${(n / 1000).toFixed(1).replace(".", ",")}K` : String(n);
  },
  haversine(lat1, lon1, lat2, lon2) {
    const r = 6371000, rad = Math.PI / 180;
    const a = Math.sin((lat2 - lat1) * rad / 2) ** 2 +
      Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin((lon2 - lon1) * rad / 2) ** 2;
    return 2 * r * Math.asin(Math.sqrt(a));
  },
  hours(s) { const m = Math.round(s / 60); return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`; },
  dist(m) { return m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toFixed(1).replace(".", ",")} km`; },
  coordText(c) {
    if (!c) return "";
    const lat = `${Math.abs(c.lat).toFixed(4)}°${c.lat >= 0 ? "N" : "S"}`;
    const lon = `${Math.abs(c.lon).toFixed(4)}°${c.lon >= 0 ? "E" : "W"}`;
    return `${lat}  ${lon}`;
  },
};

// Erkennt „schließ die Karte“, „Karte zu“, „zeig die Karte wieder“ usw. (nur ganze Sätze)
function mapCommand(text) {
  // „Astra, schließ die Karte“ und „Hast du es? Schließ die Karte.“: Aktivierungswort und
  // Füllwörter weg (commandText), notfalls zählt nur der letzte Satz
  const clean = (x) => (typeof commandText === "function" ? commandText(x)
    : x.toLowerCase().replace(/[.,!?;:„“"']/g, " ").replace(/\s+/g, " ").trim());
  const whole = mapCommandOf(clean(text));
  if (whole) return whole;
  const parts = String(text || "").split(/(?<=[.!?])\s+/).filter((x) => x.trim());
  return parts.length > 1 ? mapCommandOf(clean(parts[parts.length - 1])) : null;
}

function mapCommandOf(t) {
  if (!t || t.length > 60) return null;
  const obj = "(die |den |das )?(karte|wanderkarte|landkarte|map|globus|kartenansicht|route|suche)";
  const tail = "( bitte| wieder| jetzt| zu)*";
  const close = [
    new RegExp(`^(bitte )?(schließ|schliess|schließe|schliesse|beende|versteck|verstecke|mach) ${obj}${tail}$`),
    new RegExp(`^(bitte )?(schließ|schliess|schließe|schliesse|beende|versteck|verstecke) (wieder )?${obj}${tail}$`),
    new RegExp(`^(bitte )?(mach|blende) ${obj} (wieder )?(zu|aus|weg)${tail}$`),
    new RegExp(`^${obj} (wieder )?(zu|zumachen|weg|aus|schließen|schliessen|beenden|ausblenden|verstecken)${tail}$`),
    new RegExp(`^(okay |ok |danke )?weg mit ${obj}${tail}$`),
  ];
  const open = [
    new RegExp(`^(bitte )?(zeig|zeige|öffne|oeffne|hol) (mir )?(wieder )?${obj}${tail}( wieder)?( her)?$`),
    new RegExp(`^(bitte )?(mach|blende) ${obj} (wieder )?(auf|ein)${tail}$`),
  ];
  if (close.some((r) => r.test(t))) return "close";
  if (open.some((r) => r.test(t)) && !/route/.test(t)) return "open";
  return null;
}

window.Geo = Geo;
window.mapCommand = mapCommand;
