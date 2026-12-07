"""Entry point: python -m airscriber [--demo] [--port N] [--host H]"""
import argparse
import os
from pathlib import Path


def _port_busy(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def _open_when_ready(url: str) -> None:
    import threading
    import time
    import urllib.request
    import webbrowser

    def wait():
        for _ in range(600):
            try:
                urllib.request.urlopen(url + "api/health", timeout=2)
                webbrowser.open(url)
                return
            except OSError:
                time.sleep(1)
    threading.Thread(target=wait, daemon=True).start()


def main():
    ap = argparse.ArgumentParser(prog="airscriber", description="AirScriber airband radio logger")
    ap.add_argument("--demo", action="store_true",
                    help="run with synthetic radio audio and fictional traffic around KORD (no radio needed)")
    ap.add_argument("--port", type=int, help="web UI port (default from config.toml)")
    ap.add_argument("--host", help="bind address (default from config.toml)")
    ap.add_argument("--data", help="data folder (default: data, or data-demo with --demo)")
    ap.add_argument("--open", action="store_true", help="open the web UI in the default browser once it is ready")
    args = ap.parse_args()
    root = Path(__file__).resolve().parent.parent
    if args.demo:
        os.environ["AIRSCRIBER_DEMO"] = "1"
        os.environ.setdefault("AIRSCRIBER_DATA", str(root / "data-demo"))
    if args.data:
        os.environ["AIRSCRIBER_DATA"] = str(Path(args.data).resolve())

    import uvicorn

    from .config import load
    cfg = load()
    os.environ["AIRSCRIBER_HOST"] = args.host or cfg.server.host
    os.environ["AIRSCRIBER_PORT"] = str(args.port or cfg.server.port)
    port = args.port or cfg.server.port
    if _port_busy(port):
        print(f"[AirScriber] Port {port} is already in use, probably by another AirScriber copy.\n"
              f"             Run with --port {port + 1}, or set [server] port in config.local.toml.")
        raise SystemExit(1)
    if args.open:
        _open_when_ready(f"http://127.0.0.1:{port}/")
    uvicorn.run("airscriber.main:app", host=args.host or cfg.server.host, port=args.port or cfg.server.port,
                log_level="warning", ws_ping_interval=20, ws_ping_timeout=20)


if __name__ == "__main__":
    main()
