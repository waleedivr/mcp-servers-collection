"""Minimal Model Context Protocol (MCP) server framework.

Implements the JSON-RPC 2.0 subset that MCP clients (Claude Desktop, Cursor,
Cline, ...) use over stdio: ``initialize``, ``tools/list``, ``tools/call`` and
``ping``. No third-party packages are required.

Transport: newline-delimited JSON-RPC 2.0 on stdin/stdout. Nothing else may be
written to stdout - diagnostics go to stderr.
"""

from __future__ import annotations

import json
import sys
import traceback
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

PROTOCOL_VERSION = "2024-11-05"

JSONRPC_PARSE_ERROR = -32700
JSONRPC_INVALID_REQUEST = -32600
JSONRPC_METHOD_NOT_FOUND = -32601
JSONRPC_INVALID_PARAMS = -32602
JSONRPC_INTERNAL_ERROR = -32603


class ToolError(Exception):
    """An expected, user-facing tool failure.

    Raising this from a handler reports ``isError: true`` with the message as
    the content, instead of a JSON-RPC protocol error.
    """


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: Dict[str, Any]
    handler: Callable[[Dict[str, Any]], Any]


def _is_content_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(
        isinstance(item, dict) and "type" in item for item in value
    )


def _content_block(value: Any) -> Dict[str, Any]:
    if isinstance(value, str):
        return {"type": "text", "text": value}
    return {"type": "text", "text": json.dumps(value, ensure_ascii=False, indent=2, default=str)}


class MCPServer:
    """A small MCP server: register tools, then call :meth:`serve`."""

    def __init__(self, name: str, version: str = "1.0.0", instructions: Optional[str] = None):
        self.name = name
        self.version = version
        self.instructions = instructions
        self._tools: Dict[str, ToolSpec] = {}

    # ------------------------------------------------------------------ tools
    def register(
        self,
        name: str,
        description: str,
        input_schema: Optional[Dict[str, Any]] = None,
        handler: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ):
        """Register a tool. Usable directly or as a decorator factory."""
        if handler is None:
            def decorator(fn: Callable[[Dict[str, Any]], Any]):
                self.register(name, description, input_schema, fn)
                return fn
            return decorator
        if name in self._tools:
            raise ValueError(f"tool already registered: {name}")
        self._tools[name] = ToolSpec(
            name=name,
            description=description,
            input_schema=input_schema or {"type": "object", "properties": {}},
            handler=handler,
        )
        return handler

    def tool(self, name: str, description: str, input_schema: Optional[Dict[str, Any]] = None):
        """Decorator form: ``@server.tool("name", "description", schema)``."""
        return self.register(name, description, input_schema)

    def tool_names(self) -> List[str]:
        return list(self._tools)

    # --------------------------------------------------------------- dispatch
    def handle(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Handle one decoded JSON-RPC message. Returns a response or None."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return self._error(None, JSONRPC_INVALID_REQUEST, "invalid JSON-RPC 2.0 request")
        method = message.get("method")
        msg_id = message.get("id")
        if not isinstance(method, str):
            return self._error(msg_id, JSONRPC_INVALID_REQUEST, "missing method")
        params = message.get("params") or {}
        is_notification = "id" not in message

        if method.startswith("notifications/"):
            return None
        if method == "initialize":
            result = {
                "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": self.name, "version": self.version},
            }
            if self.instructions:
                result["instructions"] = self.instructions
            return None if is_notification else self._ok(msg_id, result)
        if method == "ping":
            return None if is_notification else self._ok(msg_id, {})
        if method == "tools/list":
            tools = [
                {
                    "name": spec.name,
                    "description": spec.description,
                    "inputSchema": spec.input_schema,
                }
                for spec in self._tools.values()
            ]
            return None if is_notification else self._ok(msg_id, {"tools": tools})
        if method == "tools/call":
            if is_notification:
                return None
            return self._call_tool(msg_id, params)
        return None if is_notification else self._error(
            msg_id, JSONRPC_METHOD_NOT_FOUND, f"method not found: {method}"
        )

    def _call_tool(self, msg_id: Any, params: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(params, dict):
            return self._error(msg_id, JSONRPC_INVALID_PARAMS, "params must be an object")
        name = params.get("name")
        arguments = params.get("arguments") or {}
        spec = self._tools.get(name) if isinstance(name, str) else None
        if spec is None:
            return self._error(msg_id, JSONRPC_INVALID_PARAMS, f"unknown tool: {name!r}")
        if not isinstance(arguments, dict):
            return self._error(msg_id, JSONRPC_INVALID_PARAMS, "arguments must be an object")

        missing = [key for key in spec.input_schema.get("required", []) if key not in arguments]
        if missing:
            return self._error(
                msg_id, JSONRPC_INVALID_PARAMS, "missing required argument(s): " + ", ".join(missing)
            )
        try:
            value = spec.handler(arguments)
        except ToolError as exc:
            return self._ok(msg_id, {"content": [{"type": "text", "text": str(exc)}], "isError": True})
        except Exception as exc:  # pragma: no cover - defensive
            traceback.print_exc(file=sys.stderr)
            return self._ok(
                msg_id,
                {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True},
            )

        if isinstance(value, dict) and _is_content_list(value.get("content")):
            return self._ok(
                msg_id,
                {"content": value["content"], "isError": bool(value.get("isError", False))},
            )
        if _is_content_list(value):
            return self._ok(msg_id, {"content": value, "isError": False})
        return self._ok(msg_id, {"content": [_content_block(value)], "isError": False})

    @staticmethod
    def _ok(msg_id: Any, result: Any) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    @staticmethod
    def _error(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}

    # ---------------------------------------------------------------- transport
    def handle_line(self, line: str) -> Optional[str]:
        """Decode, handle and encode a single line. Returns the line to write."""
        line = line.strip()
        if not line:
            return None
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            return json.dumps(self._error(None, JSONRPC_PARSE_ERROR, f"parse error: {exc}"))
        response = self.handle(message)
        return None if response is None else json.dumps(response, ensure_ascii=False)

    def serve(self, stdin=None, stdout=None) -> None:
        stdin = stdin or sys.stdin
        stdout = stdout or sys.stdout
        for line in stdin:
            out = self.handle_line(line)
            if out is not None:
                stdout.write(out + "\n")
                stdout.flush()
