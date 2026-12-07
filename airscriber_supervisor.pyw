"""Start the AirScriber watchdog (no console). Used by the Startup shortcut, the keepalive task and the
desktop shortcut:  .venv\\Scripts\\pythonw.exe airscriber_supervisor.pyw
Works from any working directory; a second launch just makes sure the app window is open."""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

from airscriber.supervisor import log, run  # noqa: E402

try:
    run(keepalive="--keepalive" in sys.argv)
except Exception:  # noqa: BLE001
    log.exception("Supervisor crashed")
    sys.exit(1)
