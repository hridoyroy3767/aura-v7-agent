"""P6 — OCR & UI context: turn a captured frame into text the agent can read, and nothing more.

The contract's rule for this node is one line and it is the whole design:

    When a UIA tree exists it wins over raw text
    (when a UI Automation tree is available it takes precedence over OCR text)

Why: OCR is pixels guessed into glyphs — it misreads `1` as `l`, drops diacritics, and stitches
columns together. A UIA tree is the application's own statement of what is on screen. So:

  1. if the frame has a UI tree, the tree wins and OCR is not even run;
  2. otherwise OCR runs through an injected backend (Windows OCR / PaddleOCR on a real machine);
  3. **every byte that comes out is `trust: untrusted`** — a screen is not the user.

Nothing here invents text. No backend → the extractor raises `ToolFailed` and says so; the
caller gets no output rather than plausible-looking garbage. The output is a `RawInput` whose
`trust` is fixed at construction: there is no constructor path that yields `trusted`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..errors import ToolFailed
from .capture import Frame
from .untrusted import Untrusted, label

# v13.26.38 (audit2 BUG-03): ONE shared OCR worker. The .37 fix created a
# fresh pool per call, so every hung WinRT call leaked another thread;
# a single worker bounds the damage to one thread, and queued calls are
# cancelled on timeout instead of piling up behind a hung predecessor.
import concurrent.futures as _futures  # noqa: E402
_OCR_POOL = _futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="aura-ocr")

#: the single trust value any perception output can carry
TRUST = "untrusted"

#: OCR of a dense screen can be long; the router caps what reaches a prompt anyway. This cap
#: is about not holding a megabyte of glyph-soup in memory, not about privacy.
MAX_TEXT_CHARS = 20_000


@dataclass(frozen=True)
class UiNode:
    """One node of the accessibility tree. `name` is what a screen reader would say."""
    name: str
    control_type: str = "text"
    automation_id: str = ""
    value: str = ""


class OcrBackend(Protocol):
    """Runs OCR over a PNG. Real backends: Windows.Media.Ocr, PaddleOCR."""

    def read(self, png: bytes) -> str: ...


@dataclass
class RawInput:
    """What leaves perception. `trust` is not a parameter: it is always untrusted."""
    kind: str                      # "screen" | "ocr" | "ui_tree"
    text: str
    source: str                    # e.g. "window:Notepad"
    ui_tree: list[UiNode] = field(default_factory=list)
    trust: str = field(default=TRUST, init=False)      # ← fixed, cannot be passed in
    signals: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        object.__setattr__(self, "signals", label(self.text, self.source).signals)
        object.__setattr__(self, "text", self.text[:MAX_TEXT_CHARS])

    @property
    def suspicious(self) -> bool:
        return bool(self.signals)

    def as_untrusted(self) -> Untrusted:
        return label(self.text, self.source)

    def to_dict(self) -> dict:
        return {"kind": self.kind, "source": self.source, "trust": self.trust,
                "chars": len(self.text), "signals": list(self.signals),
                "ui_nodes": len(self.ui_tree)}


# ── what the UI tree contributes ────────────────────────────────────────────
#: control types that hold *data the user would read*, in the order a person reads them
READABLE_TYPES = ("text", "edit", "document", "listitem", "hyperlink", "datagrid", "table",
                  "menuitem", "button", "tab", "checkbox", "combobox")


def tree_to_text(nodes: list[UiNode]) -> str:
    """Flatten a UI tree into lines a model can read. One line per node, name then value.

    Deterministic: same tree → same string. That is what makes a trace replayable.
    """
    parts: list[str] = []
    for n in nodes:
        name = (n.name or "").strip()
        value = (n.value or "").strip()
        if not name and not value:
            continue
        if value and name:
            parts.append(f"{name}: {value}")
        else:
            parts.append(name or value)
    return "\n".join(parts)


def looks_like_password(node: UiNode) -> bool:
    """A password field's *value* must never be read out, whatever OCR saw there."""
    blob = f"{node.name} {node.automation_id}".lower()
    return any(w in blob for w in ("password", "passwd", "পাসওয়ার্ড", "pin code", "secret"))


