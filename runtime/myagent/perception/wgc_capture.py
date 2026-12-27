"""v13.20 — Windows.Graphics.Capture (WGC) window capture, Tier 3.

The mss backend (capture.WindowsCaptureBackend) grabs a window's screen
RECTANGLE with GDI BitBlt — whatever is physically drawn there, including
other windows on top of it. WGC is the modern Windows capture API
(Win10 1803+): it captures the window's own surface, so an occluded or
background window is captured cleanly, at its true size.

Design (safe rollout):

* ``WgcWindowCapture`` — the real WGC path (winsdk session + D3D11 texture
  readback). Every COM call is HRESULT-checked; any failure raises a named
  ``ToolFailed`` — nothing is fabricated, ever.
* ``WindowCapture`` — the selector the Broker actually uses. WGC first;
  on ANY failure it falls back to the mss backend and records
  ``last_source`` ("wgc" | "mss") + ``last_note`` (why), so the worst case
  on a machine where WGC misbehaves is exactly today's behaviour — and
  the evidence/log says which path took the picture.

The session lifecycle (create item from HWND → frame pool → session →
first frame) uses only synchronous WinRT calls. Pixel readback goes
through the standard D3D11 staging-texture route. All of it is
Windows-only; off-Windows the backend raises immediately and the
selector's fallback (also Windows-only) raises its own named failure.
"""
from __future__ import annotations

import ctypes
import logging

from ..errors import ToolFailed
from .capture import Frame, WindowsCaptureBackend

log = logging.getLogger(__name__)

# ── D3D11 constants (stable ABI values from d3d11.h/dxgiformat.h) ──────────
_DXGI_FORMAT_B8G8R8A8_UNORM = 87
_D3D11_USAGE_STAGING = 3
_D3D11_CPU_ACCESS_READ = 0x20000
_D3D11_RESOURCE_MISC_SHARED = 0x2
_S_OK = 0


def _check(hr: int, what: str) -> None:
    if hr != _S_OK:
        raise ToolFailed(f"WGC: {what} failed (HRESULT 0x{hr & 0xFFFFFFFF:08X})")


def _vtable(ptr, index: int):
    """The index-th function pointer of a COM object's vtbl as a callable
    with the standard ctypes COM calling convention (thiscall-ish: the
    object pointer is the implicit first argument)."""
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))
    fn = ctypes.cast(vtbl[0], ctypes.POINTER(ctypes.c_void_p))[index]
    return fn


class _TextureDesc(ctypes.Structure):
    _fields_ = [("Width", ctypes.c_uint), ("Height", ctypes.c_uint),
                ("MipLevels", ctypes.c_uint), ("ArraySize", ctypes.c_uint),
                ("Format", ctypes.c_int), ("SampleDescCount", ctypes.c_uint),
                ("SampleDescQuality", ctypes.c_uint), ("Usage", ctypes.c_int),
                ("BindFlags", ctypes.c_uint), ("CPUAccessFlags", ctypes.c_uint),
                ("MiscFlags", ctypes.c_uint)]


class _MappedSubresource(ctypes.Structure):
    _fields_ = [("pData", ctypes.c_void_p), ("RowPitch", ctypes.c_uint),
                ("DepthPitch", ctypes.c_uint)]


# IIDs
_IID_IDXGI_DEVICE = (0x54EC77FA, 0x1377, 0x44E6, (0x8C, 0x22, 0x8C, 0x7B, 0x5B, 0xDB, 0xAF, 0x4A))
_IID_ID3D11_TEXTURE2D = (0x6F16EAB0, 0xDB11, 0x4E8F, (0xB3, 0x6F, 0x0A, 0x2F, 0x19, 0x6D, 0x7E, 0xD9))


def _guid_bytes(t) -> bytes:
    d1, d2, d3, d4 = t
    return (ctypes.c_uint(d1).value.to_bytes(4, "little")
            + d2.to_bytes(2, "little") + d3.to_bytes(2, "little") + bytes(d4))


