#!/usr/bin/env python3
"""AURA local grounding server (v13.22 Tier 4 — a tool for YOUR machine).

Runs a small vision-grounding model locally and answers AURA's grounder
protocol (see `make_http_grounder` in runtime/myagent/tools/vision_control.py):

    POST {"image_b64": "<base64 PNG>", "prompt": "<what to find>"}
    ->   {"x": <0..1>, "y": <0..1>}      the element's centre, normalized
    ->   {"x": null, "y": null}          the model found nothing

Point AURA at this server with the environment variable
AURA_GROUNDING_URL=http://127.0.0.1:8765/ground and AURA asks THIS model
before it ever sends a screenshot to the cloud. Server down / model unsure
=> AURA falls back to its cloud rungs automatically; nothing breaks.

This script is NOT part of the AURA build (the installer ships only the
runtime). torch/transformers are loaded lazily with importlib from your own
Python environment, so importing this file — and `--help` — works before you
install anything, and the app's SBOM rightly does not list them.

Backends:
  qwen       Qwen/Qwen2.5-VL-3B-Instruct — accurate; wants a GPU (~7 GB VRAM)
  florence   microsoft/Florence-2-large  — light, CPU-friendly, less accurate

Install (once), from the guide in docs/local-grounding-guide.md:
    pip install transformers pillow qwen-vl-utils einops timm
    pip install torch --index-url https://download.pytorch.org/whl/cu124   # GPU
  or simply:  pip install torch                                           # CPU

Run:
    python grounding_server.py                  # qwen on 127.0.0.1:8765
    python grounding_server.py --backend florence
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


# ── pure helpers (unit-tested in tests/test_grounding_server.py) ────────────
def norm_point(x, y):
    """One raw model coordinate pair → {"x","y"} in 0..1, or None.

    Same rule as AURA's `_norm_coord`: 0..1 passes through, values in
    (1, 1000] are thousandths, anything else (or a bool/str/None) is refused
    — a bad coordinate must never become a click."""
    def _one(v):
        if isinstance(v, bool):
            return None
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        if 0.0 <= f <= 1.0:
            return f
        if 1.0 < f <= 1000.0:
            return f / 1000.0
        return None

    nx, ny = _one(x), _one(y)
    if nx is None or ny is None:
        return None
    return {"x": nx, "y": ny}


def bbox_center_norm(bbox, width: int, height: int):
    """[x1, y1, x2, y2] in PIXELS → centre as {"x","y"} in 0..1 (clamped)."""
    if not width or not height:
        return None
    try:
        x1, y1, x2, y2 = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return None
    if x2 <= x1 or y2 <= y1:
        return None
    cx = min(1.0, max(0.0, (x1 + x2) / 2.0 / width))
    cy = min(1.0, max(0.0, (y1 + y2) / 2.0 / height))
    return {"x": cx, "y": cy}


_POINT_RE = re.compile(r'"x"\s*:\s*(-?\d+(?:\.\d+)?)\s*,\s*"y"\s*:\s*(-?\d+(?:\.\d+)?)')


def parse_point_json(text: str):
    """A VLM reply like '{"x": 500, "y": 250}' (fences/prose tolerated) →
    normalized {"x","y"} or None."""
    if not isinstance(text, str):
        return None
    match = _POINT_RE.search(text)
    if not match:
        return None
    return norm_point(float(match.group(1)), float(match.group(2)))


# ── model backends (lazy torch/transformers — see module docstring) ─────────
def _load(name: str):
    import importlib

    try:
        return importlib.import_module(name)
    except ImportError as exc:
        raise SystemExit(
            f"missing Python package '{name}'. Install the server deps first:\n"
            "  pip install transformers pillow qwen-vl-utils einops timm\n"
            "  pip install torch            (CPU)   — or the CUDA wheel for a GPU\n"
            "See docs/local-grounding-guide.md.") from exc


def _device_and_dtype(torch):
    if torch.cuda.is_available():
        return "cuda", torch.bfloat16
    return "cpu", torch.float32


def _from_pretrained(cls, model_id: str, dtype=None, **kw):
    """transformers renamed torch_dtype → dtype; accept either spelling."""
    for key in ("torch_dtype", "dtype"):
        try:
            return cls.from_pretrained(model_id, **{key: dtype}, **kw) if dtype else \
                cls.from_pretrained(model_id, **kw)
        except TypeError:
            continue
    return cls.from_pretrained(model_id, **kw)


class QwenGrounder:
    """Qwen2.5-VL: ask for a JSON point, parse it strictly."""

    def __init__(self, model_id: str = "Qwen/Qwen2.5-VL-3B-Instruct"):
        torch = _load("torch")
        tf = _load("transformers")
        self._torch = torch
        self.device, dtype = _device_and_dtype(torch)
        print(f"[grounding] loading {model_id} on {self.device} "
f"(first run downloads the weights)…", flush=True)
        self.processor = tf.AutoProcessor.from_pretrained(model_id)
        model_cls = getattr(tf, "Qwen2_5_VLForConditionalGeneration")
        self.model = _from_pretrained(model_cls, model_id, dtype=dtype).to(self.device)
        self.model.eval()
        print("[grounding] model ready", flush=True)

    def locate(self, image, target: str):
        prompt = (
            f'Locate this UI element on the screen: "{target}". '
            'Reply with ONLY a JSON object like {"x": 500, "y": 500} giving the '
            "centre of the element in 0-1000 relative coordinates "
            "(x=0 is the left edge, y=0 is the top edge).")
        messages = [{"role": "user", "content": [
            {"type": "image", "image": image},
            {"type": "text", "text": prompt}]}]
        text = self.processor.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True)
        inputs = self.processor(text=[text], images=[image],
                                padding=True, return_tensors="pt")
        inputs = {k: v.to(self.device) for k, v in inputs.items()
                  if hasattr(v, "to")}
        with self._torch.no_grad():
            out = self.model.generate(**inputs, max_new_tokens=48, do_sample=False)
        trimmed = out[:, inputs["input_ids"].shape[1]:]
        reply = self.processor.batch_decode(trimmed, skip_special_tokens=True)[0]
        return parse_point_json(reply)


class FlorenceGrounder:
    """Florence-2 phrase grounding: first bbox's centre, normalized."""

    TASK = "<CAPTION_TO_PHRASE_GROUNDING>"

    def __init__(self, model_id: str = "microsoft/Florence-2-large"):
        torch = _load("torch")
        tf = _load("transformers")
        self._torch = torch
        self.device, dtype = _device_and_dtype(torch)
        print(f"[grounding] loading {model_id} on {self.device} "
f"(first run downloads the weights)…", flush=True)
        self.processor = tf.AutoProcessor.from_pretrained(
            model_id, trust_remote_code=True)
        self.model = _from_pretrained(
            tf.AutoModelForCausalLM, model_id, dtype=dtype,
            trust_remote_code=True).to(self.device)
        self.model.eval()
        print("[grounding] model ready", flush=True)

    def locate(self, image, target: str):
        inputs = self.processor(
            text=self.TASK + target, images=image, return_tensors="pt")
        inputs = {k: v.to(self.device) for k, v in inputs.items()
                  if hasattr(v, "to")}
        with self._torch.no_grad():
            out = self.model.generate(
                input_ids=inputs["input_ids"],
                pixel_values=inputs["pixel_values"],
                max_new_tokens=256, do_sample=False, num_beams=3)
        text = self.processor.batch_decode(out, skip_special_tokens=False)[0]
        parsed = self.processor.post_process_generation(
            text, task=self.TASK, image_size=image.size)
        boxes = ((parsed.get(self.TASK) or {}).get("bboxes")) or []
        if not boxes:
            return None
        return bbox_center_norm(boxes[0], image.size[0], image.size[1])


