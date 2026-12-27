"""One log file per agent session (v13.26.4).

A "session" is one run of the runtime: from process start (the packaged
sidecar booting, or the dev server's ``__main__``) until the process stops.
Each session gets its own file under ``<AURA_HOME>/logs/`` named with the
start date and time — ``session-2026-12-27_164530.log`` — headed by a
start banner (local date/time + timezone, version, pid) and closed, on a
clean stop, by an end banner with the session's duration. Every record the
``aura.*`` loggers emit during the session lands in that one file (each
record is flushed immediately, so even a hard kill keeps everything up to
the last line).

Logging must never break the boot: any failure here degrades to "no
session file" and the runtime carries on with console logging only.
Old session files are never deleted automatically.
"""
from __future__ import annotations

import atexit
import logging
import os
import pathlib
import platform
import sys
import time
from datetime import datetime

log = logging.getLogger("aura.session")

_state: dict | None = None  # {path, handler, started_wall, started_mono}


def _home() -> pathlib.Path:
    return pathlib.Path(os.environ.get("AURA_HOME", pathlib.Path.home() / ".aura"))


def session_log_dir(home: pathlib.Path | None = None) -> pathlib.Path:
    return (home or _home()) / "logs"


def _stamp(now: datetime) -> tuple[str, str]:
    """(filename stamp, human local date/time + tz) for a wall moment."""
    n = now if now.tzinfo else now.astimezone()
    off = n.strftime("%z")
    off_fmt = f"UTC{off[:3]}:{off[3:]}" if len(off) == 5 else (n.tzname() or "local time")
    return (n.strftime("%Y-%m-%d_%H%M%S"),
            f"{n.strftime('%Y-%m-%d %H:%M:%S')} {n.tzname() or 'local time'} ({off_fmt})")


def _duration(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h {m}m {s:02d}s" if h else f"{m}m {s:02d}s"


def start_session_log(home: pathlib.Path | None = None,
                      now: datetime | None = None) -> pathlib.Path | None:
    """Begin the session file. Idempotent: a second call returns the same
    path. Returns None (never raises) if the file cannot be created."""
    global _state
    if _state is not None:
        return _state["path"]
    try:
        wall = now or datetime.now().astimezone()
        stamp, human = _stamp(wall)
        directory = session_log_dir(home)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"session-{stamp}.log"
        n = 2
        while path.exists():
            path = directory / f"session-{stamp}_{n}.log"
            n += 1
        handler = logging.FileHandler(path, encoding="utf-8")
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"))
        root = logging.getLogger()
        if root.getEffectiveLevel() > logging.INFO:
            root.setLevel(logging.INFO)
        root.addHandler(handler)
        _state = {"path": path, "handler": handler,
                  "started_wall": wall, "started_mono": time.monotonic()}
        atexit.register(stop_session_log)
        from . import __version__
        log.info("=== AURA session start %s ===", human)
        log.info("version %s · pid %d · Python %s · %s",
                 __version__, os.getpid(), sys.version.split()[0],
                 platform.platform())
        log.info("session log file: %s", path)
        return path
    except Exception:  # noqa: BLE001 — logging must never break the boot
        return None


def stop_session_log(now: datetime | None = None) -> None:
    """Write the end banner (with duration), flush, detach, close.
    Idempotent; safe to call from atexit and from finally blocks."""
    global _state
    if _state is None:
        return
    state, _state = _state, None
    try:
        _stamp_txt = _stamp(now or datetime.now().astimezone())[1]
        log.info("=== AURA session end %s · duration %s ===",
                 _stamp_txt, _duration(time.monotonic() - state["started_mono"]))
    except Exception:  # noqa: BLE001
        pass
    finally:
        root = logging.getLogger()
        try:
            state["handler"].flush()
        finally:
            root.removeHandler(state["handler"])
            state["handler"].close()


def current_session_log() -> pathlib.Path | None:
    return _state["path"] if _state else None
