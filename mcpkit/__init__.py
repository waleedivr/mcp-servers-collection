"""mcpkit - a tiny Model Context Protocol server toolkit built on the standard library."""

from .server import MCPServer, ToolError, PROTOCOL_VERSION
from .client import MCPClient, RPCError

__all__ = ["MCPServer", "ToolError", "MCPClient", "RPCError", "PROTOCOL_VERSION"]
__version__ = "1.0.0"
