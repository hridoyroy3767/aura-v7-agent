"""v8.0 plugin + MCP registry (Maya-style extensibility, review-first).

Design rule: this module NEVER executes plugin code. A plugin file is read as
text and its `PLUGIN = {...}` manifest literal is extracted with `ast` — a file
that tries to run code at import time is simply reported as invalid. Enabling,
loading and running a plugin goes through the policy gate in the executor (a
later step); registration here is read-only bookkeeping.

MCP servers come from a local `mcp.json` list: name + url + enabled. There is
no network call here either.
"""
from __future__ import annotations

import ast
import json
import pathlib
from dataclasses import dataclass


@dataclass
class PluginInfo:
    name: str
    path: str
    description: str
    has_manifest: bool
    error: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "path": self.path, "description": self.description,
                "has_manifest": self.has_manifest, "error": self.error}


@dataclass
class McpServer:
    name: str
    url: str
    enabled: bool = False

    def to_dict(self) -> dict:
        return {"name": self.name, "url": self.url, "enabled": self.enabled}


@dataclass
class PluginRegistry:
    """Scan a plugins directory + one mcp.json file. Pure reads, bounded output."""
    plugin_dir: pathlib.Path
    mcp_config: pathlib.Path | None = None
    max_plugins: int = 100

    def scan(self) -> list[PluginInfo]:
        out: list[PluginInfo] = []
        if not self.plugin_dir.is_dir():
            return out
        for path in sorted(self.plugin_dir.glob("*.py"))[: self.max_plugins]:
            out.append(self._read_plugin(path))
        return out

    def _read_plugin(self, path: pathlib.Path) -> PluginInfo:
        try:
            source = path.read_text(encoding="utf-8", errors="replace")[:200_000]
        except OSError as exc:
            return PluginInfo(path.stem, str(path), "", False, error=f"unreadable: {exc}")
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            return PluginInfo(path.stem, str(path), "", False, error=f"syntax error: {exc.msg}")
        manifest = self._extract_manifest(tree)
        if manifest is None:
            return PluginInfo(path.stem, str(path), "", False,
                              error="no PLUGIN = {...} manifest literal found")
        name = str(manifest.get("name", path.stem))[:60]
        description = str(manifest.get("description", ""))[:200]
        return PluginInfo(name, str(path), description, True)

    @staticmethod
    def _extract_manifest(tree: ast.AST) -> dict | None:
        """Find `PLUGIN = {...}` as a literal dict — values must be constants."""
        for node in getattr(tree, "body", []):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "PLUGIN":
                        try:
                            value = ast.literal_eval(node.value)
                        except (ValueError, SyntaxError):
                            return None
                        if isinstance(value, dict):
                            return value
        return None

    def plugin_info(self, name: str) -> PluginInfo | None:
        for plugin in self.scan():
            if plugin.name == name:
                return plugin
        return None

    def mcp_servers(self) -> list[McpServer]:
        if self.mcp_config is None or not self.mcp_config.is_file():
            return []
        try:
            raw = json.loads(self.mcp_config.read_text(encoding="utf-8")[:200_000])
        except (OSError, json.JSONDecodeError):
            return []
        servers: list[McpServer] = []
        for entry in (raw if isinstance(raw, list) else raw.get("servers", []))[:50]:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name", ""))[:60]
            url = str(entry.get("url", ""))[:200]
            if name and url:
                servers.append(McpServer(name, url, entry.get("enabled") is True))
        return servers
