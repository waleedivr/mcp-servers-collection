#!/usr/bin/env python3
"""Run every server over real stdio and print what the protocol returns.

    python3 demo.py

No API key and no internet needed: the HTTP check talks to a server this
script starts on 127.0.0.1.
"""

from __future__ import annotations

import http.server
import json
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

from mcpkit.client import MCPClient

REPO_ROOT = Path(__file__).resolve().parent


def banner(title: str) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


def spawn(module: str, *args: str) -> MCPClient:
    client = MCPClient([sys.executable, "-m", module, *args], cwd=str(REPO_ROOT))
    info = client.initialize()
    print(f"initialize -> {json.dumps(info['serverInfo'])} (protocol {info['protocolVersion']})")
    return client


def show_tools(client: MCPClient) -> None:
    for tool in client.list_tools():
        print(f"  - {tool['name']}: {tool['description'].splitlines()[0]}")


def main() -> int:
    tmp = tempfile.TemporaryDirectory()
    workdir = Path(tmp.name)
    (workdir / "notes").mkdir()
    (workdir / "notes" / "todo.txt").write_text("call the bank\nbuy milk\n", encoding="utf-8")
    (workdir / "app.py").write_text("def main():\n    print('hi')\n", encoding="utf-8")

    banner("1. files server - sandboxed, read-only")
    files = spawn("servers.files_server", "--root", str(workdir))
    show_tools(files)
    print(json.dumps(files.call_json("list_directory", {"recursive": True}), indent=2)[:600])
    print("search_text ->", files.call_json("search_text", {"pattern": "bank"}))
    print("escape attempt ->", files.call_tool("read_file", {"path": "../../etc/passwd"})["content"][0]["text"])
    files.close()

    banner("2. sqlite server - read-only queries")
    db = workdir / "demo.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        "CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, city TEXT);"
        "INSERT INTO customers (name, city) VALUES ('Waleed','Cairo'),('Mona','Alexandria');"
    )
    conn.commit()
    conn.close()
    sqlite_client = spawn("servers.sqlite_server", "--db", str(db))
    show_tools(sqlite_client)
    print(json.dumps(sqlite_client.call_json("query", {"sql": "SELECT name, city FROM customers ORDER BY id"}), indent=2))
    print("write attempt ->", sqlite_client.call_tool("query", {"sql": "DELETE FROM customers"})["content"][0]["text"])
    sqlite_client.close()

    banner("3. http server - domain allow-list")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"hello from the local demo server"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    web = spawn("servers.http_server", "--allow-domain", "127.0.0.1")
    show_tools(web)
    print(json.dumps(web.call_json("fetch_url", {"url": f"http://127.0.0.1:{port}/"}), indent=2)[:500])
    print("blocked ->", web.call_tool("fetch_url", {"url": "https://example.com"})["content"][0]["text"])
    web.close()
    httpd.shutdown()

    banner("4. time server - clocks, zones, arithmetic")
    clock = spawn("servers.time_server")
    show_tools(clock)
    print("now in Cairo ->", json.dumps(clock.call_json("now", {"timezone": "Africa/Cairo"})))
    print(
        "convert ->",
        json.dumps(
            clock.call_json(
                "convert_time",
                {"timestamp": "2026-01-15 09:00", "from_timezone": "Africa/Cairo", "to_timezone": "America/New_York"},
            )["to"]
        ),
    )
    print(
        "diff ->",
        clock.call_json("time_diff", {"start": "2026-01-01T00:00:00", "end": "2026-01-02T06:30:00"})["human"],
    )
    clock.close()

    tmp.cleanup()
    print("\nall four servers answered over stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
