#!/usr/bin/env python3
"""Erzeugt alle Grafiken von A.S.T.R.A in mehreren Farbvarianten.

    python scripts/generate_assets.py           # SVGs + HUD-Farbthemen + HUD-Kern
    python scripts/generate_assets.py --png     # zusätzlich PNGs + Farbübersicht

Benötigt:  pip install fonttools            (Schriften -> SVG-Pfade)
Für --png: pip install playwright && playwright install chromium

Stil: leuchtender HUD-Ring mit dunklem Kern, darüber der weiße Pinsel-
Schriftzug "ASTRA", rundherum verstreute HUD-Elemente (Skalen, Bögen, Mini-Texte).

Eigene Farbe hinzufügen: unten in PALETTES einen Eintrag ergänzen und das
Skript erneut ausführen – Logos, Icons, Wallpaper UND das Web-HUD-Thema
werden automatisch erzeugt.

Alle Schriften werden in echte Vektorpfade umgewandelt, die SVGs sehen also
überall gleich aus – auch ohne installierte Schriften oder Internet.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
FONTS = ASSETS / "fonts"
STATIC = ROOT / "astra" / "web" / "static"

BRUSH_FONT = FONTS / "PermanentMarker-Regular.ttf"   # Pinsel-Schriftzug
TECH_FONT = FONTS / "Orbitron-Bold.ttf"              # kleine HUD-Texte

# Standardfarbe von ASTRA (Favicon des HUD, Vorgabe in config.yaml -> web.theme)
DEFAULT_THEME = "violett"

PALETTES: dict[str, dict[str, str]] = {
    "cyan":    {"label": "Cyan (Klassisch)", "primary": "#19F0E6", "secondary": "#0A8FA8", "accent": "#C9FFFB", "bg": "#03080B", "bg2": "#0A1C22"},
    "gold":    {"label": "Gold",             "primary": "#FFC233", "secondary": "#E0661A", "accent": "#FFEFC2", "bg": "#0B0703", "bg2": "#241707"},
    "violett": {"label": "Violett",          "primary": "#B47CFF", "secondary": "#6A35E8", "accent": "#EBDDFF", "bg": "#07040C", "bg2": "#1A0F2E"},
    "rot":     {"label": "Rot",              "primary": "#FF3D52", "secondary": "#B3122C", "accent": "#FFD0D5", "bg": "#0C0304", "bg2": "#26080D"},
    "smaragd": {"label": "Smaragd",          "primary": "#2BFF9E", "secondary": "#0B9E6A", "accent": "#D1FFEA", "bg": "#030B07", "bg2": "#082418"},
    "eis":     {"label": "Eis / Silber",     "primary": "#DCEBFF", "secondary": "#7F9CC4", "accent": "#FFFFFF", "bg": "#05070B", "bg2": "#131B27"},
    "magenta": {"label": "Magenta",          "primary": "#FF4FD8", "secondary": "#9B2BE8", "accent": "#FFD8F6", "bg": "#0B030C", "bg2": "#250A29"},
}

# Für das Web-HUD: Farben als CSS-Variablen -> Thema lässt sich live umschalten
CSS_VARS = {k: f"var(--{k})" for k in ("primary", "secondary", "accent", "bg", "bg2")}


# ============================================================ Schrift -> Pfad
class FontPaths:
    def __init__(self, path: Path):
        from fontTools.ttLib import TTFont

        self.font = TTFont(str(path))
        self.glyphs = self.font.getGlyphSet()
        self.cmap = self.font.getBestCmap()
        self.upm = self.font["head"].unitsPerEm

    def width(self, text: str, size: float, spacing: float = 0) -> float:
        scale = size / self.upm
        total = sum(self.glyphs[self.cmap.get(ord(ch), ".notdef")].width for ch in text) * scale
        return total + spacing * max(len(text) - 1, 0)

    def path(self, text: str, size: float, x: float, y: float,
             anchor: str = "start", spacing: float = 0) -> str:
        from fontTools.pens.svgPathPen import SVGPathPen
        from fontTools.pens.transformPen import TransformPen

        scale = size / self.upm
        w = self.width(text, size, spacing)
        if anchor == "middle":
            x -= w / 2
        elif anchor == "end":
            x -= w
        pen = SVGPathPen(self.glyphs, ntos=lambda v: f"{v:.1f}")
        cursor = x
        for ch in text:
            glyph = self.glyphs[self.cmap.get(ord(ch), ".notdef")]
            glyph.draw(TransformPen(pen, (scale, 0, 0, -scale, cursor, y)))
            cursor += glyph.width * scale + spacing
        return pen.getCommands()


def arc_text(font: "FontPaths", text: str, cx: float, cy: float, r: float, center_deg: float,
             size: float, spacing: float = 0, style: str = "") -> str:
    """Schrift, die sich an einen Kreis anschmiegt: jeder Buchstabe wird einzeln auf
    den Bogen gesetzt und entlang der Rundung gedreht.

    center_deg: Mitte des Texts in Grad (0 = rechts, 90 = unten, SVG-Richtung).
    In der unteren Kreishälfte läuft der Text andersherum, damit er nicht auf dem
    Kopf steht – er bleibt dabei innen lesbar von links nach rechts.
    """
    bottom = 0 < center_deg % 360 < 180
    total = font.width(text, size, spacing)
    span = math.degrees(total / r)
    start = center_deg + span / 2 if bottom else center_deg - span / 2
    out, cursor = [], 0.0
    for ch in text:
        w = font.width(ch, size)
        if ch.strip():
            off = math.degrees((cursor + w / 2) / r)
            a = start - off if bottom else start + off
            x, y = pol(cx, cy, r, a)
            rot = a - 90 if bottom else a + 90
            d = font.path(ch, size, 0, size * 0.35, anchor="middle")
            out.append(f'<path d="{d}" transform="translate({x:.2f},{y:.2f}) rotate({rot:.2f})"/>')
        cursor += w + spacing
    return f'<g {style}>{"".join(out)}</g>'


@lru_cache(maxsize=None)
def brush() -> FontPaths:
    return FontPaths(BRUSH_FONT)


@lru_cache(maxsize=None)
def tech() -> FontPaths:
    return FontPaths(TECH_FONT)


# ============================================================ Geometrie
def pol(cx: float, cy: float, r: float, deg: float) -> tuple[float, float]:
    a = math.radians(deg)
    return cx + r * math.cos(a), cy + r * math.sin(a)


def arc(cx: float, cy: float, r: float, start: float, end: float) -> str:
    x1, y1 = pol(cx, cy, r, start)
    x2, y2 = pol(cx, cy, r, end)
    large = 1 if (end - start) % 360 > 180 else 0
    return f"M{x1:.2f},{y1:.2f} A{r:.2f},{r:.2f} 0 {large} 1 {x2:.2f},{y2:.2f}"


def ticks(cx, cy, r1, r2, count, ranges=None, long_every=0, long_extra=0.0) -> str:
    """Skalenstriche; `ranges` = Liste (start, ende) in Grad, in denen Striche erscheinen."""
    out = []
    for i in range(count):
        deg = i * 360 / count
        if ranges and not any(a <= deg <= b for a, b in ranges):
            continue
        extra = long_extra if long_every and i % long_every == 0 else 0
        x1, y1 = pol(cx, cy, r1 - extra, deg)
        x2, y2 = pol(cx, cy, r2, deg)
        out.append(f"M{x1:.1f},{y1:.1f}L{x2:.1f},{y2:.1f}")
    return "".join(out)


def splatter(cx: float, cy: float, S, size: float) -> str:
    """Farbspritzer und Tropfen rund um den Pinsel-Schriftzug (fest verteilt, nicht zufällig)."""
    out = []
    # Spritzer: (x-Versatz, y-Versatz, Radius) relativ zur Mitte, in Einheiten des 512er-Rasters
    for dx, dy, r in ((-150, -34, 3.2), (-138, -46, 1.8), (-160, -20, 1.4), (142, -40, 2.6),
                      (156, -52, 1.6), (150, 30, 2.2), (164, 18, 1.2), (-120, 44, 1.8),
                      (-96, 54, 1.2), (60, -58, 1.6), (78, -66, 1.0), (-40, 58, 1.4)):
        x, y, rr = cx + S(dx), cy + S(dy), S(r)
        out.append(f"M{x - rr:.1f},{y:.1f}a{rr:.1f},{rr:.1f} 0 1 0 {2 * rr:.1f},0a{rr:.1f},{rr:.1f} 0 1 0 {-2 * rr:.1f},0Z")
    # Tropfen: schmale, nach unten auslaufende Striche unter einzelnen Buchstaben
    base = cy + size * 0.36
    for dx, length, w in ((-92, 26, 3.0), (-14, 18, 2.4), (70, 32, 3.2)):
        x, y0, ww, ln = cx + S(dx), base - S(4), S(w), S(length)
        out.append(f"M{x - ww:.1f},{y0:.1f}L{x + ww:.1f},{y0:.1f}L{x + ww * 0.45:.1f},{y0 + ln:.1f}"
                   f"Q{x:.1f},{y0 + ln + ww * 1.6:.1f} {x - ww * 0.45:.1f},{y0 + ln:.1f}Z")
    return "".join(out)


def st(**kw: object) -> str:
    """Farben/Striche als style-Attribut (funktioniert mit Hex UND CSS-Variablen)."""
    return 'style="' + ";".join(f"{k.replace('_', '-')}:{v}" for k, v in kw.items()) + '"'


# ============================================================ Das Emblem
def defs(p: dict[str, str], uid: str, s: float = 1.0) -> str:
    return f"""
  <defs>
    <linearGradient id="ring-{uid}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" {st(stop_color=p['accent'])}/>
      <stop offset="0.35" {st(stop_color=p['primary'])}/>
      <stop offset="0.7" {st(stop_color=p['primary'])}/>
      <stop offset="1" {st(stop_color=p['secondary'])}/>
    </linearGradient>
    <radialGradient id="disc-{uid}" cx="0.5" cy="0.5" r="0.5">
      <stop offset="0" {st(stop_color=p['bg2'])}/>
      <stop offset="0.85" {st(stop_color=p['bg'])}/>
      <stop offset="1" {st(stop_color=p['bg2'])}/>
    </radialGradient>
    <radialGradient id="bg-{uid}" cx="0.5" cy="0.45" r="0.75">
      <stop offset="0" {st(stop_color=p['bg2'])}/>
      <stop offset="1" {st(stop_color=p['bg'])}/>
    </radialGradient>
    <filter id="glow-{uid}" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="{3 * s:.2f}" result="b"/>
      <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
    <filter id="haze-{uid}" x="-50%" y="-50%" width="200%" height="200%">
      <feGaussianBlur stdDeviation="{16 * s:.2f}"/>
    </filter>
    <filter id="rough-{uid}" x="-10%" y="-20%" width="120%" height="140%">
      <feTurbulence type="fractalNoise" baseFrequency="{0.22 / max(s, 0.3):.3f}" numOctaves="3" seed="7" result="n"/>
      <feDisplacementMap in="SourceGraphic" in2="n" scale="{4.2 * s:.2f}" xChannelSelector="R" yChannelSelector="G"/>
    </filter>
  </defs>"""


def emblem(p: dict[str, str], uid: str, cx: float = 256, cy: float = 256, s: float = 1.0,
           animate: bool = False, word: str = "ASTRA") -> str:
    """Leuchtender HUD-Ring mit Pinsel-Schriftzug.

    animate=True  -> Ringe drehen sich (SVG-Animation, z. B. für assets/hud)
    Die Gruppen tragen außerdem CSS-Klassen (spin-a, spin-b, …), damit das
    Web-HUD die Animation je nach Zustand (hört zu / denkt nach) ändern kann.
    """
    def S(v: float) -> float:
        return v * s

    def spin(dur: float, reverse: bool = False) -> str:
        if not animate:
            return ""
        to = -360 if reverse else 360
        return (f'<animateTransform attributeName="transform" type="rotate" from="0 {cx} {cy}" '
                f'to="{to} {cx} {cy}" dur="{dur}s" repeatCount="indefinite"/>')

    pr, sc, ac = p["primary"], p["secondary"], p["accent"]
    t = tech()

    # Mini-Texte entlang der Ringe (wie auf echten HUDs)
    labels = []
    for text, deg, r, size in (("A.S.T.R.A // CORE 01", -56, 233, 10),
                               ("SYS.ONLINE  98.7", 126, 233, 9.5),
                               ("NEURAL LINK", 206, 206, 8)):
        # gebogen: die Buchstaben folgen der Rundung des Rings
        labels.append(arc_text(t, text, cx, cy, S(r), deg, S(size), spacing=S(1.6),
                               style=st(fill=ac, opacity=0.9)))

    # kleine Rechteck-Marker außen
    markers = []
    for deg in (12, 100, 172, 262, 300):
        x, y = pol(cx, cy, S(222), deg)
        markers.append(f'<rect x="{-S(5):.1f}" y="{-S(1.8):.1f}" width="{S(10):.1f}" height="{S(3.6):.1f}" '
                       f'transform="translate({x:.1f},{y:.1f}) rotate({deg:.1f})" {st(fill=pr, opacity=0.85)}/>')

    # Schriftzug (Pinsel), ragt leicht über den Ring
    size = 100.0 * S(286) / brush().width(word, 100.0)
    word_d = brush().path(word, size, cx, cy + size * 0.36, anchor="middle")
    word_tf = f"rotate(-7 {cx} {cy}) translate({cx:.1f},{cy:.1f}) skewX(-8) translate({-cx:.1f},{-cy:.1f})"
    word_fx = splatter(cx, cy, S, size)

    # Gradzahlen rund um den Ring (000, 030, …) – wie auf einem Peilring
    degrees = []
    for deg in range(0, 360, 30):
        degrees.append(arc_text(t, f"{deg:03d}", cx, cy, S(197), deg - 90, S(6.5), spacing=S(0.8),
                                style=st(fill=ac, opacity=0.55)))

    # Doppelklammern an den vier Diagonalen
    frame = []
    for deg in (45, 135, 225, 315):
        x, y = pol(cx, cy, S(214), deg)
        for off in (-S(3.2), S(3.2)):
            frame.append(f'<rect x="{off - S(1.1):.1f}" y="{-S(6):.1f}" width="{S(2.2):.1f}" height="{S(12):.1f}" '
                         f'transform="translate({x:.1f},{y:.1f}) rotate({deg + 90:.1f})" {st(fill=ac, opacity=0.8)}/>')

    return f"""
  <g class="astra-emblem">
    <circle class="halo" cx="{cx}" cy="{cy}" r="{S(150)}" {st(fill="none", stroke=pr, stroke_width=S(46), opacity=0.35)} filter="url(#haze-{uid})"/>

    <g class="spin-a" filter="url(#glow-{uid})">
      <path d="{ticks(cx, cy, S(212), S(220), 180, [(195, 255), (275, 345), (15, 75), (105, 165)], 5, S(5))}" {st(stroke=pr, stroke_width=S(1.4), opacity=0.7, fill="none")}/>
      <path d="{arc(cx, cy, S(229), 200, 250)}" {st(stroke=pr, stroke_width=S(1.5), fill="none", opacity=0.55)}/>
      <path d="{arc(cx, cy, S(229), 20, 70)}" {st(stroke=pr, stroke_width=S(1.5), fill="none", opacity=0.55)}/>
      {''.join(markers)}
      {''.join(labels)}
      {spin(90)}
    </g>
    <g class="spin-b" filter="url(#glow-{uid})">
      <path d="{arc(cx, cy, S(246), -78, -30)}" {st(stroke=pr, stroke_width=S(5), fill="none", stroke_linecap="round")}/>
      <path d="{arc(cx, cy, S(246), -26, -20)}" {st(stroke=ac, stroke_width=S(5), fill="none", stroke_linecap="round")}/>
      <path d="{arc(cx, cy, S(246), 112, 140)}" {st(stroke=pr, stroke_width=S(3), fill="none", opacity=0.7, stroke_linecap="round")}/>
      <path d="{arc(cx, cy, S(200), 170, 190)}" {st(stroke=pr, stroke_width=S(6), fill="none")}/>
      <path d="{arc(cx, cy, S(200), -10, 10)}" {st(stroke=pr, stroke_width=S(6), fill="none")}/>
      {spin(24)}
    </g>
    <g class="spin-c">
      <circle cx="{cx}" cy="{cy}" r="{S(188)}" {st(fill="none", stroke=sc, stroke_width=S(1.2), stroke_dasharray=f"{S(2):.1f} {S(5):.1f}", opacity=0.9)}/>
      <circle cx="{cx}" cy="{cy}" r="{S(180)}" {st(fill="none", stroke=pr, stroke_width=S(0.8), opacity=0.45)}/>
      {''.join(degrees)}
      {spin(40, reverse=True)}
    </g>
    <g class="frame">{''.join(frame)}</g>

    <g class="core-ring">
      <circle cx="{cx}" cy="{cy}" r="{S(150)}" {st(fill="none", stroke=pr, stroke_width=S(34), opacity=0.5)} filter="url(#haze-{uid})"/>
      <circle cx="{cx}" cy="{cy}" r="{S(150)}" fill="none" stroke="url(#ring-{uid})" stroke-width="{S(18):.1f}" opacity="0.9"/>
      <circle cx="{cx}" cy="{cy}" r="{S(150)}" {st(fill="none", stroke=ac, stroke_width=S(4), opacity=0.95)} filter="url(#glow-{uid})"/>
      <circle cx="{cx}" cy="{cy}" r="{S(166)}" {st(fill="none", stroke=ac, stroke_width=S(1.4), opacity=0.85)}/>
      <path d="{arc(cx, cy, S(172), 150, 210)}" {st(stroke=pr, stroke_width=S(3), fill="none", opacity=0.9)}/>
      <path d="{arc(cx, cy, S(172), -30, 30)}" {st(stroke=pr, stroke_width=S(3), fill="none", opacity=0.9)}/>
      <circle cx="{cx}" cy="{cy}" r="{S(136)}" {st(fill="none", stroke=ac, stroke_width=S(1.4), opacity=0.85)}/>
      <path d="{ticks(cx, cy, S(141), S(159), 96)}" {st(stroke=p['bg'], stroke_width=S(1.3), opacity=0.45, fill="none")}/>
      <path d="{ticks(cx, cy, S(124), S(131), 120, [(20, 160)])}" {st(stroke=pr, stroke_width=S(1.6), opacity=0.8, fill="none")}/>
    </g>

    <circle cx="{cx}" cy="{cy}" r="{S(133)}" fill="url(#disc-{uid})"/>
    <g class="spin-d">
      <circle cx="{cx}" cy="{cy}" r="{S(118)}" {st(fill="none", stroke=pr, stroke_width=S(1), stroke_dasharray=f"{S(1):.1f} {S(4):.1f}", opacity=0.5)}/>
      <path d="{arc(cx, cy, S(108), 200, 260)}" {st(stroke=pr, stroke_width=S(2), fill="none", opacity=0.6)}/>
      <path d="{arc(cx, cy, S(108), 20, 80)}" {st(stroke=pr, stroke_width=S(2), fill="none", opacity=0.6)}/>
      {spin(16)}
    </g>
    <g class="crosshair">
      <path d="M{cx - S(126):.1f},{cy} H{cx - S(44):.1f} M{cx + S(44):.1f},{cy} H{cx + S(126):.1f} M{cx},{cy - S(126):.1f} V{cy - S(44):.1f} M{cx},{cy + S(44):.1f} V{cy + S(126):.1f}" {st(stroke=ac, stroke_width=S(0.9), opacity=0.3, fill="none")}/>
      <path d="{arc(cx, cy, S(96), 250, 290)}" {st(stroke=ac, stroke_width=S(1.4), fill="none", opacity=0.55)}/>
      <path d="{arc(cx, cy, S(96), 70, 110)}" {st(stroke=ac, stroke_width=S(1.4), fill="none", opacity=0.55)}/>
    </g>

    <g class="word" transform="{word_tf}">
      <path d="{word_d}" {st(fill=pr, opacity=0.9)} filter="url(#haze-{uid})"/>
      <path d="{word_d}" fill="#FFFFFF" filter="url(#rough-{uid})"/>
      <path d="{word_fx}" fill="#FFFFFF" opacity="0.9" filter="url(#rough-{uid})"/>
    </g>
  </g>"""


# ============================================================ Grafiken
def svg_logo(name: str, p: dict[str, str]) -> str:
    uid = f"logo-{name}"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">
  <title>A.S.T.R.A Logo – {p['label']}</title>{defs(p, uid)}{emblem(p, uid)}
</svg>
"""


