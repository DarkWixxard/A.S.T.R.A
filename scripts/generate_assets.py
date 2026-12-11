#!/usr/bin/env python3
"""Erzeugt alle Grafiken von A.S.T.R.A in mehreren Farbvarianten.

    python scripts/generate_assets.py           # nur SVGs + themes.css
    python scripts/generate_assets.py --png     # zusätzlich PNGs + Farbübersicht
                                                # (braucht: pip install playwright
                                                #  && playwright install chromium)

Eigene Farbe hinzufügen: unten in PALETTES einen Eintrag ergänzen und das
Skript erneut ausführen – Logos, Icons, Wallpaper UND das Web-HUD-Thema
werden automatisch erzeugt.
"""

from __future__ import annotations

import argparse
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
THEMES_CSS = ROOT / "astra" / "web" / "static" / "themes.css"

# name: (Anzeigename, Hauptfarbe, Zweitfarbe, Akzent/hell, Hintergrund dunkel, Hintergrund 2)
PALETTES: dict[str, dict[str, str]] = {
    "cyan":    {"label": "Cyan (Klassisch)", "primary": "#00E5FF", "secondary": "#0077FF", "accent": "#B8F7FF", "bg": "#020A12", "bg2": "#06202E"},
    "gold":    {"label": "Gold",             "primary": "#FFC233", "secondary": "#FF6A00", "accent": "#FFE9B0", "bg": "#0F0802", "bg2": "#2A1606"},
    "violett": {"label": "Violett",          "primary": "#B47CFF", "secondary": "#5B2BFF", "accent": "#E6D6FF", "bg": "#08040F", "bg2": "#1C0D33"},
    "rot":     {"label": "Rot",              "primary": "#FF3D52", "secondary": "#A3001F", "accent": "#FFC2C9", "bg": "#100204", "bg2": "#2C060C"},
    "smaragd": {"label": "Smaragd",          "primary": "#2BFF9E", "secondary": "#00996B", "accent": "#C4FFE4", "bg": "#020F09", "bg2": "#06291B"},
    "eis":     {"label": "Eis / Silber",     "primary": "#E6F2FF", "secondary": "#7F9CC4", "accent": "#FFFFFF", "bg": "#05080D", "bg2": "#141C29"},
    "magenta": {"label": "Magenta",          "primary": "#FF4FD8", "secondary": "#8A1FFF", "accent": "#FFD1F4", "bg": "#0E0310", "bg2": "#2A0830"},
}

FONT_IMPORT = (
    "@import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@500;700;900"
    "&amp;family=Rajdhani:wght@500;600&amp;display=swap');"
)
FONT_TITLE = "Orbitron, 'Segoe UI', 'Helvetica Neue', Arial, sans-serif"
FONT_TEXT = "Rajdhani, 'Segoe UI', 'Helvetica Neue', Arial, sans-serif"


# ----------------------------------------------------------------- Bausteine
def star_path(cx: float, cy: float, outer: float, inner: float, points: int = 4, rot: float = -90) -> str:
    """Stern mit `points` Spitzen (4 = funkelnder Stern – das "Astra"-Motiv)."""
    coords = []
    for i in range(points * 2):
        r = outer if i % 2 == 0 else inner
        a = math.radians(rot + i * 180 / points)
        coords.append(f"{cx + r * math.cos(a):.2f},{cy + r * math.sin(a):.2f}")
    return "M" + " L".join(coords) + " Z"


def ticks(cx: float, cy: float, r1: float, r2: float, count: int, long_every: int, long_extra: float,
          color: str, width: float = 2, opacity: float = 0.8) -> str:
    out = []
    for i in range(count):
        a = math.radians(i * 360 / count)
        extra = long_extra if i % long_every == 0 else 0
        x1, y1 = cx + (r1 - extra) * math.cos(a), cy + (r1 - extra) * math.sin(a)
        x2, y2 = cx + r2 * math.cos(a), cy + r2 * math.sin(a)
        out.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}"/>')
    return (f'<g stroke="{color}" stroke-width="{width}" stroke-linecap="round" '
            f'opacity="{opacity}">' + "".join(out) + "</g>")


