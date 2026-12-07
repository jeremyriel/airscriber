"""Render the AirScriber social cards to PNG at exact sizes.

Run after tools/brand/make_logos.py and the screenshot capture:
    .tools-venv/Scripts/python branding/cards/make_cards.py
Outputs go to docs/assets/social/.
"""
from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "assets" / "social"
CARDS = [
    ("github-social", 1280, 640),
    ("og-card", 1200, 630),
    ("x-card", 1600, 900),
    ("linkedin-card", 1200, 627),
    ("square-card", 1080, 1080),
]
FEATURES = [
    ("Squelch-break capture", "records each transmission"),
    ("Speech-to-text", "Whisper transcripts in seconds"),
    ("ADS-B matching", "links callsigns to aircraft"),
    ("Proximity radar", "nearby traffic on a live scope"),
    ("Search and export", "full-text search and CSV"),
    ("Local processing", "free and MIT licensed"),
]


def html(w: int, h: int) -> str:
    square = h / w > 0.8
    u = (ROOT / "web" / "fonts").as_uri()
    lockup = (ROOT / "docs" / "assets" / "brand" / "logo-lockup-dark.svg").as_uri()
    shot = (ROOT / "docs" / "assets" / "screenshots" / "01-overview.png").as_uri()
    s = (w / 1000) if square else min(w, h * 1.9) / 1280     # type scale
    feats = "".join(f'<li><b>{a}</b><span>{b}</span></li>' for a, b in FEATURES)
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
@font-face {{ font-family: Saira; src: url("{u}/SairaStencilOne-Regular.woff2"); }}
@font-face {{ font-family: Raj; src: url("{u}/Rajdhani-SemiBold.woff2"); font-weight: 600; }}
@font-face {{ font-family: Raj; src: url("{u}/Rajdhani-Bold.woff2"); font-weight: 700; }}
@font-face {{ font-family: Mono; src: url("{u}/JetBrainsMono-VF.woff2"); }}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{ width: {w}px; height: {h}px; overflow: hidden; background: #0a0a0a; color: #f2f2f2; }}
body {{ position: relative; font-family: Raj, sans-serif; }}
.bg {{ position: absolute; inset: 0;
  background: radial-gradient({w * 0.7}px {h * 0.9}px at {"50% 0%" if square else "78% 40%"}, rgba(0,200,83,.20), transparent 62%),
              radial-gradient({w * 0.5}px {h * 0.6}px at 0% 100%, rgba(255,255,255,.05), transparent 70%); }}
.grid {{ position: absolute; inset: 0; opacity: .5;
  background-image: linear-gradient(rgba(255,255,255,.05) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.05) 1px, transparent 1px);
  background-size: {48 * s}px {48 * s}px; mask-image: radial-gradient(ellipse at center, #000 30%, transparent 80%); }}
.rings {{ position: absolute; {"left: 50%; top: 62%" if square else "left: 79%; top: 50%"}; width: {h * 1.5}px; height: {h * 1.5}px;
  transform: translate(-50%, -50%); border-radius: 50%;
  background: repeating-radial-gradient(circle, transparent 0 {h * 0.12}px, rgba(0,200,83,.10) {h * 0.12}px {h * 0.12 + 1.5}px); }}
.wrap {{ position: relative; height: 100%; display: flex; {"flex-direction: column;" if square else ""} padding: {56 * s}px {64 * s}px; gap: {40 * s}px; }}
.left {{ flex: {"none" if square else "1.08"}; display: flex; flex-direction: column; justify-content: center; gap: {26 * s}px; min-width: 0; }}
.lockup {{ width: {"88%" if square else "100%"}; filter: drop-shadow(0 0 {18 * s}px rgba(0,200,83,.25)); }}
.tag {{ font-family: Raj, sans-serif; font-weight: 700; letter-spacing: .02em; font-size: {31 * s}px; color: #00c853; white-space: nowrap; }}
.sub {{ font-size: {24 * s}px; color: #cfd6d2; line-height: 1.25; max-width: 30em; }}
ul {{ list-style: none; display: grid; grid-template-columns: 1fr 1fr; gap: {12 * s}px {26 * s}px; margin-top: {6 * s}px; }}
li {{ display: flex; flex-direction: column; padding-left: {16 * s}px; border-left: {3 * s}px solid #00c853; }}
li b {{ font-weight: 700; font-size: {22 * s}px; letter-spacing: .02em; }}
li span {{ font-family: Mono, monospace; font-size: {13.5 * s}px; color: #8a8a8a; }}
.right {{ flex: 1; display: flex; align-items: {"flex-start" if square else "center"}; justify-content: center; min-height: 0; {"margin-bottom: " + str(40 * s) + "px;" if square else ""} }}
.shot {{ width: 100%; {"max-height: 100%; object-fit: cover; object-position: top left;" if square else ""} border-radius: {10 * s}px;
  border: 1px solid rgba(255,255,255,.18); box-shadow: 0 0 0 {6 * s}px rgba(255,255,255,.03), 0 {20 * s}px {60 * s}px rgba(0,0,0,.7), 0 0 {40 * s}px rgba(0,200,83,.15); }}
.foot {{ position: absolute; left: {64 * s}px; right: {64 * s}px; bottom: {24 * s}px; display: flex; justify-content: space-between;
  font-family: Mono, monospace; font-size: {15 * s}px; color: #8a8a8a; letter-spacing: .06em; }}
.foot .gh {{ color: #f2f2f2; }}
</style></head><body><div class="bg"></div><div class="grid"></div><div class="rings"></div>
<div class="wrap">
  <div class="left">
    <img class="lockup" src="{lockup}" alt="">
    <div class="tag">Airband reception and logging software</div>
    <div class="sub">Connect a scanner to your computer. AirScriber records each transmission, transcribes it and matches it to nearby aircraft.</div>
    <ul>{feats}</ul>
  </div>
  <div class="right"><img class="shot" src="{shot}" alt=""></div>
</div>
<div class="foot"><span class="gh">github.com/jeremyriel/airscriber</span><span>WINDOWS · MACOS · LINUX · MIT</span></div>
</body></html>"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True, args=["--allow-file-access-from-files"])
        for name, w, h in CARDS:
            src = OUT / f"_{name}.html"
            src.write_text(html(w, h), encoding="utf-8")
            pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
            pg.goto(src.as_uri())
            pg.wait_for_timeout(700)
            pg.screenshot(path=str(OUT / f"{name}.png"))
            pg.close()
            src.unlink()
            print("card", name, w, h)
        b.close()


if __name__ == "__main__":
    main()