def svg_icon(name: str, p: dict[str, str]) -> str:
    uid = f"icon-{name}"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">
  <title>A.S.T.R.A App-Icon – {p['label']}</title>{defs(p, uid, 0.92)}
  <rect width="512" height="512" rx="112" fill="url(#bg-{uid})"/>
  <rect x="5" y="5" width="502" height="502" rx="107" {st(fill="none", stroke=p['primary'], stroke_width=3, opacity=0.3)}/>
  {emblem(p, uid, 256, 256, 0.92)}
</svg>
"""


def svg_orb(name: str, p: dict[str, str]) -> str:
    uid = f"orb-{name}"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="600" height="600">
  <title>A.S.T.R.A HUD-Kern (animiert) – {p['label']}</title>{defs(p, uid)}
  <rect width="512" height="512" fill="url(#bg-{uid})"/>
  {emblem(p, uid, animate=True)}
</svg>
"""


def svg_banner(name: str, p: dict[str, str]) -> str:
    uid = f"banner-{name}"
    w, h = 1600, 420
    word = brush().path("ASTRA", 190, 470, 250)
    tag = tech().path("ADVANCED SYSTEM FOR TACTICAL REASONING & ASSISTANCE", 17, 478, 318, spacing=4.2)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
  <title>A.S.T.R.A Banner – {p['label']}</title>{defs(p, uid, 0.7)}
  <rect width="{w}" height="{h}" fill="url(#bg-{uid})"/>
  {emblem(p, uid, 225, 210, 0.74)}
  <g transform="rotate(-3 800 220)">
    <path d="{word}" {st(fill=p['primary'], opacity=0.8)} filter="url(#haze-{uid})"/>
    <path d="{word}" fill="#FFFFFF" filter="url(#rough-{uid})"/>
  </g>
  <path d="{tag}" {st(fill=p['accent'], opacity=0.8)}/>
  <path d="M478,345 L1500,345" {st(stroke=p['primary'], stroke_width=2, opacity=0.6)}/>
  <path d="M1500,345 L1530,330 L1560,330" {st(stroke=p['primary'], stroke_width=2, fill="none", opacity=0.6)}/>
  <circle cx="1560" cy="330" r="4" {st(fill=p['accent'])}/>
