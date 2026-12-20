"""system_doctor (v7.9): one-shot self diagnosis of the packaged agent.

Every check answers one question the user actually has when something fails:
"is this part of AURA alive inside the packaged app, and if not, why?" The
report is read-only, stores no secrets, and names the missing piece exactly —
"mss module missing from the frozen bundle" beats a bare E_TOOL_FAILED.

The raw-netsh sample (first 120 chars) is included on purpose: netsh speaks the
Windows display language, so when a Bengali laptop returns keys we do not parse,
the sample lets the language aliases be extended from real output instead of
guesses. The sample shows only interface names and link state — never passwords.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from urllib.parse import urlparse


def _check(name: str, fn) -> dict:
    try:
        ok, detail = fn()
        return {"name": name, "ok": bool(ok), "detail": str(detail)[:220]}
    except Exception as exc:  # noqa: BLE001 — a diagnosis never crashes
        return {"name": name, "ok": False,
                "detail": f"{type(exc).__name__}: {exc}"[:220]}


def _module(name: str) -> tuple[bool, str]:
    found = importlib.util.find_spec(name) is not None
    return found, f"module {name} " + ("found" if found else "MISSING from bundle")


def doctor_report(ex, router=None) -> dict:
    checks: list[dict] = []

    def home_dir() -> tuple[bool, str]:
        base = Path(os.environ.get("AURA_HOME", str(Path.home() / ".aura")))
        base.mkdir(parents=True, exist_ok=True)
        probe = base / "doctor.probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True, f"AURA_HOME writable: {base}"

    def capture() -> tuple[bool, str]:
        screen = getattr(ex, "screen", None)
        if screen is None:
            return False, "screenshot backend not wired (construction failed at startup)"
        ok, why = _module("mss")
        if not ok:
            return False, why
        out = screen.grab(clip=(0, 0, 64, 64))
        return bool(out.get("png_base64")), f"capture works (clip probe, {out.get('bytes')} bytes)"

    def input_stack() -> tuple[bool, str]:
        a, la = _module("pywinauto")
        b, lb = _module("psutil")
        return a and b, "; ".join((la, lb))

    def browser_stack() -> tuple[bool, str]:
        a, la = _module("playwright")
        ffmpeg = ""
        try:
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:  # noqa: BLE001
            try:
                import shutil
                ffmpeg = shutil.which("ffmpeg") or ""
            except Exception:  # noqa: BLE001
                ffmpeg = ""
        return a and bool(ffmpeg), f"{la}; ffmpeg={ffmpeg or 'MISSING (video/record falls back to GIF)'}"

    def uia_stack() -> tuple[bool, str]:
        return _module("winsdk")

    def launcher() -> tuple[bool, str]:
        from .apps import ALLOW
        present = [k for k, v in ALLOW.items()
                   if Path(v["path"]).exists() or any(Path(c).exists() for c in v.get("candidates", ()))]
        missing = [k for k in ALLOW if k not in present]
        return bool(present), f"{len(present)}/{len(ALLOW)} apps found; missing: {', '.join(missing) or 'none'}"

    def audio_stack() -> tuple[bool, str]:
        a, la = _module("comtypes")
        b, lb = _module("pycaw")
        wired = getattr(ex, "system", None) is not None
        return a and b and wired, f"{la}; {lb}; audio wired={wired}"

    def radio_stack() -> tuple[bool, str]:
        wired = getattr(ex, "radio", None) is not None
        if not wired:
            return False, "radio backend not wired"
        from .radio import _netsh, _parse_networks
        raw = _netsh("wlan", "show", "networks")
        rows = _parse_networks(raw)
        sample = " ".join(raw.split())[:120]
        return True, f"netsh ok, {len(rows)} networks parsed; sample: {sample}"

    def network() -> tuple[bool, str]:
        import urllib.request
        key = bool((getattr(ex, "config", None) or {}).get("gemini.api_key")
                   or (getattr(ex, "config", None) or {}).get("grok.api_key"))
        try:
            with urllib.request.urlopen(
                    "https://generativelanguage.googleapis.com/", timeout=5) as resp:
                return key, f"provider reachable (HTTP {resp.status}); api key configured={key}"
        except Exception as exc:  # noqa: BLE001
            return False, f"provider unreachable: {type(exc).__name__}; api key configured={key}"

    checks.append(_check("home", home_dir))
    checks.append(_check("capture", capture))
    checks.append(_check("input", input_stack))
    checks.append(_check("browser", browser_stack))
    checks.append(_check("uia", uia_stack))
    checks.append(_check("launcher", launcher))
    checks.append(_check("audio", audio_stack))
    checks.append(_check("radio", radio_stack))
    checks.append(_check("network", network))
    if router is not None:
        for p in getattr(router, "_providers", []):
            name = type(p).__name__.replace("Provider", "").lower()
            has_key = bool(getattr(p, "_api_key", "") or getattr(p, "key", ""))

            def one(name=name, p=p, has_key=has_key):
                return has_key or getattr(p, "mock", False), f"provider {name}: key={has_key}"

            checks.append(_check(f"provider:{name}", one))

    problems = [c["name"] for c in checks if not c["ok"]]
    summary = ("সব ঠিক আছে" if not problems
               else f"{len(problems)}টি সমস্যা: " + ", ".join(problems))
    return {"ok": not problems, "problems": problems,
            "checks": checks, "summary": summary}
