"""Build the AirScriber logo files from the brand definition (kit combo 06).

Mark:      "Wave to Text" (signal bars become lines of text)
Wordmark:  Saira Stencil One, letter spacing 0.14 em, converted to outlines so the SVGs render anywhere
Palette:   Runway Lights. Ink #0a0a0a, surface #161616, white #ffffff, signal green #00c853, text #f2f2f2

Run with the tools venv:  .tools-venv/Scripts/python tools/brand/make_logos.py
Outputs go to docs/assets/brand/ and web/ (favicon).
"""
from __future__ import annotations

from pathlib import Path

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[2]
FONT = ROOT / "branding" / "fonts" / "SairaStencilOne-Regular.ttf"
OUT = ROOT / "docs" / "assets" / "brand"

BRAND = {
    "ink": "#0a0a0a", "surface": "#161616", "white": "#ffffff", "green": "#00c853", "text": "#f2f2f2",
    "muted": "#8a8a8a", "ink_light": "#10161d", "green_light": "#00873c", "paper": "#f4f6f8",
}
WORD = "AirScriber"
TRACK = 0.14          # letter spacing in em

# 64 x 64 mark. Bars use the primary color, text lines use the accent.
BARS = "M5 32 V32 M10 24 V40 M15 16 V48 M20 26 V38 M25 20 V44"
LINES = "M34 20 H60 M34 28 H56 M34 36 H60 M34 44 H50"


def mark_group(primary: str, accent: str, x: float = 0, y: float = 0, scale: float = 1, sw: float = 3.6) -> str:
    return (f'<g transform="translate({x:.2f} {y:.2f}) scale({scale:.4f})" fill="none" stroke-linecap="round" '
            f'stroke-linejoin="round" stroke-width="{sw}">'
            f'<path d="{BARS}" stroke="{primary}"/><path d="{LINES}" stroke="{accent}"/></g>')


def word_path(size: float) -> tuple[str, float, float, float]:
    """Outline path for the wordmark at a font size, plus (width, cap top, baseline) in the same units."""
    font = TTFont(FONT)
    gs, cmap = font.getGlyphSet(), font.getBestCmap()
    upm = font["head"].unitsPerEm
    s = size / upm
    pen = SVGPathPen(gs)
    bpen = BoundsPen(gs)
    x = 0.0
    hmtx = font["hmtx"]
    for i, ch in enumerate(WORD):
        g = cmap[ord(ch)]
        tp = TransformPen(pen, (s, 0, 0, -s, x, 0))
        gs[g].draw(tp)
        gs[g].draw(TransformPen(bpen, (s, 0, 0, -s, x, 0)))
        x += hmtx[g][0] * s + (TRACK * size if i < len(WORD) - 1 else 0)
    xmin, ymin, xmax, ymax = bpen.bounds
    return pen.getCommands(), xmax, ymin, ymax


def lockup(text_color: str, primary: str, accent: str, bg: str | None = None, pad: float = 0.0) -> str:
    """Horizontal lockup fitted tightly to the visible geometry."""
    size = 100.0
    d, w, top, bottom = word_path(size)            # top is negative (above baseline), bottom near 0
    cap_h = bottom - top
    sw = 3.6
    vx0, vx1, vy0, vy1 = 5 - sw / 2, 60 + sw / 2, 16 - sw / 2, 48 + sw / 2     # visible mark box in mark units
    sc = cap_h * 1.12 / (vy1 - vy0)                 # mark a touch taller than the capitals
    mark_w, mark_h = (vx1 - vx0) * sc, (vy1 - vy0) * sc
    gap = size * 0.34
    H = max(mark_h, cap_h)
    W = mark_w + gap + w
    mx, my = pad - vx0 * sc, pad + (H - mark_h) / 2 - vy0 * sc
    wy = pad + (H - cap_h) / 2 - top
    W2, H2 = W + 2 * pad, H + 2 * pad
    rect = f'<rect width="{W2:.1f}" height="{H2:.1f}" rx="{H2 * 0.14:.1f}" fill="{bg}"/>' if bg else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W2:.1f} {H2:.1f}" width="{W2:.0f}" height="{H2:.0f}" '
            f'role="img" aria-label="AirScriber">{rect}'
            f'{mark_group(primary, accent, mx, my, sc, sw)}'
            f'<path transform="translate({pad + mark_w + gap:.2f} {wy:.2f})" d="{d}" fill="{text_color}"/></svg>')


def mark_svg(primary: str, accent: str, bg: str | None, size: int = 64, rounded: bool = True) -> str:
    rect = f'<rect width="64" height="64" rx="{12 if rounded else 0}" fill="{bg}"/>' if bg else ""
    inner = mark_group(primary, accent, 7, 7, 50 / 64, 4.2) if bg else mark_group(primary, accent)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}" '
            f'role="img" aria-label="AirScriber">{rect}{inner}</svg>')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    b = BRAND
    files = {
        "logo-lockup-dark.svg": lockup(b["text"], b["white"], b["green"]),                # for dark backgrounds
        "logo-lockup-light.svg": lockup(b["ink_light"], b["ink_light"], b["green_light"]),  # for light backgrounds
        "logo-lockup-badge.svg": lockup(b["text"], b["white"], b["green"], bg=b["ink"], pad=48),
        "logo-mark.svg": mark_svg(b["white"], b["green"], None),
        "logo-mark-light.svg": mark_svg(b["ink_light"], b["green_light"], None),
        "logo-mark-tile.svg": mark_svg(b["white"], b["green"], b["ink"]),
    }
    for name, svg in files.items():
        (OUT / name).write_text(svg, encoding="utf-8")
        print("wrote", OUT / name)
    (ROOT / "web" / "favicon.svg").write_text(mark_svg(b["white"], b["green"], b["ink"]), encoding="utf-8")
    (ROOT / "web" / "logo-lockup.svg").write_text(files["logo-lockup-dark.svg"], encoding="utf-8")
    print("wrote web/favicon.svg and web/logo-lockup.svg")


if __name__ == "__main__":
    main()