</svg>
"""


def svg_wallpaper(name: str, p: dict[str, str]) -> str:
    uid = f"wall-{name}"
    w, h = 1920, 1080
    cx, cy = w / 2, h / 2 - 20
    t = tech()
    corner = "".join(
        f'<path d="{t.path(text, 15, x, y, anchor=a, spacing=4)}"/>'
        for text, x, y, a in (("SYS.STATUS // ONLINE", 64, 76, "start"), ("CORE // ONLINE", 64, 104, "start"),
                              ("NEURAL LINK // STABLE", w - 64, 76, "end"), ("VOICE // READY", w - 64, 104, "end"),
                              ("A.S.T.R.A  v0.1", 64, h - 64, "start"), ("ALL SYSTEMS NOMINAL", w - 64, h - 64, "end"))
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
  <title>A.S.T.R.A Wallpaper – {p['label']}</title>{defs(p, uid, 1.7)}
  <rect width="{w}" height="{h}" fill="url(#bg-{uid})"/>
  <g {st(stroke=p['primary'], opacity=0.25, fill="none", stroke_width=1.2)}>
    <path d="{arc(cx, cy, 470, 195, 255)}"/><path d="{arc(cx, cy, 470, 15, 75)}"/>
    <path d="{ticks(cx, cy, 500, 508, 240, [(280, 340), (100, 160)])}"/>
  </g>
  {emblem(p, uid, cx, cy, 1.7)}
  <g {st(fill=p['primary'], opacity=0.6)}>{corner}</g>
  <g {st(stroke=p['primary'], stroke_width=2.5, fill="none", opacity=0.55)}>
    <path d="M30,150 L30,30 L150,30"/><path d="M{w - 30},150 L{w - 30},30 L{w - 150},30"/>
    <path d="M30,{h - 150} L30,{h - 30} L150,{h - 30}"/><path d="M{w - 30},{h - 150} L{w - 30},{h - 30} L{w - 150},{h - 30}"/>
  </g>
</svg>
"""