class WgcWindowCapture:
    """One method, same contract as WindowsCaptureBackend: grab a window by
    title or raise ToolFailed. Windows-only; raises immediately elsewhere."""

    def grab(self, window_title: str) -> Frame:  # pragma: no cover - Windows only
        try:
            import winsdk  # noqa: F401  (pywinrt — graphics capture bindings)
            import pygetwindow
        except ImportError as exc:
            raise ToolFailed(f"WGC backend unavailable (needs Windows + winsdk): {exc}") from exc
        wins = [w for w in pygetwindow.getWindowsWithTitle(window_title) if w.visible]
        if not wins:
            raise ToolFailed(f"no visible window matches {window_title!r}")
        win = wins[0]
        png, width, height = self._capture_hwnd(int(win._hWND))
        dpi = self._dpi_for(int(win._hWND))
        return Frame(png=png, dpi=dpi, window_title=win.title,
                     width=width, height=height)

    # ── the WGC session + readback (canonical recipe, HRESULT-checked) ────
    def _capture_hwnd(self, hwnd: int) -> tuple[bytes, int, int]:  # pragma: no cover
        from winsdk.windows.graphics.capture import (
            Direct3D11CaptureFramePool, GraphicsCaptureItem)
        from winsdk.windows.graphics.directx import DirectXPixelFormat
        from winsdk.windows.graphics.directx.direct3d11 import IDirect3DDevice

        item = GraphicsCaptureItem.CreateFromWindowId(ctypes.c_void_p(hwnd))
        size = item.Size
        device, ctx, dxgi_device = self._create_d3d11()
        try:
            winrt_device = self._winrt_device(device, dxgi_device, IDirect3DDevice)
            pool = Direct3D11CaptureFramePool.Create(
                winrt_device, DirectXPixelFormat.B8G8R8A8_UINT, 1, size)
            session = pool.CreateCaptureSession(item)
            try:
                session.IsCursorCaptureEnabled = False
                session.StartCapture()
                frame = None
                import time as _time
                deadline = _time.time() + 3.0
                while frame is None and _time.time() < deadline:
                    frame = pool.TryGetNextFrame()
                    if frame is None:
                        _time.sleep(0.05)
                if frame is None:
                    raise ToolFailed("WGC: no frame arrived within 3s "
                                     f"for a {size.Width}x{size.Height} window")
                return self._frame_to_png(frame, device, ctx, size.Width, size.Height)
            finally:
                session.Close()
                pool.Close()
        finally:
            self._release_all(device, ctx, dxgi_device)

    def _create_d3d11(self):  # pragma: no cover - Windows only
        d3d11 = ctypes.WinDLL("d3d11.dll")
        d3d11.D3D11CreateDevice.restype = ctypes.c_long
        device = ctypes.c_void_p()
        ctx = ctypes.c_void_p()
        hr = d3d11.D3D11CreateDevice(None, 1, None, 0, None, 0, 7,
                                     ctypes.byref(device), None,
                                     ctypes.byref(ctx))
        _check(hr, "D3D11CreateDevice")
        # QueryInterface(device, IID_IDXGIDevice) — vtbl slot 0.
        qi = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
            _vtable(device, 0))
        dxgi_device = ctypes.c_void_p()
        hr = qi(device, ctypes.c_buffer(_guid_bytes(_IID_IDXGI_DEVICE)),
                ctypes.byref(dxgi_device))
        _check(hr, "QueryInterface(IDXGIDevice)")
        return device, ctx, dxgi_device

    def _winrt_device(self, _device, dxgi_device, device_cls):  # pragma: no cover
        # CreateDirect3D11DeviceFromDXGIDevice (d3d11.dll) → IInspectable,
        # wrapped as the winsdk IDirect3DDevice the frame pool wants.
        create = ctypes.windll.d3d11.CreateDirect3D11DeviceFromDXGIDevice
        create.restype = ctypes.c_long
        create.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        inspectable = ctypes.c_void_p()
        hr = create(dxgi_device, ctypes.byref(inspectable))
        _check(hr, "CreateDirect3D11DeviceFromDXGIDevice")
        return device_cls._from_ptr(inspectable)

    def _frame_to_png(self, frame, device, ctx, width, height):  # pragma: no cover
        # frame.Surface (IDirect3DSurface) → ID3D11Texture2D via QI on its
        # IUnknown. pywinrt objects carry their ABI pointer as _ptr.
        surface = frame.Surface
        raw = getattr(surface, "_ptr", None)
        if raw is None:
            raise ToolFailed("WGC: cannot reach the frame surface pointer")
        surface_ptr = ctypes.c_void_p(raw)
        qi = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
            _vtable(surface_ptr, 0))
        texture = ctypes.c_void_p()
        hr = qi(surface_ptr, ctypes.c_buffer(_guid_bytes(_IID_ID3D11_TEXTURE2D)),
                ctypes.byref(texture))
        _check(hr, "QueryInterface(ID3D11Texture2D)")
        desc = _TextureDesc()
        # ID3D11Texture2D::GetDesc — vtbl slot 6 (3 IUnknown + 3 ID3D11Resource).
        get_desc = ctypes.WINFUNCTYPE(None, ctypes.c_void_p,
                                      ctypes.POINTER(_TextureDesc))(_vtable(texture, 6))
        get_desc(texture, ctypes.byref(desc))
        # Staging texture (CPU-readable), then CopyResource + Map.
        # ID3D11Device::CreateTexture2D — slot 5; context CopyResource — the
        # canonical copy slot; Map/Unmap — slots 7/8 of ID3D11DeviceContext.
        create_tex = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                        ctypes.POINTER(_TextureDesc), ctypes.c_void_p,
                                        ctypes.POINTER(ctypes.c_void_p))(
            _vtable(device, 5))
        staging_desc = _TextureDesc(
            Width=desc.Width, Height=desc.Height, MipLevels=1, ArraySize=1,
            Format=_DXGI_FORMAT_B8G8R8A8_UNORM, SampleDescCount=1,
            SampleDescQuality=0, Usage=_D3D11_USAGE_STAGING, BindFlags=0,
            CPUAccessFlags=_D3D11_CPU_ACCESS_READ, MiscFlags=0)
        staging = ctypes.c_void_p()
        hr = create_tex(device, ctypes.byref(staging_desc), None, ctypes.byref(staging))
        _check(hr, "CreateTexture2D(staging)")
        try:
            copy_res = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p,
                                          ctypes.c_void_p)(_vtable(ctx, 47))
            copy_res(ctx, staging, texture)
            # Map: (context, resource, subresource, maptype=1 READ, flags=0, &mapped)
            map_fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p,
                                        ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
                                        ctypes.POINTER(_MappedSubresource))(
                _vtable(ctx, 7))
            mapped = _MappedSubresource()
            hr = map_fn(ctx, staging, 0, 1, 0, ctypes.byref(mapped))
            _check(hr, "ID3D11DeviceContext::Map(staging)")
            try:
                row_bytes = desc.Width * 4
                buffer = ctypes.string_at(mapped.pData, mapped.RowPitch * desc.Height)
                rows = [buffer[i * mapped.RowPitch: i * mapped.RowPitch + row_bytes]
                        for i in range(desc.Height)]
                from PIL import Image
                img = Image.frombytes("RGBA", (desc.Width, desc.Height),
                                      b"".join(rows), "raw", "BGRA")
            finally:
                unmap = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p,
                                           ctypes.c_uint)(_vtable(ctx, 8))
                unmap(ctx, staging, 0)
            import io as _io
            buf = _io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue(), desc.Width, desc.Height
        finally:
            self._release(staging)
            self._release(texture)

    @staticmethod
    def _release(ptr) -> None:  # pragma: no cover - Windows only
        if ptr:
            release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(
                _vtable(ptr, 2))
            release(ptr)

    def _release_all(self, *ptrs) -> None:  # pragma: no cover - Windows only
        for ptr in ptrs:
            self._release(ptr)

    @staticmethod
    def _dpi_for(hwnd: int) -> int:  # pragma: no cover - Windows only
        try:
            fn = ctypes.windll.user32.GetDpiForWindow
            fn.argtypes = [ctypes.c_void_p]
            fn.restype = ctypes.c_uint
            return int(fn(ctypes.c_void_p(hwnd)) or 96)
        except Exception:  # noqa: BLE001
            return 96


class WindowCapture:
    """Selector: WGC first, mss fallback — the Broker's backend from v13.20.

    ``last_source``/``last_note`` say honestly which path took the last
    picture and (on fallback) why WGC didn't. Injected backends keep this
    testable off-Windows."""

    def __init__(self, wgc=None, fallback=None):
        self.wgc = wgc if wgc is not None else WgcWindowCapture()
        self.fallback = fallback if fallback is not None else WindowsCaptureBackend()
        self.last_source = ""
        self.last_note = ""

    def grab(self, window_title: str) -> Frame:
        try:
            frame = self.wgc.grab(window_title)
            self.last_source = "wgc"
            self.last_note = ""
            return frame
        except Exception as exc:  # noqa: BLE001 — ANY WGC failure falls back
            self.last_source = "mss"
            self.last_note = f"WGC unavailable ({type(exc).__name__}: {exc}) — mss used"
            log.warning("capture: %s", self.last_note)
            return self.fallback.grab(window_title)
