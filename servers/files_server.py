#!/usr/bin/env python3
"""MCP server: read-only access to a sandboxed directory tree.

Tools: list_directory, read_file, search_text, file_info.

    python -m servers.files_server --root /path/to/folder
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from mcpkit.server import MCPServer, ToolError

MAX_READ_BYTES = 512_000
MAX_SCAN_BYTES = 2_000_000


def build_server(root: Path) -> MCPServer:
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise SystemExit(f"--root is not a directory: {root}")

    server = MCPServer(
        "files",
        instructions=(
            f"Read-only file access inside {root}. Paths are relative to that folder; "
            "anything that escapes it is refused."
        ),
    )

    def resolve(path: str) -> Path:
        raw = Path(str(path or "."))
        if raw.is_absolute():
            raise ToolError("absolute paths are not accepted; use a path relative to the sandbox root")
        target = (root / raw).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            raise ToolError(f"path escapes the sandbox root: {path}")
        return target

    def rel(p: Path) -> str:
        return p.relative_to(root).as_posix() or "."

    @server.tool(
        "list_directory",
        "List the files and folders inside the sandbox root. Set recursive=true to walk subfolders.",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Folder relative to the root (default '.')"},
                "recursive": {"type": "boolean", "description": "Walk subfolders (default false)"},
                "max_entries": {"type": "integer", "description": "Entry cap (default 200, max 2000)"},
            },
        },
    )
    def list_directory(args: Dict[str, Any]) -> Dict[str, Any]:
        target = resolve(args.get("path", "."))
        if not target.exists():
            raise ToolError(f"no such path: {args.get('path')}")
        if not target.is_dir():
            raise ToolError(f"not a directory: {args.get('path')}")
        limit = max(1, min(int(args.get("max_entries", 200)), 2000))
        entries: List[Dict[str, Any]] = []
        truncated = False
        if args.get("recursive"):
            iterator = sorted(p for p in target.rglob("*") if p.is_dir() or p.is_file())
        else:
            iterator = sorted(target.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        for path in iterator:
            if len(entries) >= limit:
                truncated = True
                break
            try:
                stat = path.stat()
                size = stat.st_size if path.is_file() else None
            except OSError:
                size = None
            entries.append(
                {
                    "path": rel(path),
                    "type": "dir" if path.is_dir() else "file",
                    "size": size,
                }
            )
        return {"root": str(root), "path": rel(target), "count": len(entries), "truncated": truncated, "entries": entries}

    @server.tool(
        "read_file",
        "Read a UTF-8 text file. Large files are truncated at max_bytes.",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File path relative to the root"},
                "max_bytes": {"type": "integer", "description": f"Read cap in bytes (default {MAX_READ_BYTES})"},
            },
            "required": ["path"],
        },
    )
    def read_file(args: Dict[str, Any]) -> Dict[str, Any]:
        target = resolve(args["path"])
        if not target.exists():
            raise ToolError(f"no such file: {args['path']}")
        if target.is_dir():
            raise ToolError(f"is a directory, use list_directory: {args['path']}")
        cap = max(1, min(int(args.get("max_bytes", MAX_READ_BYTES)), MAX_READ_BYTES))
        with target.open("rb") as handle:
            raw = handle.read(cap + 1)
        truncated = len(raw) > cap
        raw = raw[:cap]
        if b"\x00" in raw[:4096]:
            raise ToolError("binary file; refusing to decode as text")
        return {
            "path": rel(target),
            "size": target.stat().st_size,
            "truncated": truncated,
            "content": raw.decode("utf-8", errors="replace"),
        }

    @server.tool(
        "search_text",
        "Search file contents with a regular expression (case-insensitive by default).",
        {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Python regular expression"},
                "path": {"type": "string", "description": "Folder or file to search (default '.')"},
                "glob": {"type": "string", "description": "Only files matching this glob, e.g. '*.py'"},
                "case_sensitive": {"type": "boolean", "description": "Match case (default false)"},
                "max_results": {"type": "integer", "description": "Match cap (default 50, max 500)"},
            },
            "required": ["pattern"],
        },
    )
    def search_text(args: Dict[str, Any]) -> Dict[str, Any]:
        import re

        flags = 0 if args.get("case_sensitive") else re.IGNORECASE
        try:
            regex = re.compile(args["pattern"], flags)
        except re.error as exc:
            raise ToolError(f"invalid regular expression: {exc}")
        start = resolve(args.get("path", "."))
        if not start.exists():
            raise ToolError(f"no such path: {args.get('path')}")
        limit = max(1, min(int(args.get("max_results", 50)), 500))
        glob = args.get("glob") or "*"
        files = [start] if start.is_file() else sorted(start.rglob(glob))
        matches: List[Dict[str, Any]] = []
        truncated = False
        scanned = 0
        for path in files:
            if not path.is_file():
                continue
            try:
                if path.stat().st_size > MAX_SCAN_BYTES:
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            scanned += 1
            for number, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    if len(matches) >= limit:
                        truncated = True
                        break
                    matches.append({"path": rel(path), "line": number, "text": line[:400]})
            if truncated:
                break
        return {"pattern": args["pattern"], "files_scanned": scanned, "count": len(matches), "truncated": truncated, "matches": matches}

    @server.tool(
        "file_info",
        "Metadata for a file or folder: size, modified time, line count for text files.",
        {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Path relative to the root"}},
            "required": ["path"],
        },
    )
    def file_info(args: Dict[str, Any]) -> Dict[str, Any]:
        target = resolve(args["path"])
        if not target.exists():
            raise ToolError(f"no such path: {args['path']}")
        stat = target.stat()
        info: Dict[str, Any] = {
            "path": rel(target),
            "type": "dir" if target.is_dir() else "file",
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            "suffix": target.suffix,
        }
        if target.is_file() and stat.st_size <= MAX_READ_BYTES:
            try:
                text = target.read_text(encoding="utf-8")
                info["lines"] = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
            except (UnicodeDecodeError, OSError):
                info["binary"] = True
        return info

    return server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MCP server exposing a sandboxed folder (read-only).")
    parser.add_argument("--root", default=".", help="Folder to expose (default: current directory)")
    args = parser.parse_args(argv)
    build_server(Path(args.root)).serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
