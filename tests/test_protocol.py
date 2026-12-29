"""Protocol-level tests: no subprocess, direct JSON-RPC dispatch."""

import json
import unittest

from mcpkit.server import MCPServer, ToolError


def build():
    server = MCPServer("demo", version="9.9.9", instructions="test server")

    @server.tool(
        "echo",
        "Echo the text back",
        {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    )
    def echo(args):
        return {"echo": args["text"]}

    @server.tool("boom", "Always fails", {"type": "object", "properties": {}})
    def boom(_args):
        raise ToolError("expected failure")

    return server


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.server = build()

    def test_initialize_reports_capabilities(self):
        response = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(response["result"]["protocolVersion"], "2024-11-05")
        self.assertIn("tools", response["result"]["capabilities"])
        self.assertEqual(response["result"]["serverInfo"]["name"], "demo")
        self.assertEqual(response["result"]["instructions"], "test server")

    def test_initialize_echoes_client_protocol_version(self):
        response = self.server.handle(
            {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}
        )
        self.assertEqual(response["result"]["protocolVersion"], "2025-03-26")

    def test_tools_list_exposes_schema(self):
        response = self.server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        tools = {tool["name"]: tool for tool in response["result"]["tools"]}
        self.assertEqual(sorted(tools), ["boom", "echo"])
        self.assertEqual(tools["echo"]["inputSchema"]["required"], ["text"])

    def test_tools_call_returns_text_content(self):
        response = self.server.handle(
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "echo", "arguments": {"text": "hi"}}}
        )
        self.assertFalse(response["result"]["isError"])
        payload = json.loads(response["result"]["content"][0]["text"])
        self.assertEqual(payload, {"echo": "hi"})

    def test_tool_error_is_reported_as_iserror(self):
        response = self.server.handle(
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "boom", "arguments": {}}}
        )
        self.assertTrue(response["result"]["isError"])
        self.assertIn("expected failure", response["result"]["content"][0]["text"])

    def test_missing_required_argument(self):
        response = self.server.handle(
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "echo", "arguments": {}}}
        )
        self.assertEqual(response["error"]["code"], -32602)
        self.assertIn("text", response["error"]["message"])

    def test_unknown_tool_and_method(self):
        unknown_tool = self.server.handle(
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "nope", "arguments": {}}}
        )
        self.assertEqual(unknown_tool["error"]["code"], -32602)
        unknown_method = self.server.handle({"jsonrpc": "2.0", "id": 8, "method": "resources/list"})
        self.assertEqual(unknown_method["error"]["code"], -32601)

    def test_notifications_get_no_response(self):
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertIsNone(
            self.server.handle({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})
        )

    def test_ping_and_bad_json(self):
        self.assertEqual(self.server.handle({"jsonrpc": "2.0", "id": 9, "method": "ping"})["result"], {})
        self.assertEqual(json.loads(self.server.handle_line("{not json"))["error"]["code"], -32700)
        self.assertIsNone(self.server.handle_line("   "))

    def test_serve_loop_writes_one_line_per_request(self):
        import io

        stdin = io.StringIO(
            '{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}\n'
            '{"jsonrpc": "2.0", "method": "notifications/initialized"}\n'
            '{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}\n'
        )
        stdout = io.StringIO()
        self.server.serve(stdin=stdin, stdout=stdout)
        lines = [line for line in stdout.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[1])["id"], 2)


if __name__ == "__main__":
    unittest.main()
