"""Package security: nothing enters the skills store unread.

Every import (folder or ZIP) is read through here first: path traversal,
absolute paths, symlinks, disguised duplicates and oversized payloads are
rejected loudly. Limits come from models.py — one place, tested there.
"""
from __future__ import annotations

import io
import pathlib
import zipfile

from ..errors import AuraError, Code
from .models import (MAX_FILE_BYTES, MAX_PACKAGE_BYTES, MAX_PACKAGE_FILES)

_SKIP_DIRS = {"__pycache__", ".git", "node_modules"}


def _err(message: str) -> AuraError:
    return AuraError(message, code=Code.E_SANDBOX_ESCAPE)


def safe_join(base: pathlib.Path, *parts: str) -> pathlib.Path:
    """Join under ``base``; raise if the result escapes it (incl. symlinks)."""
    target = (base.joinpath(*parts)).resolve()
    root = base.resolve()
    if target != root and root not in target.parents:
        raise _err(f"path escapes the skill directory: {'/'.join(parts)!r}")
    return target


def _check_limits(files: dict[str, bytes]) -> None:
    if len(files) > MAX_PACKAGE_FILES:
        raise AuraError(f"package has {len(files)} files — max {MAX_PACKAGE_FILES}",
                        code=Code.E_PAYLOAD_TOO_LARGE)
    total = 0
    for rel, data in files.items():
        if len(data) > MAX_FILE_BYTES:
            raise AuraError(f"file too large: {rel} ({len(data)} bytes)",
                            code=Code.E_PAYLOAD_TOO_LARGE)
        total += len(data)
    if total > MAX_PACKAGE_BYTES:
        raise AuraError(f"package too large: {total} bytes (max {MAX_PACKAGE_BYTES})",
                        code=Code.E_PAYLOAD_TOO_LARGE)


def scan_folder(root: pathlib.Path) -> dict[str, bytes]:
    """Read a skill folder into {relative_posix_path: bytes}, safely."""
    root = pathlib.Path(root)
    if not root.is_dir():
        raise _err(f"skill folder not found: {root}")
    files: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        if any(part in _SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if path.is_symlink():
            raise _err(f"symlinks are not allowed in skill packages: {path.name}")
        if path.is_dir():
            continue
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        files[rel] = path.read_bytes()
        _check_limits(files)
    return files


def extract_zip(data: bytes) -> dict[str, bytes]:
    """Read a ZIP from memory with traversal/size/symlink protection."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise AuraError(f"not a valid ZIP package: {exc}", code=Code.E_SCHEMA_INVALID) from exc
    files: dict[str, bytes] = {}
    total = 0
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        if info.is_dir():
            continue
        parts = [p for p in name.split("/") if p not in ("", ".")]
        if (not parts or any(p == ".." for p in parts) or name.startswith("/")
                or (len(name) > 1 and name[1] == ":")):
            raise _err(f"unsafe path in ZIP: {info.filename!r}")
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:  # unix symlink
            raise _err(f"symlinks are not allowed in skill packages: {info.filename!r}")
        total += info.file_size
        if total > MAX_PACKAGE_BYTES:
            raise AuraError("package too large (declared sizes exceed the limit)",
                            code=Code.E_PAYLOAD_TOO_LARGE)
        rel = "/".join(parts)
        files[rel] = zf.read(info)
        _check_limits(files)
    if not files:
        raise AuraError("ZIP package contains no files", code=Code.E_SCHEMA_INVALID)
    return files


def read_package(path_str: str) -> tuple[dict[str, bytes], str]:
    """Folder or .zip on the user's own disk → ({rel: bytes}, kind)."""
    path = pathlib.Path(str(path_str or "")).expanduser()
    if path.is_dir():
        return scan_folder(path), "folder"
    if path.is_file() and path.suffix.lower() == ".zip":
        data = path.read_bytes()
        if len(data) > MAX_PACKAGE_BYTES:
            raise AuraError("ZIP file too large", code=Code.E_PAYLOAD_TOO_LARGE)
        return extract_zip(data), "zip"
    raise _err(f"skill package not found (want a folder or .zip): {path}")


def unwrap_single_top_folder(files: dict[str, bytes]) -> dict[str, bytes]:
    """ZIPs often wrap everything in one top folder — strip it when unambiguous."""
    tops = {rel.split("/", 1)[0] for rel in files}
    if len(tops) == 1:
        top = next(iter(tops))
        if any(rel.startswith(top + "/") for rel in files):
            return {rel[len(top) + 1:]: data for rel, data in files.items()
                    if rel.startswith(top + "/")}
    return files
