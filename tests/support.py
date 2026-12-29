"""Shared helpers for the MCP server tests."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List

from mcpkit.client import MCPClient

REPO_ROOT = Path(__file__).resolve().parents[1]


def spawn(module: str, *args: str) -> MCPClient:
    """Start ``python -m <module>`` from the repo root and initialize the session."""
    client = MCPClient([sys.executable, "-m", module, *args], cwd=str(REPO_ROOT))
    client.initialize()
    return client


def tool_names(client: MCPClient) -> List[str]:
    return sorted(tool["name"] for tool in client.list_tools())
