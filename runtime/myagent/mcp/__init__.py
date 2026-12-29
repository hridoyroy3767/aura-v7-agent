"""Universal MCP Integration (Phase 1): manager + transports + discovery.

Public surface used by wiring/runtime: McpManager, ServerConfig, ToolDef.
The manager is attached to the Executor as `ex.mcp`; tools register into
the planner/policy registries through the bridge callback, and execute
through `handler_for(verb)` — the static contract (85 verbs) is untouched.
"""
from .client import McpClient, McpError
from .manager import McpManager
from .models import CATEGORIES, ServerConfig, ToolDef, classify_tool

__all__ = ["CATEGORIES", "McpClient", "McpError", "McpManager",
           "ServerConfig", "ToolDef", "classify_tool"]
