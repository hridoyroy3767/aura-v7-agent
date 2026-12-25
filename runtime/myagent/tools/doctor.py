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


# v13.8: the hard bound on the vision live probe (seconds). A module constant so
# tests can shrink it and a dead network cannot stall the diagnosis.
VISION_PROBE_S = 30.0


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
        # P0.2: ScreenCapture has no `.grab(clip=...) -> dict` (that call
        # crashed the probe on the real app). Probe through the public
        # grab_rgb() + the stdlib PNG encoder instead — no file is written.
        from .screen import png_bytes
        rgb, w, h = screen.grab_rgb()
        data = png_bytes(rgb, w, h)
        return bool(data), f"capture works (frame probe, {len(data)} bytes)"

    def input_stack() -> tuple[bool, str]:
        a, la = _module("pywinauto")
        b, lb = _module("psutil")
        return a and b, "; ".join((la, lb))

    def browser_stack() -> tuple[bool, str]:
        # v13.14: AURA's own browser is gone — read_page rides on a bounded
        # stdlib HTTP fetch, so "available" is about urllib, not playwright.
        a, la = _module("urllib.request")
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
        # v9.8 — the user's field report was "network connection error" with no
        # way to see WHY. This check now names the failing host and the real
        # cause (SSL store, DNS, proxy, timeout) in plain words, and it probes
        # through the same certifi trust store the runtime itself uses.
        from ..net import probe, host_of
        from ..providers.router import provider_config
        cfg = provider_config()
        targets = [
            ("duckduckgo", "https://html.duckduckgo.com/html/?q=aura"),
            ("youtube", "https://www.youtube.com/generate_204"),
        ]
        endpoint = str(cfg.get("endpoint", "") or "").strip().rstrip("/")
        if endpoint.startswith("https://"):
            targets.append(("provider", f"{endpoint}/models"))
        targets.append(("googleapis", "https://generativelanguage.googleapis.com/"))
        # v13.6 field audit ("API-te connectivity-te kono somossa ache kina"):
        # the diagnosis must probe EVERY host the user's own APIs use — their
        # three reasoning APIs are Gemini (googleapis above), Groq and
        # OpenRouter, so those two are now named, probed, and reported too.
        targets.append(("groq", "https://api.groq.com/openai/v1/models"))
        targets.append(("openrouter", "https://openrouter.ai/api/v1/models"))
        results: list[str] = []
        ok_all = True
        for name, url in targets:
            # v13.8: 5s per host (was 8) — six probes must never push the whole
            # doctor past the self-test's own ToolInvoke deadline on a bad network.
            ok, detail = probe(url, timeout=5.0)
            # A models endpoint answers 401/403 without a key — that PROVES the
            # host is reachable. Only a transport failure is a network problem.
            if not ok and "HTTP error" in detail:
                ok, detail = True, "reachable — the server answered (no key sent)"
            ok_all = ok_all and ok
            # "ok" only for a plain reachable probe; a named detail (the 401
            # case above) is shown as-is so the reader sees WHY it counts as ok.
            shown = detail if (ok and detail != "reachable") else ("ok" if ok else detail)
            results.append(f"{name}({host_of(url)}): {shown}")
        try:
            import urllib.request
            proxies = urllib.request.getproxies()
        except Exception:  # noqa: BLE001
            proxies = {}
        proxy_text = ", ".join(f"{k}={v}" for k, v in proxies.items()) if proxies else "none"
        return ok_all, "; ".join(results) + f"; system proxy: {proxy_text}"

    checks.append(_check("home", home_dir))
    checks.append(_check("capture", capture))
    checks.append(_check("input", input_stack))
    checks.append(_check("browser", browser_stack))
    checks.append(_check("uia", uia_stack))
    checks.append(_check("launcher", launcher))
    checks.append(_check("audio", audio_stack))

    def audio_live() -> tuple[bool, str]:
        # v13.4 field fix (runtime.log 2026-12-24): the module-presence check
        # above said "audio ok" while every volume verb crashed on the shipped
        # pycaw API change — the user's diagnosis attempt could not see it. One
        # LIVE volume read (the same call the verbs make) so a broken backend
        # is named here, in the diagnosis, not in a crash afterwards.
        ctl = getattr(ex, "system", None)
        if ctl is None:
            return False, "audio control not wired (construction failed at startup)"
        out = ctl.get_volume()
        return True, f"live volume read: {out.get('level')}% muted={out.get('muted')}"

    checks.append(_check("audio_live", audio_live))
    checks.append(_check("radio", radio_stack))
    checks.append(_check("network", network))

    def vision() -> tuple[bool, str]:
        # v13.5 field fix (user report 2026-12-24: "screen read korte pare na" —
        # "agent still cannot read the screen — check it"): one REAL tiny-image
        # probe through the exact call the screen verbs make, so the diagnosis
        # itself now says whether screen reading can work on this machine, and
        # if not, the named reason — not a shrug. The probe sends a 1×1 white
        # PNG (a few dozen bytes) to the configured vision provider.
        # v13.8: bounded — the probe runs in a daemon thread with a hard 30 s
        # wait, so a dead network can never hold the diagnosis (or the device
        # self-test that runs it) hostage.
        if router is None:
            return False, "no AI provider configured — screen reading needs one vision-capable model"
        import threading
        from .screen import png_bytes
        tiny = png_bytes(b"\xff\xff\xff", 1, 1)
        box: dict = {}

        def _probe_vision() -> None:
            try:
                box["reply"] = router.describe_image(
                    tiny, "This is a connectivity check. Reply with the single word: ok")
            except Exception as exc:  # noqa: BLE001 — a diagnosis never crashes
                box["exc"] = exc

        worker = threading.Thread(target=_probe_vision, daemon=True)
        worker.start()
        worker.join(VISION_PROBE_S)
        if worker.is_alive():
            return False, (f"vision probe did not answer within {int(VISION_PROBE_S)} seconds "
                           "(slow or blocked network)")
        if "exc" in box:
            return False, str(box["exc"])[:220]
        return True, f"vision live probe ok: {str(box.get('reply'))[:60]}"

    checks.append(_check("vision", vision))
    if router is not None:
        for p in getattr(router, "_providers", []):
            name = type(p).__name__.replace("Provider", "").lower()
            has_key = bool(getattr(p, "_api_key", "") or getattr(p, "key", ""))

            def one(name=name, p=p, has_key=has_key):
                return has_key or getattr(p, "mock", False), f"provider {name}: key={has_key}"

            checks.append(_check(f"provider:{name}", one))

    problems = [c["name"] for c in checks if not c["ok"]]
    summary = ("All systems OK" if not problems
               else f"{len(problems)} problem(s): " + ", ".join(problems))
    return {"ok": not problems, "problems": problems,
            "checks": checks, "summary": summary}
