"""AirScriber watchdog: keeps the server running and the app window open.

Run with the venv's pythonw (no console):  .venv\\Scripts\\pythonw.exe -m airscriber.supervisor
  * single instance (named mutex) - a second launch just makes sure the window is open, then exits
  * starts the server (python.exe -m airscriber, hidden console, output -> data/logs/server_console.log)
  * restarts it if it exits or /api/health fails 3 times in a row (backoff 5 s -> 60 s)
  * keeps a Chrome app window (own profile, background throttling off) open, reopening it if closed
  * stops cleanly when data/supervisor.stop appears (stop_airscriber.bat)
Log: data/logs/supervisor.log, timestamps corrected to NTP time via the server's /api/status.
"""
from __future__ import annotations

import ctypes
import logging
import logging.handlers
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import psutil

from . import config

ROOT = config.ROOT
CFG = config.load()
URL = f"http://127.0.0.1:{CFG.server.port}/"
TZ = ZoneInfo(CFG.station.timezone)
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
PROFILE = ROOT / ".app-profile"
STOP_FILE = config.DATA_DIR / "supervisor.stop"
PAUSED_FILE = config.DATA_DIR / "supervisor.paused"   # set by a stop; only the keepalive task honours it
CHROME_CANDIDATES = [
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
]
CHROME_FLAGS = [
    f"--app={URL}", f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
    "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
    "--disable-features=IntensiveWakeUpThrottling,CalculateNativeWinOcclusion", "--window-size=1600,1000",
]
CREATE_NO_WINDOW = 0x08000000
HEALTH_EVERY_S = 10
WINDOW_EVERY_S = 30
_offset = {"s": None}   # true - system, learned from the server


class _Fmt(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        off = _offset["s"]
        t = datetime.fromtimestamp(record.created + (off or 0.0), tz=TZ)
        return f"{t:%Y-%m-%d %H:%M:%S} {t:%Z}" + ("" if off is not None else "?")


def _setup_log() -> logging.Logger:
    lg = logging.getLogger("supervisor")
    lg.setLevel(logging.INFO)
    h = logging.handlers.RotatingFileHandler(config.LOG_DIR / "supervisor.log", maxBytes=2_000_000,
                                             backupCount=3, encoding="utf-8")
    h.setFormatter(_Fmt("%(asctime)s %(levelname)-7s %(message)s"))
    lg.handlers = [h]
    return lg


log = _setup_log()


def single_instance() -> bool:
    """True if we're the only supervisor (keeps the mutex handle alive for the process lifetime)."""
    if os.name != "nt":
        return True
    k32 = ctypes.windll.kernel32
    single_instance.handle = k32.CreateMutexW(None, False, f"Local\\AirScriberSupervisor-{config.INSTALL_ID}")
    return k32.GetLastError() != 183          # ERROR_ALREADY_EXISTS


def chrome_path() -> Path | None:
    return next((p for p in CHROME_CANDIDATES if p.is_file()), None)


def window_open() -> bool:
    """Is a browser running with our dedicated app profile?

    Chrome and Edge hold <profile>/lockfile open, with no sharing, for as long as the profile is in use. Probing
    that file needs no process scan. A scan (psutil.process_iter) can hang indefinitely on protected processes
    such as Windows Defender's MsMpEng.exe, which froze the whole watchdog loop."""
    lock = PROFILE / "lockfile"
    if os.name != "nt" or not lock.exists():
        return False
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = ctypes.c_void_p
    h = k32.CreateFileW(str(lock), 0x80000000, 0, None, 3, 0x80, None)   # GENERIC_READ, share none, OPEN_EXISTING
    if h in (None, ctypes.c_void_p(-1).value):
        return ctypes.get_last_error() == 32                               # ERROR_SHARING_VIOLATION: in use
    k32.CloseHandle(ctypes.c_void_p(h))
    return False


def open_window() -> bool:
    exe = chrome_path()
    if not exe:
        log.error("Chrome/Edge not found; open %s manually", URL)
        return False
    PROFILE.mkdir(exist_ok=True)
    subprocess.Popen([str(exe), *CHROME_FLAGS], close_fds=True)
    log.info("Opened app window (%s)", exe.name)
    return True


def port_holder(client: httpx.Client) -> str | None:
    """'ours', 'other' (another AirScriber copy or another program) or None (port free)."""
    try:
        r = client.get(URL + "api/health", timeout=3)
        return "ours" if r.json().get("install") == config.INSTALL_ID else "other"
    except (httpx.HTTPError, ValueError, AttributeError):
        return "other" if port_owner_pid() else None


def tell_user(msg: str) -> None:
    """The launcher console closes at once, so show problems in a message box on Windows."""
    log.error(msg)
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, msg, "AirScriber", 0x30)


