"""One log file per agent session (v13.26.4).

A "session" is one run of the runtime: from process start (the packaged
sidecar booting, or the dev server's ``__main__``) until the process stops.
Each session gets its own file under ``<AURA_HOME>/logs/``. While it runs
it is named with the start date and time — ``session-2026-12-27_164530.log``
— headed by a start banner (local date/time + timezone, version, pid); on
a clean stop an end banner with the duration is written and the file is
renamed to carry BOTH ends — ``session-2026-12-27_164530_to-165205.log`` —
so the logs folder alone shows when each session ran and for how long. Every record the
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


def _rename_at_stop(state, end_wall) -> None:
    """v13.26.9: after the handler is CLOSED (Windows refuses renaming an
    open file), give the file its final name carrying both ends of the
    session: session-<start>_to-<end>.log (end is time-of-day on the same
    date, full stamp across midnight). Collisions get a numeric suffix,
    exactly like the start-name collision rule."""
    path: pathlib.Path = state["path"]
    start_wall = state["started_wall"]
    start_stamp = _stamp(start_wall)[0]
    end_part = (end_wall.strftime("%H%M%S")
                if end_wall.date() == start_wall.date()
                else end_wall.strftime("%Y-%m-%d_%H%M%S"))
    candidate = path.with_name(f"session-{start_stamp}_to-{end_part}.log")
    n = 2
    while candidate.exists():
        candidate = path.with_name(f"session-{start_stamp}_to-{end_part}_{n}.log")
        n += 1
    if candidate != path:
        path.replace(candidate)


def stop_session_log(now: datetime | None = None) -> None:
    """Write the end banner (with duration), flush, detach, close — then
    rename to the start_to-end name. Idempotent; safe to call from atexit
    and from finally blocks. A hard kill keeps the start-only name (and no
    end banner); a rename Windows refuses keeps the start name too. The
    rename is a courtesy — it must never raise into the shutdown path."""
    global _state
    if _state is None:
        return
    state, _state = _state, None
    end_wall = now or datetime.now().astimezone()
    if end_wall.tzinfo is None:
        end_wall = end_wall.astimezone()
    try:
        _stamp_txt = _stamp(end_wall)[1]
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
    try:
        _rename_at_stop(state, end_wall)
    except Exception:  # noqa: BLE001 — filename cosmetics never break shutdown
        pass


def current_session_log() -> pathlib.Path | None:
    return _state["path"] if _state else None
