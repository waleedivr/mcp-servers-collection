#!/usr/bin/env python3
"""MCP server: read-only SQLite queries.

Tools: list_tables, describe_table, query.

    python -m servers.sqlite_server --db ./data/example.db
"""

from __future__ import annotations

import argparse
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

from mcpkit.server import MCPServer, ToolError

FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|REPLACE|DROP|ALTER|CREATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX|TRIGGER)\b",
    re.IGNORECASE,
)
MAX_ROWS = 500


def build_server(db_path: Path) -> MCPServer:
    db_path = Path(db_path).expanduser().resolve()
    if not db_path.is_file():
        raise SystemExit(f"--db is not a file: {db_path}")

    server = MCPServer(
        "sqlite",
        instructions=f"Read-only SQL access to {db_path.name}. Only SELECT / WITH statements are executed.",
    )

    def connect() -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def validate(sql: str) -> str:
        cleaned = sql.strip().rstrip(";").strip()
        if not cleaned:
            raise ToolError("empty query")
        if ";" in cleaned:
            raise ToolError("only a single statement is allowed")
        if not re.match(r"^(SELECT|WITH)\b", cleaned, re.IGNORECASE):
            raise ToolError("only SELECT or WITH queries are allowed")
        hit = FORBIDDEN.search(cleaned)
        if hit:
            raise ToolError(f"forbidden keyword in read-only mode: {hit.group(0).upper()}")
        return cleaned

    @server.tool(
        "list_tables",
        "List the tables and views in the database with their row counts.",
        {"type": "object", "properties": {}},
    )
    def list_tables(_args: Dict[str, Any]) -> Dict[str, Any]:
        with connect() as conn:
            rows = conn.execute(
                "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            tables = []
            for row in rows:
                try:
                    count = conn.execute(f'SELECT COUNT(*) FROM "{row["name"]}"').fetchone()[0]
                except sqlite3.Error:
                    count = None
                tables.append({"name": row["name"], "type": row["type"], "rows": count})
        return {"database": db_path.name, "count": len(tables), "tables": tables}

    @server.tool(
        "describe_table",
        "Show the columns of a table: name, type, nullability and primary-key flag.",
        {
            "type": "object",
            "properties": {"table": {"type": "string", "description": "Table or view name"}},
            "required": ["table"],
        },
    )
    def describe_table(args: Dict[str, Any]) -> Dict[str, Any]:
        table = str(args["table"])
        with connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name = ? AND type IN ('table','view')", (table,)
            ).fetchone()
            if not exists:
                raise ToolError(f"no such table or view: {table}")
            columns = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        return {
            "table": table,
            "columns": [
                {
                    "name": col["name"],
                    "type": col["type"],
                    "not_null": bool(col["notnull"]),
                    "primary_key": bool(col["pk"]),
                }
                for col in columns
            ],
        }

    @server.tool(
        "query",
        "Run a read-only SELECT query and return the rows as JSON.",
        {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "SELECT or WITH statement"},
                "limit": {"type": "integer", "description": f"Row cap (default 100, max {MAX_ROWS})"},
            },
            "required": ["sql"],
        },
    )
    def query(args: Dict[str, Any]) -> Dict[str, Any]:
        sql = validate(str(args["sql"]))
        limit = max(1, min(int(args.get("limit", 100)), MAX_ROWS))
        with connect() as conn:
            try:
                cursor = conn.execute(sql)
                rows = cursor.fetchmany(limit + 1)
            except sqlite3.Error as exc:
                raise ToolError(f"SQL error: {exc}")
        truncated = len(rows) > limit
        rows = rows[:limit]
        columns: List[str] = [d[0] for d in (cursor.description or [])]
        return {
            "columns": columns,
            "row_count": len(rows),
            "truncated": truncated,
            "rows": [dict(zip(columns, [row[i] for i in range(len(columns))])) for row in rows],
        }

    return server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MCP server exposing a SQLite database read-only.")
    parser.add_argument("--db", required=True, help="Path to the .db / .sqlite file")
    args = parser.parse_args(argv)
    build_server(Path(args.db)).serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