def healthy(client: httpx.Client) -> bool:
    try:
        if client.get(URL + "api/health", timeout=5).status_code != 200:
            return False
    except httpx.HTTPError:
        return False
    try:   # learn the clock offset so our log uses true time
        off = client.get(URL + "api/status", timeout=5).json()["clock"]
        if off.get("synced"):
            _offset["s"] = float(off["system_offset_s"])
    except Exception:  # noqa: BLE001
        pass
    return True


class Server:
    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.started = 0.0
        self.backoff = 5.0

    def start(self):
        con = config.LOG_DIR / "server_console.log"      # only crashes/tracebacks land here
        if con.exists() and con.stat().st_size > 5_000_000:
            os.replace(con, con.with_suffix(".log.1"))
        out = open(con, "ab", buffering=0)
        env = {**os.environ, "AIRSCRIBER_SUPERVISED": "1"}
        self.proc = subprocess.Popen([str(PYTHON), "-m", "airscriber"], cwd=str(ROOT), stdout=out,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                                     creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0)
        self.started = time.monotonic()
        log.info("Started server (pid %s)", self.proc.pid)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            log.info("Stopping server (pid %s)", self.proc.pid)
            try:
                for c in psutil.Process(self.proc.pid).children(recursive=True):
                    c.kill()
            except psutil.Error:
                pass
            self.proc.kill()
            self.proc.wait(10)
        self.proc = None

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None


def port_owner_pid() -> int | None:
    for c in psutil.net_connections(kind="tcp"):
        if c.laddr and c.laddr.port == CFG.server.port and c.status == psutil.CONN_LISTEN:
            return c.pid
    return None


def run(keepalive: bool = False):
    if keepalive and PAUSED_FILE.exists():
        return                       # user stopped AirScriber; don't resurrect it every 5 minutes
    if not single_instance():
        # Already supervised: a launch from the shortcut just means "show me the window".
        if not window_open():
            open_window()
        return
    STOP_FILE.unlink(missing_ok=True)
    PAUSED_FILE.unlink(missing_ok=True)
    log.info("Supervisor started (pid %s)%s", os.getpid(), " by keepalive task" if keepalive else "")
    client = httpx.Client()
    if port_holder(client) == "other":
        tell_user(f"Port {CFG.server.port} is already used by another program or another AirScriber copy.\n\n"
                  f"Give this copy its own port in a file named config.local.toml next to config.toml:\n\n"
                  f"[server]\nport = {CFG.server.port + 1}\n\nThis copy: {ROOT}")
        return
    srv = Server()
    fails, next_window_check = 0, 0.0
    adopted = False
    while True:
        if STOP_FILE.exists():
            STOP_FILE.unlink(missing_ok=True)
            PAUSED_FILE.touch()
            log.info("Stop requested")
            srv.stop()
            if adopted and (pid := port_owner_pid()):
                psutil.Process(pid).kill()
            break
        ok = healthy(client)
        if not srv.alive() and not adopted:
            if ok and port_holder(client) == "ours":
                adopted = True    # a server was already running (started by hand); watch it, don't fight it
                log.info("Server already running (pid %s); supervising it", port_owner_pid())
            else:
                if srv.proc is not None:                          # it was ours and it died
                    log.warning("Server exited (code %s); restarting in %.0fs", srv.proc.poll(), srv.backoff)
                    srv.stop()
                    time.sleep(srv.backoff)
                    srv.backoff = min(srv.backoff * 2, 60)
                srv.start()
                fails = 0
        elif ok:
            if fails:
                log.info("Server healthy again")
            fails, srv.backoff = 0, 5.0
        else:
            grace = time.monotonic() - srv.started < 90          # model loading at startup
            fails += 0 if grace and srv.alive() else 1
            if adopted and not port_owner_pid():
                adopted = False                                   # adopted server went away -> we own it now
                fails = 3
            if fails >= 3 or (srv.proc is not None and not srv.alive()):
                log.warning("Server %s; restarting in %.0fs",
                            "exited" if srv.proc is not None and not srv.alive() else "unresponsive", srv.backoff)
                srv.stop()
                if adopted and (pid := port_owner_pid()):
                    psutil.Process(pid).kill()
                    adopted = False
                time.sleep(srv.backoff)
                srv.backoff = min(srv.backoff * 2, 60)
                srv.start()
                fails = 0
        if ok and time.monotonic() >= next_window_check:
            next_window_check = time.monotonic() + WINDOW_EVERY_S
            if not window_open():
                open_window()
        time.sleep(HEALTH_EVERY_S)
    log.info("Supervisor exiting")


if __name__ == "__main__":
    try:
        run()
    except Exception:  # noqa: BLE001
        log.exception("Supervisor crashed")
        sys.exit(1)