def arc(cx: float, cy: float, r: float, start: float, end: float) -> str:
    a1, a2 = math.radians(start), math.radians(end)
    x1, y1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
    x2, y2 = cx + r * math.cos(a2), cy + r * math.sin(a2)
    large = 1 if (end - start) % 360 > 180 else 0
    return f"M{x1:.2f},{y1:.2f} A{r},{r} 0 {large} 1 {x2:.2f},{y2:.2f}"


def defs(p: dict[str, str], uid: str) -> str:
    return f"""
  <defs>
    <linearGradient id="grad-{uid}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{p['accent']}"/>
      <stop offset="0.45" stop-color="{p['primary']}"/>
      <stop offset="1" stop-color="{p['secondary']}"/>
    </linearGradient>
    <radialGradient id="core-{uid}" cx="0.5" cy="0.5" r="0.5">
      <stop offset="0" stop-color="{p['accent']}" stop-opacity="1"/>
      <stop offset="0.35" stop-color="{p['primary']}" stop-opacity="0.9"/>
      <stop offset="1" stop-color="{p['secondary']}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="bg-{uid}" cx="0.5" cy="0.45" r="0.75">
      <stop offset="0" stop-color="{p['bg2']}"/>
      <stop offset="1" stop-color="{p['bg']}"/>
    </radialGradient>
    <filter id="glow-{uid}" x="-50%" y="-50%" width="200%" height="200%">
      <feGaussianBlur stdDeviation="6" result="b"/>
      <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
    <filter id="softglow-{uid}" x="-50%" y="-50%" width="200%" height="200%">
      <feGaussianBlur stdDeviation="14"/>
    </filter>
  </defs>"""


def emblem(p: dict[str, str], uid: str, cx: float = 256, cy: float = 256, s: float = 1.0) -> str:
    """Das ASTRA-Emblem: Ringe + stilisiertes 'A' mit funkelndem Stern als Querstrich."""
    def S(v: float) -> float:
        return v * s

    apex_y = cy - S(122)
    base_y = cy + S(108)
    half = S(92)
    stroke = S(22)
    star = star_path(cx, cy + S(28), S(46), S(11))
    small_star = star_path(cx, apex_y - S(4), S(16), S(4))
    return f"""
  <g filter="url(#glow-{uid})">
    <circle cx="{cx}" cy="{cy}" r="{S(232)}" fill="none" stroke="{p['primary']}" stroke-width="{S(3)}" opacity="0.55"/>
    {ticks(cx, cy, S(206), S(218), 120, 10, S(8), p['primary'], S(2), 0.7)}
    <path d="{arc(cx, cy, S(188), -150, -30)}" fill="none" stroke="url(#grad-{uid})" stroke-width="{S(8)}" stroke-linecap="round"/>
    <path d="{arc(cx, cy, S(188), 30, 150)}" fill="none" stroke="url(#grad-{uid})" stroke-width="{S(8)}" stroke-linecap="round"/>
    <path d="{arc(cx, cy, S(188), 165, 195)}" fill="none" stroke="{p['primary']}" stroke-width="{S(4)}" stroke-linecap="round" opacity="0.8"/>
    <path d="{arc(cx, cy, S(188), -15, 15)}" fill="none" stroke="{p['primary']}" stroke-width="{S(4)}" stroke-linecap="round" opacity="0.8"/>
    <circle cx="{cx}" cy="{cy}" r="{S(165)}" fill="none" stroke="{p['secondary']}" stroke-width="{S(2)}" stroke-dasharray="{S(2)} {S(10)}" opacity="0.9"/>
    <ellipse cx="{cx}" cy="{cy + S(10)}" rx="{S(160)}" ry="{S(46)}" fill="none" stroke="{p['primary']}" stroke-width="{S(3)}" opacity="0.45" transform="rotate(-18 {cx} {cy})"/>
    <path d="M{cx - half:.2f},{base_y:.2f} L{cx:.2f},{apex_y:.2f} L{cx + half:.2f},{base_y:.2f}"
          fill="none" stroke="url(#grad-{uid})" stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx="{cx}" cy="{cy + S(28)}" r="{S(40)}" fill="url(#core-{uid})" opacity="0.85"/>
    <path d="{star}" fill="{p['accent']}"/>
    <path d="{small_star}" fill="{p['accent']}"/>
  </g>"""