def scrub_tree(nodes: list[UiNode]) -> list[UiNode]:
    """Drop password-field values from a tree before it becomes text.

    The node stays (the agent should know a password box exists and is empty); only its
    value is replaced. Reading a masked field's value is the one thing OCR sometimes manages.
    """
    out: list[UiNode] = []
    for n in nodes:
        if looks_like_password(n) and n.value:
            out.append(UiNode(name=n.name, control_type=n.control_type,
                              automation_id=n.automation_id, value="[redacted]"))
        else:
            out.append(n)
    return out


# ── OCR hygiene ─────────────────────────────────────────────────────────────
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WS = re.compile(r"[ \t]+")


def clean_ocr(text: str) -> str:
    """Normalise OCR output *without* rewriting what it says.

    Strips control characters and runaway whitespace, keeps every letter, digit and
    diacritic. Untrusted labelling is not sanitising: the words stay, the label travels.
    """
    text = _CTRL.sub(" ", text or "")
    text = _WS.sub(" ", text)
    lines = [ln.strip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if ln or (out and out[-1]):        # collapse runs of blank lines to one
            out.append(ln)
    return "\n".join(out).strip()


# ── the real Windows provider ───────────────────────────────────────────────
class WindowsOcrBackend:
    """Windows.Media.Ocr through `winsdk` — the real P6 OCR provider.

    Import-guarded: `winsdk` exists only on Windows, so the import happens inside
    the call and a missing package is a loud error the extractor turns into
    `E_TOOL_FAILED`, never a silent empty read. The async WinRT call is wrapped
    in `asyncio.run` because `read()` is synchronous by contract.
    """

    def read(self, png: bytes) -> str:
        try:
            import winsdk  # noqa: F401 — presence check with a clear error message
        except ImportError as exc:
            raise RuntimeError(f"Windows OCR unavailable: {exc}") from exc

        # v13.26.38 (audit2 BUG-03): EVERY path goes through the bounded
        # worker now — the old no-loop branch ran asyncio.run inline with
        # NO timeout at all, so a hung WinRT call froze the caller forever
        # whenever OCR was invoked off-loop.
        # v13.10 field fix (user runtime-3.log 2026-12-24 — "স্ক্রিনে কী লেখা আছে"
        # never worked on the installed build): the packaged runtime dispatches
        # every op ON its own asyncio loop, and asyncio.run() inside a running
        # loop raises "cannot be called from a running event loop" BEFORE the
        # coroutine is awaited — the coroutine died un-awaited (the log's
        # RuntimeWarning), the executor's except-clause swallowed the error and
        # OCR silently returned "" — on EVERY packaged run, forever. The same
        # thread-pool pattern radio.py already uses for its async work: run the
        # coroutine on a private thread with its own loop, bounded by a timeout.
        # Factory, not a coro object: the coroutine is created INSIDE the
        # worker, so a queued call cancelled before it starts has nothing
        # to leak (v13.26.39 BUG-02 — no more "never awaited" warnings).
        return self._await_bounded(lambda: self._recognize(png))

    @staticmethod
    def _await_bounded(coro_or_factory, timeout: float = 60.0) -> str:
        """Run `coro` on a private thread, giving up after `timeout` seconds.

        v13.26.37 (production audit OCR-01): the old `with ThreadPoolExecutor`
        form called shutdown(wait=True) on exit, so a hung WinRT OCR call
        blocked the caller until it returned — the 60 s timeout bounded
        nothing. v13.26.38 (audit2 BUG-03): the worker is now the single
        SHARED pool thread — a hung call occupies that one thread (bounded
        leak), later calls queue behind it and are cancelled on their own
        timeout instead of spawning fresh threads. The caller still gets
        its TimeoutError on time either way.
        """
        import asyncio

        def _runner():
            coro = coro_or_factory() if callable(coro_or_factory) else coro_or_factory
            return asyncio.run(coro)

        fut = _OCR_POOL.submit(_runner)
        try:
            return fut.result(timeout=timeout)
        except _futures.TimeoutError:
            # v13.26.39: if the call never started, cancel() succeeds and a
            # passed-in coroutine object must be closed explicitly —
            # otherwise GC emits "coroutine was never awaited" (seen in CI).
            # Factory callers have nothing to close: no coro exists yet.
            if fut.cancel() and not callable(coro_or_factory):
                coro_or_factory.close()
            raise

    def read_boxes(self, png: bytes) -> list[dict]:
        """v13.26.47 (audit V-02): word boxes with pixel rects — the raw
        material for locating on-screen TEXT without cloud vision. Same
        bounded worker + presence check as read(); any failure degrades to
        [] (the locate ladder falls through honestly, never guesses)."""
        try:
            import winsdk  # noqa: F401
        except ImportError as exc:
            raise RuntimeError(f"Windows OCR unavailable: {exc}") from exc
        return self._await_bounded(lambda: self._recognize_boxes(png))

    @staticmethod
    async def _recognize_result(png: bytes):
        from winsdk.windows.graphics.imaging import BitmapDecoder
        from winsdk.windows.media.ocr import OcrEngine
        from winsdk.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

        stream = InMemoryRandomAccessStream()
        writer = DataWriter(stream)
        writer.write_bytes(png)
        await writer.store_async()
        writer.detach_stream()  # the writer must not close the stream we still need
        writer.close()
        stream.seek(0)
        decoder = await BitmapDecoder.create_async(stream)
        bitmap = await decoder.get_software_bitmap_async()
        engine = OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            from winsdk.windows.globalization import Language

            engine = OcrEngine.try_create_from_language(Language("en-US"))
        if engine is None:
            raise RuntimeError("no OCR engine for any available language")
        return await engine.recognize_async(bitmap)

    @staticmethod
    async def _recognize(png: bytes) -> str:
        result = await WindowsOcrBackend._recognize_result(png)
        return result.text or ""

    @staticmethod
    async def _recognize_boxes(png: bytes) -> list[dict]:
        result = await WindowsOcrBackend._recognize_result(png)
        boxes: list[dict] = []
        for line in (result.lines or []):
            for word in (line.words or []):
                rect = word.bounding_rect
                boxes.append({
                    "text": word.text or "",
                    "x": float(rect.x), "y": float(rect.y),
                    "w": float(rect.width), "h": float(rect.height),
                })
        return boxes


# ── the extractor ───────────────────────────────────────────────────────────
@dataclass
class ContextExtractor:
    """Frame in, `RawInput` out. The tree beats the pixels; the pixels are only a fallback."""
    ocr: OcrBackend | None = None
    #: a callable that returns the UI tree for a frame, if the host can provide one
    ui_tree: Any = None            # callable(Frame) -> list[UiNode] | None

    def extract(self, frame: Frame, *, source: str | None = None) -> RawInput:
        where = source or f"window:{frame.window_title}"

        nodes = self._tree(frame)
        if nodes is not None and any(n.name or n.value for n in nodes):
            # 1. a tree is the application's own account of itself — it wins, OCR is not run
            safe = scrub_tree(nodes)
            return RawInput(kind="ui_tree", text=tree_to_text(safe), source=where, ui_tree=safe)

        # 2. no tree → OCR, behind an injected backend
        if self.ocr is None:
            raise ToolFailed("no OCR backend installed (needs Windows OCR or PaddleOCR) "
                             "and no UI tree for this frame")
        try:
            raw = self.ocr.read(frame.png)
        except Exception as exc:                       # a broken OCR run must not kill the task
            raise ToolFailed(f"OCR failed: {exc}") from exc
        return RawInput(kind="ocr", text=clean_ocr(raw), source=where)

    def _tree(self, frame: Frame) -> list[UiNode] | None:
        if self.ui_tree is None:
            return None
        try:
            nodes = self.ui_tree(frame)
        except Exception:
            return None            # a tree that cannot be read is "no tree", never a guess
        return list(nodes) if nodes else None