# ── HTTP server: AURA's protocol, nothing else ──────────────────────────────
def make_handler(locate):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 (stdlib name)
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            raw = self.rfile.read(length) if length > 0 else b""
            try:
                payload = json.loads(raw.decode("utf-8"))
                image_b64 = payload["image_b64"]
                prompt = str(payload["prompt"]).strip()
                if not image_b64 or not prompt:
                    raise ValueError("image_b64 and prompt are required")
            except Exception as exc:  # noqa: BLE001 — bad request, named honestly
                return self._reply(400, {"error": f"bad request: {exc}"})
            try:
                from PIL import Image

                image = Image.open(io.BytesIO(
                    base64.b64decode(image_b64))).convert("RGB")
            except Exception as exc:  # noqa: BLE001
                return self._reply(400, {"error": f"invalid image: {exc}"})
            try:
                hit = locate(image, prompt)
            except Exception as exc:  # noqa: BLE001 — AURA falls back to cloud
                print(f"[grounding] model error for {prompt!r}: "
f"{type(exc).__name__}: {exc}", flush=True)
                return self._reply(500, {"error": f"{type(exc).__name__}: {exc}"})
            print(f"[grounding] {prompt!r} -> {hit}", flush=True)
            return self._reply(200, hit if hit else {"x": None, "y": None})

        def _reply(self, code: int, body: dict) -> None:
            data = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, fmt, *args):  # keep the console readable
            pass

    return Handler


def build_server(locate, host: str, port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(locate))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backend", choices=("qwen", "florence"), default="qwen",
                        help="qwen = accurate, needs a GPU; florence = light, CPU-ok")
    parser.add_argument("--model", default=None,
                        help="override the Hugging Face model id")
    parser.add_argument("--host", default="127.0.0.1",
                        help="bind address (loopback only — do not expose)")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)

    if args.backend == "qwen":
        grounder = QwenGrounder(args.model or "Qwen/Qwen2.5-VL-3B-Instruct")
    else:
        grounder = FlorenceGrounder(args.model or "microsoft/Florence-2-large")

    server = build_server(grounder.locate, args.host, args.port)
    print(f"[grounding] listening on http://{args.host}:{args.port}/ground", flush=True)
    print("[grounding] set AURA_GROUNDING_URL to that URL, then restart AURA. "
          "Ctrl+C stops this server.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[grounding] stopped — AURA will use its cloud rungs again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