# ---------------------------------------------------------------- Grafiken
def svg_logo(name: str, p: dict[str, str]) -> str:
    uid = f"logo-{name}"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">
  <title>A.S.T.R.A Logo – {p['label']}</title>{defs(p, uid)}{emblem(p, uid)}
</svg>
"""


def svg_icon(name: str, p: dict[str, str]) -> str:
    uid = f"icon-{name}"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">
  <title>A.S.T.R.A App-Icon – {p['label']}</title>{defs(p, uid)}
  <rect x="0" y="0" width="512" height="512" rx="112" fill="url(#bg-{uid})"/>
  <rect x="6" y="6" width="500" height="500" rx="106" fill="none" stroke="{p['primary']}" stroke-width="4" opacity="0.35"/>
  {emblem(p, uid, 256, 256, 0.92)}
</svg>
"""


def svg_orb(name: str, p: dict[str, str]) -> str:
    """Animierter HUD-Kern (dreht sich und pulsiert) – z. B. als Ladeanzeige."""
    uid = f"orb-{name}"
    c = 300

    def spin(dur: float, reverse: bool = False) -> str:
        to = -360 if reverse else 360
        return (f'<animateTransform attributeName="transform" type="rotate" from="0 {c} {c}" '
                f'to="{to} {c} {c}" dur="{dur}s" repeatCount="indefinite"/>')

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 600" width="600" height="600">
  <title>A.S.T.R.A HUD-Kern – {p['label']}</title>{defs(p, uid)}
  <circle cx="{c}" cy="{c}" r="150" fill="{p['primary']}" opacity="0.18" filter="url(#softglow-{uid})">
    <animate attributeName="opacity" values="0.12;0.3;0.12" dur="3s" repeatCount="indefinite"/>
  </circle>
  <g filter="url(#glow-{uid})">
    <g>{ticks(c, c, 268, 282, 180, 15, 10, p['primary'], 1.6, 0.6)}{spin(60)}</g>
    <g>
      <path d="{arc(c, c, 245, 0, 70)}" fill="none" stroke="url(#grad-{uid})" stroke-width="6" stroke-linecap="round"/>
      <path d="{arc(c, c, 245, 120, 200)}" fill="none" stroke="url(#grad-{uid})" stroke-width="6" stroke-linecap="round"/>
      <path d="{arc(c, c, 245, 240, 330)}" fill="none" stroke="url(#grad-{uid})" stroke-width="6" stroke-linecap="round"/>
      {spin(14)}
    </g>
    <g>
      <circle cx="{c}" cy="{c}" r="215" fill="none" stroke="{p['secondary']}" stroke-width="2" stroke-dasharray="3 9"/>
      <path d="{arc(c, c, 200, 200, 340)}" fill="none" stroke="{p['primary']}" stroke-width="3" opacity="0.8"/>
      <path d="{arc(c, c, 200, 20, 80)}" fill="none" stroke="{p['primary']}" stroke-width="3" opacity="0.8"/>
      {spin(9, reverse=True)}
    </g>
    <g>
      <circle cx="{c}" cy="{c}" r="170" fill="none" stroke="{p['primary']}" stroke-width="1.5" opacity="0.5"/>
      {ticks(c, c, 150, 165, 60, 5, 6, p['accent'], 2, 0.7)}
      {spin(24)}
    </g>
    <circle cx="{c}" cy="{c}" r="110" fill="url(#core-{uid})">
      <animate attributeName="r" values="100;118;100" dur="3s" repeatCount="indefinite"/>
    </circle>
    <path d="{star_path(c, c, 62, 14)}" fill="{p['accent']}">
      <animateTransform attributeName="transform" type="rotate" values="0 {c} {c};45 {c} {c};0 {c} {c}" dur="6s" repeatCount="indefinite"/>
    </path>
  </g>