def svg_web_orb() -> str:
    """HUD-Kern fürs Web-HUD: Farben als CSS-Variablen, Animation per CSS."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" class="orb-svg">'
            f'{defs(CSS_VARS, "web")}{emblem(CSS_VARS, "web")}\n</svg>\n')


def themes_css() -> str:
    parts = ["/* Automatisch erzeugt von scripts/generate_assets.py – nicht von Hand ändern. */\n"]
    for name, p in PALETTES.items():
        parts.append(
            f':root[data-theme="{name}"] {{\n'
            f"  --primary: {p['primary']};\n  --secondary: {p['secondary']};\n"
            f"  --accent: {p['accent']};\n  --bg: {p['bg']};\n  --bg2: {p['bg2']};\n}}\n"
        )
    return "\n".join(parts)


def preview_html() -> str:
    cards = []
    for name, p in PALETTES.items():
        cards.append(f"""
      <div class="card" style="--p:{p['primary']};--b:{p['bg']};--b2:{p['bg2']};--a:{p['accent']}">
        <img class="logo" src="../logo/astra-logo-{name}.svg">
        <img class="icon" src="../icon/astra-icon-{name}.svg">
        <div class="name">{p['label']}</div>
        <div class="code">{name}</div>
        <div class="sw"><i style="background:{p['primary']}"></i><i style="background:{p['secondary']}"></i><i style="background:{p['accent']}"></i></div>
      </div>""")
    return f"""<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">
