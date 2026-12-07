"""Capture documentation screenshots and GIFs from a running demo instance.

1. Start the demo:      python -m airscriber --demo --port 47830
2. Let it run about 10 minutes so the log fills with conversations.
3. Run this script:     .tools-venv/Scripts/python tools/capture/capture.py [--only name,name] [--gifs] [--shots]

It drives the installed Google Chrome through Playwright. Local folder paths and sound-card names are replaced in
every API and WebSocket message before the page sees them, so captures show generic values only.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "docs" / "assets" / "screenshots"
GIFS = ROOT / "docs" / "assets" / "gifs"
URL = "http://127.0.0.1:47830/"
VIEW = {"width": 1600, "height": 1000}

GENERIC_DATA = r"C:\AirScriber\data"
FAKE_INPUTS = [
    {"name": "Microphone (USB Audio Device)", "hostapi": "MME", "index": 1},
    {"name": "Line In (High Definition Audio Device)", "hostapi": "MME", "index": 2},
]


def scrub(text: str) -> str:
    """Replace this computer's paths with a generic install path."""
    root = str(ROOT)
    pairs = []
    for sep, esc in (("\\", lambda s: s.replace("\\", "\\\\")), ("\\", lambda s: s), ("/", lambda s: s.replace("\\", "/"))):
        pairs.append((esc(root + "\\data-demo"), esc(GENERIC_DATA)))
        pairs.append((esc(root), esc(r"C:\AirScriber")))
    for old, new in pairs:
        text = text.replace(old, new)
    text = re.sub(r"Users(\\\\|\\|/)(?!you)[^\\/\"]+", lambda m: f"Users{m.group(1)}you", text)
    return text


def install_scrubber(page: Page) -> None:
    real_data = str(ROOT / "data-demo")

    def api(route):
        from urllib.parse import quote, unquote, urlsplit, urlunsplit
        url = route.request.url
        parts = urlsplit(url)
        q = unquote(parts.query)
        if "AirScriber" in q:                          # map a scrubbed path back to the real one
            q = q.replace(GENERIC_DATA, real_data).replace(r"C:\AirScriber", str(ROOT))
            url = urlunsplit(parts._replace(query=quote(q, safe="=&")))
        resp = route.fetch(url=url)
        ctype = resp.headers.get("content-type", "")
        body = resp.text() if "json" in ctype else None
        if body is None:
            return route.fulfill(response=resp)
        if route.request.url.endswith("/api/audio/devices"):
            d = json.loads(body)
            d["inputs"] = [dict(x, active=(i == 0), channels=1) for i, x in enumerate(FAKE_INPUTS)]
            d["active"] = d["selected"] = FAKE_INPUTS[0]["name"]
            body = json.dumps(d)
        if "/api/fs" in route.request.url:
            d = json.loads(body)
            d["drives"] = [x for x in d.get("drives", []) if str(x.get("anchor", "")).upper().startswith("C")]
            for x in d["drives"]:
                x["label"] = "Windows"
            body = json.dumps(d)
        route.fulfill(response=resp, body=scrub(body))

    page.route(re.compile(r".*/api/.*"), api)

    def ws(route):
        server = route.connect_to_server()
        server.on_message(lambda m: route.send(scrub(m) if isinstance(m, str) else m))
        route.on_message(lambda m: server.send(m))

    page.route_web_socket(re.compile(r".*/ws$"), ws)


def wait_quiet(page: Page, ms: int = 900) -> None:
    page.wait_for_timeout(ms)


def shot(page: Page, name: str, selector: str | None = None, pad: int = 0) -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    path = SHOTS / f"{name}.png"
    if selector:
        # The sticky header would cover tall elements captured mid-scroll.
        page.add_style_tag(content=".hud-top { position: relative !important; }")
        page.locator(selector).first.screenshot(path=str(path))
    else:
        page.screenshot(path=str(path))
    print("shot", path.name)