</svg>
"""


def svg_banner(name: str, p: dict[str, str]) -> str:
    uid = f"banner-{name}"
    letters = "A.S.T.R.A"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 420" width="1600" height="420">
  <title>A.S.T.R.A Banner – {p['label']}</title>
  <style>{FONT_IMPORT}</style>{defs(p, uid)}
  <rect width="1600" height="420" fill="url(#bg-{uid})"/>
  <g stroke="{p['primary']}" stroke-width="1" opacity="0.07">
    {''.join(f'<line x1="{x}" y1="0" x2="{x}" y2="420"/>' for x in range(0, 1601, 40))}
    {''.join(f'<line x1="0" y1="{y}" x2="1600" y2="{y}"/>' for y in range(0, 421, 40))}
  </g>
  {emblem(p, uid, 230, 210, 0.66)}
  <text x="440" y="235" font-family="{FONT_TITLE}" font-weight="900" font-size="150" letter-spacing="14"
        fill="url(#grad-{uid})" filter="url(#glow-{uid})">{letters}</text>
  <text x="446" y="300" font-family="{FONT_TEXT}" font-weight="600" font-size="27" letter-spacing="6.5"
        fill="{p['accent']}" opacity="0.85">ADVANCED SYSTEM FOR TACTICAL REASONING &amp; ASSISTANCE</text>
  <path d="M446,330 L1530,330" stroke="{p['primary']}" stroke-width="3" opacity="0.6"/>
  <circle cx="1530" cy="330" r="6" fill="{p['accent']}"/>
</svg>
"""


def svg_wallpaper(name: str, p: dict[str, str]) -> str:
    uid = f"wall-{name}"
    w, h = 1920, 1080
    cx, cy = w / 2, h / 2 - 40
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">
  <title>A.S.T.R.A Wallpaper – {p['label']}</title>
  <style>{FONT_IMPORT}</style>{defs(p, uid)}
  <rect width="{w}" height="{h}" fill="url(#bg-{uid})"/>
  <g stroke="{p['primary']}" stroke-width="1" opacity="0.06">
    {''.join(f'<line x1="{x}" y1="0" x2="{x}" y2="{h}"/>' for x in range(0, w + 1, 48))}
    {''.join(f'<line x1="0" y1="{y}" x2="{w}" y2="{y}"/>' for y in range(0, h + 1, 48))}
  </g>
  <circle cx="{cx}" cy="{cy}" r="330" fill="{p['primary']}" opacity="0.10" filter="url(#softglow-{uid})"/>
  <g opacity="0.35" filter="url(#glow-{uid})">
    {ticks(cx, cy, 420, 436, 240, 20, 14, p['primary'], 1.5, 0.6)}
    <path d="{arc(cx, cy, 395, 200, 340)}" fill="none" stroke="{p['primary']}" stroke-width="3"/>
    <path d="{arc(cx, cy, 395, 20, 160)}" fill="none" stroke="{p['primary']}" stroke-width="3"/>
  </g>
  {emblem(p, uid, cx, cy, 1.25)}
  <text x="{cx}" y="{h - 170}" text-anchor="middle" font-family="{FONT_TITLE}" font-weight="900"
        font-size="96" letter-spacing="22" fill="url(#grad-{uid})" filter="url(#glow-{uid})">A.S.T.R.A</text>
  <text x="{cx}" y="{h - 115}" text-anchor="middle" font-family="{FONT_TEXT}" font-weight="600"
        font-size="28" letter-spacing="10" fill="{p['accent']}" opacity="0.75">ADVANCED SYSTEM FOR TACTICAL REASONING &amp; ASSISTANCE</text>
  <g font-family="{FONT_TEXT}" font-size="20" letter-spacing="4" fill="{p['primary']}" opacity="0.55">
    <text x="60" y="70">SYS.STATUS // ONLINE</text>
    <text x="60" y="100">CORE // CLAUDE</text>
    <text x="{w - 60}" y="70" text-anchor="end">NEURAL LINK // STABLE</text>
    <text x="{w - 60}" y="100" text-anchor="end">VOICE // READY</text>
  </g>
  <g stroke="{p['primary']}" stroke-width="3" fill="none" opacity="0.6">
    <path d="M30,150 L30,30 L150,30"/><path d="M{w - 30},150 L{w - 30},30 L{w - 150},30"/>
    <path d="M30,{h - 150} L30,{h - 30} L150,{h - 30}"/><path d="M{w - 30},{h - 150} L{w - 30},{h - 30} L{w - 150},{h - 30}"/>
  </g>