<style>
  @font-face {{ font-family: Orbitron; src: url(../fonts/Orbitron-Bold.ttf); }}
  body {{ margin:0; background:#04070a; font-family:Orbitron, sans-serif; color:#dfe8f5; width:1800px; }}
  h1 {{ letter-spacing:10px; text-align:center; margin:40px 0 4px; font-size:40px; }}
  p.sub {{ text-align:center; opacity:.55; letter-spacing:5px; margin:0 0 30px; font-size:14px; }}
  .grid {{ display:grid; grid-template-columns:repeat(4, 1fr); gap:28px; padding:0 48px 48px; }}
  .card {{ background:radial-gradient(circle at 50% 35%, var(--b2), var(--b)); border:1px solid color-mix(in srgb, var(--p) 35%, transparent);
          border-radius:22px; padding:20px; text-align:center; position:relative; box-shadow:0 0 40px color-mix(in srgb, var(--p) 12%, transparent); }}
  .logo {{ width:300px; height:300px; }}
  .icon {{ width:64px; height:64px; position:absolute; right:16px; top:16px; }}
  .name {{ font-size:20px; color:var(--a); letter-spacing:3px; margin-top:4px; }}
  .code {{ opacity:.55; font-size:13px; letter-spacing:3px; margin-top:4px; }}
  .sw {{ display:flex; justify-content:center; gap:10px; margin-top:12px; }}
  .sw i {{ width:46px; height:12px; border-radius:6px; display:block; }}
  .banner {{ display:flex; flex-direction:column; justify-content:center; gap:14px; }}
  .banner img {{ width:100%; border-radius:12px; }}
</style></head><body>
<h1>A.S.T.R.A</h1><p class="sub">FARBVARIANTEN · LOGO &amp; APP-ICON</p>
<div class="grid">{''.join(cards)}
  <div class="card banner" style="--p:#19F0E6;--b:#03080B;--b2:#0A1C22">
    <img src="../banner/astra-banner-cyan.svg"><img src="../banner/astra-banner-gold.svg"><img src="../banner/astra-banner-violett.svg">
  </div>
</div></body></html>
"""


def render_pngs() -> None:
    """Rendert PNGs mit Playwright/Chromium (optional)."""
    from playwright.sync_api import sync_playwright

    png_dir = ASSETS / "png"
    png_dir.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        # Optional eigener Chrome/Chromium-Pfad: Umgebungsvariable ASTRA_CHROMIUM
        browser = pw.chromium.launch(executable_path=os.environ.get("ASTRA_CHROMIUM") or None)

        def shot(svg: Path, out: Path, w: int, h: int) -> None:
            page = browser.new_page(viewport={"width": w, "height": h})
            page.goto(svg.as_uri())
            page.wait_for_timeout(300)
            page.screenshot(path=str(out), omit_background=True)
            page.close()

        for name in PALETTES:
            shot(ASSETS / "icon" / f"astra-icon-{name}.svg", png_dir / f"astra-icon-{name}-512.png", 512, 512)
            shot(ASSETS / "logo" / f"astra-logo-{name}.svg", png_dir / f"astra-logo-{name}-512.png", 512, 512)
            shot(ASSETS / "wallpaper" / f"astra-wallpaper-{name}.svg",
                 png_dir / f"astra-wallpaper-{name}-1920x1080.png", 1920, 1080)
            shot(ASSETS / "banner" / f"astra-banner-{name}.svg", png_dir / f"astra-banner-{name}.png", 1600, 420)

        page = browser.new_page(viewport={"width": 1800, "height": 1000})
        page.goto((ASSETS / "vorschau" / "farbuebersicht.html").as_uri())
        page.wait_for_timeout(1000)
        page.screenshot(path=str(ASSETS / "vorschau" / "farbuebersicht.png"), full_page=True)
        browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--png", action="store_true", help="zusätzlich PNG-Dateien rendern")
    args = parser.parse_args()

    makers = {"logo": svg_logo, "icon": svg_icon, "hud": svg_orb,
              "banner": svg_banner, "wallpaper": svg_wallpaper}
    file_names = {"hud": "astra-orb"}
    count = 0
    for folder, maker in makers.items():
        out_dir = ASSETS / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        prefix = file_names.get(folder, f"astra-{folder}")
        for name, palette in PALETTES.items():
            (out_dir / f"{prefix}-{name}.svg").write_text(maker(name, palette), encoding="utf-8")
            count += 1

    # Web-HUD: Favicon, Farbthemen, HUD-Kern
    (STATIC / "favicon.svg").write_text(svg_icon(DEFAULT_THEME, PALETTES[DEFAULT_THEME]), encoding="utf-8")
    (STATIC / "themes.css").write_text(themes_css(), encoding="utf-8")
    (STATIC / "themes.json").write_text(json.dumps(
        [{"name": n, **p} for n, p in PALETTES.items()], ensure_ascii=False, indent=2), encoding="utf-8")
    (STATIC / "orb.svg").write_text(svg_web_orb(), encoding="utf-8")

    (ASSETS / "vorschau").mkdir(exist_ok=True)
    (ASSETS / "vorschau" / "farbuebersicht.html").write_text(preview_html(), encoding="utf-8")
    print(f"{count} SVG-Grafiken in {len(PALETTES)} Farben erzeugt -> {ASSETS}")

    if args.png:
        render_pngs()
        print("PNG-Dateien erzeugt -> assets/png und assets/vorschau/farbuebersicht.png")


if __name__ == "__main__":
    main()