def record_gif(page: Page, name: str, seconds: float, fps: float = 8, clip: dict | None = None,
               scale: float = 1.0, action=None, colors: int = 96) -> None:
    """Grab frames with page.screenshot and write an optimized looping GIF. action(i, t) runs before each frame."""
    GIFS.mkdir(parents=True, exist_ok=True)
    frames, step = [], 1 / fps
    t0 = time.monotonic()
    i = 0
    while time.monotonic() - t0 < seconds:
        t = time.monotonic() - t0
        if action:
            action(i, t)
        png = page.screenshot(clip=clip) if clip else page.screenshot()
        im = Image.open(io.BytesIO(png)).convert("RGB")
        if scale != 1.0:
            im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
        frames.append(im)
        i += 1
        rest = step - (time.monotonic() - t0 - t)
        if rest > 0:
            time.sleep(rest)
    pal = frames[len(frames) // 2].quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
    q = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
    path = GIFS / f"{name}.gif"
    q[0].save(path, save_all=True, append_images=q[1:], duration=int(1000 / fps), loop=0, optimize=True, disposal=1)
    print("gif", path.name, f"{path.stat().st_size / 1e6:.2f} MB", len(frames), "frames")


def status(page: Page) -> dict:
    return page.evaluate("fetch('/api/status').then(r => r.json())")


def wait_for_rx(page: Page, timeout: float = 120) -> None:
    """Block until a transmission starts (squelch opens)."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if status(page)["audio"]["open"]:
            return
        page.wait_for_timeout(150)
    raise TimeoutError("no transmission within timeout")


def wait_until_idle(page: Page, timeout: float = 120) -> None:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        s = status(page)
        if not s["audio"]["open"] and not s["transcriber"]["busy"] and not s["transcriber"]["queue"]:
            return
        page.wait_for_timeout(250)


def open_settings(page: Page, tab: str) -> None:
    if page.locator(".drawer-panel").is_hidden() if page.locator(".drawer-panel").count() else True:
        page.click("#setBtn")
    page.click(f'.tab[data-tab="{tab}"]')
    wait_quiet(page, 1200)


def close_settings(page: Page) -> None:
    page.keyboard.press("Escape")
    if page.locator(".drawer-scrim").is_visible():
        page.locator("[data-close]").first.click()
    wait_quiet(page, 400)


def expand_first(page: Page) -> None:
    head = page.locator(".conv .conv-head").first
    head.click()
    wait_quiet(page, 1200)


def collapse_all(page: Page) -> None:
    page.goto(URL)
    page.wait_for_selector(".conv", timeout=60000)
    wait_quiet(page, 2500)


# ------------------------------------------------------------------ screenshot set
def take_shots(page: Page) -> None:
    collapse_all(page)
    wait_until_idle(page)
    shot(page, "01-overview")
    shot(page, "02-header", ".hud-top")
    shot(page, "03-feed", ".feed-col")
    shot(page, "04-radar", ".radar-panel")
    panels = page.locator(".side-col > .panel")
    for idx, name in ((1, "05-system"), (2, "06-statistics"), (3, "07-events")):
        el = panels.nth(idx)
        el.scroll_into_view_if_needed()
        el.screenshot(path=str(SHOTS / f"{name}.png"))
        print("shot", name)
    page.evaluate("window.scrollTo(0,0)")

    # aircraft card: pick a radar row whose callsign appears in the log
    rows = page.locator("#radarList [data-hex]")
    if rows.count():
        rows.first.click()
        wait_quiet(page, 1800)
        shot(page, "08-aircraft-card", ".radar-panel")
        page.keyboard.press("Escape")

    expand_first(page)
    shot(page, "09-conversation", ".conv >> nth=0")
    page.locator(".conv .tx-play").first.click()
    wait_quiet(page, 1500)
    shot(page, "10-playback")
    page.locator("#pClose").click() if page.locator("#pClose").is_visible() else None

    fix = page.locator(".conv .fix").first
    fix.click()
    wait_quiet(page, 600)
    shot(page, "11-correction", ".conv >> nth=0")
    collapse_all(page)

    page.fill("#q", "cleared to land")
    page.keyboard.press("Enter")
    wait_quiet(page, 1800)
    shot(page, "12-search", ".feed-col")
    page.fill("#q", "")
    page.keyboard.press("Enter")
    wait_quiet(page, 1200)

    open_settings(page, "station")
    shot(page, "13-settings-station", ".drawer-panel")
    page.fill("#stIcao", "KMDW")
    page.click("#stLookupForm button[type=submit]")
    page.wait_for_selector("#stFreqs:not([hidden])", timeout=20000)
    wait_quiet(page, 600)
    page.locator("#stFreqs .chip-btn").first.click()
    wait_quiet(page, 400)
    shot(page, "14-settings-station-lookup", ".drawer-panel")
    open_settings(page, "station")               # reload saved values (nothing was saved)

    open_settings(page, "storage")
    shot(page, "15-settings-storage", ".drawer-panel")
    page.click("#stoChange")
    wait_quiet(page, 1500)
    shot(page, "16-settings-storage-browse", ".drawer-panel")
    page.click("#fsCancel")

    open_settings(page, "audio")
    wait_quiet(page, 1500)
    shot(page, "17-settings-audio", ".drawer-panel")
    open_settings(page, "radar")
    shot(page, "18-settings-radar", ".drawer-panel")
    open_settings(page, "export")
    page.click("#expForm button[type=submit]")
    wait_quiet(page, 1500)
    shot(page, "19-settings-export", ".drawer-panel")
    close_settings(page)

    collapse_all(page)
    expand_first(page)
    page.locator(".conv .del").first.click()
    wait_quiet(page, 700)
    shot(page, "20-delete-confirm")
    page.click("#mCancel")
    wait_quiet(page, 400)

    page.route(re.compile(r".*/api/conversations(\?.*)?$"), lambda r: r.fulfill(json=[]))
    page.goto(URL)
    wait_quiet(page, 3000)
    shot(page, "21-empty-state", ".feed-col")
    page.unroute(re.compile(r".*/api/conversations(\?.*)?$"))

    page.set_viewport_size({"width": 430, "height": 932})
    page.goto(URL)
    wait_quiet(page, 3500)
    shot(page, "22-mobile")
    page.set_viewport_size(VIEW)


# ------------------------------------------------------------------ GIF set
def take_gifs(page: Page) -> None:
    collapse_all(page)
    wait_until_idle(page)
    wait_for_rx(page)
    page.wait_for_timeout(200)
    # hero: a transmission arrives, gets transcribed and matched (full window, scaled)
    record_gif(page, "hero", 15, fps=6, scale=0.6, colors=128)

    wait_until_idle(page)
    wait_for_rx(page)
    box = page.locator(".hud-top").bounding_box()
    record_gif(page, "signal-meter", 7, fps=10, clip={"x": 0, "y": 0, "width": box["width"], "height": box["height"]},
               scale=0.75)

    box = page.locator(".radar-panel").bounding_box()
    record_gif(page, "radar", 8, fps=8, clip={k: box[k] for k in ("x", "y", "width", "height")}, scale=0.8)

    wait_until_idle(page)
    wait_for_rx(page)
    box = page.locator(".feed-col").bounding_box()
    record_gif(page, "new-card", 12, fps=6, clip={"x": box["x"], "y": box["y"], "width": box["width"], "height": 620},
               scale=0.7)

    collapse_all(page)
    expand_first(page)
    page.locator(".conv .tx-play").first.click()
    record_gif(page, "playback", 6, fps=8, scale=0.6)
    if page.locator("#pClose").is_visible():
        page.locator("#pClose").click()

    collapse_all(page)
    box = page.locator(".feed-col").bounding_box()
    text = "cleared to land"

    def typer(i, t):
        n = min(len(text), int(t * 9))
        if page.input_value("#q") != text[:n]:
            page.fill("#q", text[:n])
            page.keyboard.press("Enter")
    record_gif(page, "search", 5, fps=8, clip={"x": box["x"], "y": box["y"], "width": box["width"], "height": 620},
               scale=0.7, action=typer)
    page.fill("#q", "")
    page.keyboard.press("Enter")

    open_settings(page, "station")
    box = page.locator(".drawer-panel").bounding_box()
    steps = {0: lambda: page.fill("#stIcao", ""), 4: lambda: page.type("#stIcao", "KMDW", delay=60),
             10: lambda: page.click("#stLookupForm button[type=submit]"),
             26: lambda: page.locator("#stFreqs .chip-btn").first.click()}
    record_gif(page, "station-lookup", 6, fps=6, clip={k: box[k] for k in ("x", "y", "width", "height")}, scale=0.75,
               action=lambda i, t: steps.get(i, lambda: None)())
    close_settings(page)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", action="store_true")
    ap.add_argument("--gifs", action="store_true")
    ap.add_argument("--only", help="comma-separated function names, e.g. shot_storage_browse")
    args = ap.parse_args()
    do_shots = args.shots or not args.gifs
    do_gifs = args.gifs or not args.shots
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport=VIEW, device_scale_factor=1, accept_downloads=True)
        page = ctx.new_page()
        install_scrubber(page)
        page.goto(URL)
        if do_shots:
            take_shots(page)
        if do_gifs:
            take_gifs(page)
        browser.close()


if __name__ == "__main__":
    main()
