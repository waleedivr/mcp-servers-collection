"""A tiny MCP stdio client, used by the test-suite and handy for manual checks."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any, Dict, List, Optional


class RPCError(RuntimeError):
    def __init__(self, code: int, message: str):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


class MCPClient:
    """Spawn a server process and talk JSON-RPC 2.0 to it over stdio."""

    def __init__(self, command: List[str], cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None):
        self._proc = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self._next_id = 0
        self.server_info: Dict[str, Any] = {}

    # ------------------------------------------------------------------ plumbing
    def __enter__(self) -> "MCPClient":
        self.initialize()
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def _write(self, payload: Dict[str, Any]) -> None:
        assert self._proc.stdin is not None
        self._proc.stdin.write(json.dumps(payload) + "\n")
        self._proc.stdin.flush()

    def _read(self) -> Dict[str, Any]:
        assert self._proc.stdout is not None
        line = self._proc.stdout.readline()
        if not line:
            stderr = ""
            if self._proc.stderr is not None:
                stderr = self._proc.stderr.read()
            raise RuntimeError(f"server closed the connection unexpectedly. stderr:\n{stderr}")
        return json.loads(line)

    def notify(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self._write(payload)

    def request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Any:
        self._next_id += 1
        msg_id = self._next_id
        payload: Dict[str, Any] = {"jsonrpc": "2.0", "id": msg_id, "method": method}
        if params is not None:
            payload["params"] = params
        self._write(payload)
        response = self._read()
        if response.get("id") != msg_id:
            raise RuntimeError(f"response id mismatch: {response}")
        if "error" in response:
            raise RPCError(response["error"]["code"], response["error"].get("message", ""))
        return response.get("result")

    # --------------------------------------------------------------------- MCP
    def initialize(self, protocol_version: str = "2024-11-05") -> Dict[str, Any]:
        result = self.request(
            "initialize",
            {
                "protocolVersion": protocol_version,
                "capabilities": {},
                "clientInfo": {"name": "mcpkit-client", "version": "1.0.0"},
            },
        )
        self.notify("notifications/initialized")
        self.server_info = result.get("serverInfo", {})
        return result

    def list_tools(self) -> List[Dict[str, Any]]:
        return self.request("tools/list").get("tools", [])

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return self.request("tools/call", {"name": name, "arguments": arguments or {}})

    def call_text(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        result = self.call_tool(name, arguments)
        return "\n".join(block.get("text", "") for block in result.get("content", []))

    def call_json(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Any:
        return json.loads(self.call_text(name, arguments))

    def close(self) -> None:
        try:
            if self._proc.stdin is not None:
                self._proc.stdin.close()
        except Exception:
            pass
        try:
            self._proc.wait(timeout=5)
        except Exception:
            self._proc.kill()