</svg>
"""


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
  {FONT_IMPORT.replace('&amp;', '&')}
  body {{ margin:0; background:#05070b; font-family:Rajdhani, sans-serif; color:#dfe8f5; width:1800px; }}
  h1 {{ font-family:Orbitron, sans-serif; letter-spacing:10px; text-align:center; margin:40px 0 4px; font-size:44px; }}
  p.sub {{ text-align:center; opacity:.6; letter-spacing:4px; margin:0 0 30px; font-size:20px; }}
  .grid {{ display:grid; grid-template-columns:repeat(4, 1fr); gap:28px; padding:0 48px 48px; }}
  .card {{ background:radial-gradient(circle at 50% 35%, var(--b2), var(--b)); border:1px solid color-mix(in srgb, var(--p) 40%, transparent);
          border-radius:22px; padding:24px; text-align:center; position:relative; box-shadow:0 0 40px color-mix(in srgb, var(--p) 15%, transparent); }}
  .logo {{ width:260px; height:260px; }}
  .icon {{ width:72px; height:72px; position:absolute; right:18px; top:18px; }}
  .name {{ font-family:Orbitron, sans-serif; font-size:24px; color:var(--a); letter-spacing:3px; margin-top:8px; }}
  .code {{ opacity:.6; font-size:18px; letter-spacing:3px; }}
  .sw {{ display:flex; justify-content:center; gap:10px; margin-top:12px; }}
  .sw i {{ width:46px; height:14px; border-radius:7px; display:block; }}
  .banner {{ grid-column: span 1; display:flex; flex-direction:column; justify-content:center; gap:14px; }}
  .banner img {{ width:100%; border-radius:12px; }}
</style></head><body>
<h1>A.S.T.R.A</h1><p class="sub">FARBVARIANTEN · LOGO &amp; APP-ICON</p>
<div class="grid">{''.join(cards)}
  <div class="card banner" style="--p:#00E5FF;--b:#020A12;--b2:#06202E">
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
        exe = os.environ.get("ASTRA_CHROMIUM") or None
        browser = pw.chromium.launch(executable_path=exe)

        def shot(svg: Path, out: Path, w: int, h: int, scale: float = 1) -> None:
            page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=scale)
            page.goto(svg.as_uri())
            page.wait_for_timeout(700)  # Schriften laden lassen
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
        page.wait_for_timeout(1200)
        page.screenshot(path=str(ASSETS / "vorschau" / "farbuebersicht.png"), full_page=True)
        browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--png", action="store_true", help="zusätzlich PNG-Dateien rendern")
    args = parser.parse_args()

    makers = {
        "logo": svg_logo, "icon": svg_icon, "hud": svg_orb,
        "banner": svg_banner, "wallpaper": svg_wallpaper,
    }
    file_names = {"hud": "astra-orb"}
    count = 0
    for folder, maker in makers.items():
        out_dir = ASSETS / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        prefix = file_names.get(folder, f"astra-{folder}")
        for name, palette in PALETTES.items():
            (out_dir / f"{prefix}-{name}.svg").write_text(maker(name, palette), encoding="utf-8")
            count += 1

    # Favicon für das Web-HUD (Standardfarbe Cyan)
    (ROOT / "astra" / "web" / "static" / "favicon.svg").write_text(
        svg_icon("cyan", PALETTES["cyan"]), encoding="utf-8")
    THEMES_CSS.write_text(themes_css(), encoding="utf-8")
    import json
    THEMES_CSS.with_name("themes.json").write_text(json.dumps(
        [{"name": n, **p} for n, p in PALETTES.items()], ensure_ascii=False, indent=2), encoding="utf-8")
    (ASSETS / "vorschau").mkdir(exist_ok=True)
    (ASSETS / "vorschau" / "farbuebersicht.html").write_text(preview_html(), encoding="utf-8")
    print(f"{count} SVG-Grafiken in {len(PALETTES)} Farben erzeugt -> {ASSETS}")

    if args.png:
        render_pngs()
        print("PNG-Dateien erzeugt -> assets/png und assets/vorschau/farbuebersicht.png")


if __name__ == "__main__":
    main()
