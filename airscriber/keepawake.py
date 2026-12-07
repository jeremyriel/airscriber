"""Prevent the computer from sleeping while AirScriber runs (the display may still sleep).

Windows: SetThreadExecutionState. macOS: a `caffeinate -i -w <pid>` helper that ends with this process.
Linux: `systemd-inhibit` from the launcher (launch_airscriber.command), or your desktop's power settings.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys

log = logging.getLogger("keepawake")

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_AWAYMODE_REQUIRED = 0x00000040
_helper: subprocess.Popen | None = None


def enable() -> bool:
    global _helper
    if sys.platform == "darwin":
        if _helper is None or _helper.poll() is not None:
            exe = shutil.which("caffeinate")
            if not exe:
                return False
            _helper = subprocess.Popen([exe, "-i", "-w", str(os.getpid())])
            log.info("Keep-awake enabled (caffeinate)")
        return True
    if sys.platform != "win32":
        return False
    import ctypes
    flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED
    ok = ctypes.windll.kernel32.SetThreadExecutionState(flags) != 0
    if not ok:  # away mode unsupported on some systems
        ok = ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) != 0
    log.info("Keep-awake %s", "enabled" if ok else "FAILED")
    return ok


def disable():
    global _helper
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
    if _helper is not None and _helper.poll() is None:
        _helper.terminate()
        _helper = None
