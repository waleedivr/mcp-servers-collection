#!/usr/bin/env python3
"""MCP server: HTTP fetching restricted to an allow-list of domains.

Tools: fetch_url, list_allowed_domains.

    python -m servers.http_server --allow-domain example.com --allow-domain docs.python.org
"""

from __future__ import annotations

import argparse
import gzip
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List

from mcpkit.server import MCPServer, ToolError

MAX_BYTES = 1_000_000
USER_AGENT = "mcp-servers-collection/1.0 (+https://github.com/waleedivr/mcp-servers-collection)"


def build_server(domains: List[str], max_bytes: int = MAX_BYTES) -> MCPServer:
    allow = sorted({d.strip().lower().lstrip(".") for d in domains if d and d.strip()})
    if not allow:
        raise SystemExit("at least one --allow-domain is required")

    server = MCPServer(
        "http",
        instructions="Fetches public HTTP(S) URLs. Only these domains are reachable: " + ", ".join(allow),
    )

    def check(url: str) -> str:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ToolError("only http:// and https:// URLs are allowed")
        host = (parsed.hostname or "").lower()
        if not host:
            raise ToolError("URL has no host")
        for domain in allow:
            if host == domain or host.endswith("." + domain):
                return url
        raise ToolError(f"domain not allowed: {host} (allowed: {', '.join(allow)})")

    @server.tool(
        "list_allowed_domains",
        "Return the domains this server is allowed to fetch from.",
        {"type": "object", "properties": {}},
    )
    def list_allowed_domains(_args: Dict[str, Any]) -> Dict[str, Any]:
        return {"domains": allow}

    @server.tool(
        "fetch_url",
        "Fetch a URL and return the status, headers and body text.",
        {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Absolute http(s) URL"},
                "timeout": {"type": "number", "description": "Seconds before giving up (default 10)"},
                "max_bytes": {"type": "integer", "description": f"Body cap in bytes (default {MAX_BYTES})"},
                "include_headers": {"type": "boolean", "description": "Include response headers (default true)"},
            },
            "required": ["url"],
        },
    )
    def fetch_url(args: Dict[str, Any]) -> Dict[str, Any]:
        url = check(str(args["url"]))
        timeout = max(1.0, min(float(args.get("timeout", 10)), 60.0))
        cap = max(1, min(int(args.get("max_bytes", max_bytes)), max_bytes))
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read(cap + 1)
                status = response.status
                headers = dict(response.headers.items())
                final_url = response.geturl()
                charset = response.headers.get_content_charset() or "utf-8"
        except urllib.error.HTTPError as exc:
            body = exc.read(cap).decode("utf-8", errors="replace")
            raise ToolError(f"HTTP {exc.code} for {url}: {body[:300]}")
        except urllib.error.URLError as exc:
            raise ToolError(f"request failed for {url}: {exc.reason}")

        if headers.get("Content-Encoding", "").lower() == "gzip":
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass
        truncated = len(raw) > cap
        text = raw[:cap].decode(charset, errors="replace")
        result: Dict[str, Any] = {
            "url": url,
            "final_url": final_url,
            "status": status,
            "content_type": headers.get("Content-Type", ""),
            "bytes": len(raw[:cap]),
            "truncated": truncated,
            "body": text,
        }
        if args.get("include_headers", True):
            keep = ("Content-Type", "Content-Length", "Date", "Server", "Last-Modified", "Cache-Control")
            result["headers"] = {k: v for k, v in headers.items() if k in keep}
        return result

    return server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MCP server that fetches URLs from allow-listed domains.")
    parser.add_argument("--allow-domain", action="append", default=[], help="Repeatable domain allow-list entry")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="Hard cap on downloaded bytes")
    args = parser.parse_args(argv)
    build_server(args.allow_domain, max_bytes=args.max_bytes).serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
