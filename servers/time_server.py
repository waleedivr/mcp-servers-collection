#!/usr/bin/env python3
"""MCP server: clocks, time-zone conversion and date arithmetic.

Tools: now, convert_time, add_time, time_diff.

    python -m servers.time_server
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any, Dict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mcpkit.server import MCPServer, ToolError

FORMATS = ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y-%m-%dT%H:%M")


def tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ToolError(f"unknown time zone: {name!r} (use an IANA name such as 'Africa/Cairo')")


def parse(value: str, zone_name: str) -> datetime:
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in FORMATS:
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            raise ToolError(f"could not parse timestamp: {value!r}")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz(zone_name))
    return parsed


def describe(moment: datetime) -> Dict[str, Any]:
    return {
        "iso": moment.isoformat(),
        "date": moment.strftime("%Y-%m-%d"),
        "time": moment.strftime("%H:%M:%S"),
        "weekday": moment.strftime("%A"),
        "timezone": str(moment.tzinfo),
        "utc_offset": moment.strftime("%z"),
        "epoch": int(moment.timestamp()),
    }


def build_server() -> MCPServer:
    server = MCPServer("time", instructions="Current time, time-zone conversion and date arithmetic (IANA zones).")

    @server.tool(
        "now",
        "Current date and time in a given IANA time zone (default UTC).",
        {"type": "object", "properties": {"timezone": {"type": "string", "description": "IANA zone, e.g. Africa/Cairo"}}},
    )
    def now(args: Dict[str, Any]) -> Dict[str, Any]:
        zone = tz(args.get("timezone") or "UTC")
        return describe(datetime.now(zone))

    @server.tool(
        "convert_time",
        "Convert a timestamp from one time zone to another.",
        {
            "type": "object",
            "properties": {
                "timestamp": {"type": "string", "description": "ISO-8601 or 'YYYY-MM-DD HH:MM'"},
                "from_timezone": {"type": "string", "description": "IANA zone of the input (default UTC)"},
                "to_timezone": {"type": "string", "description": "IANA zone to convert to"},
            },
            "required": ["timestamp", "to_timezone"],
        },
    )
    def convert_time(args: Dict[str, Any]) -> Dict[str, Any]:
        source = parse(args["timestamp"], args.get("from_timezone") or "UTC")
        target = source.astimezone(tz(args["to_timezone"]))
        return {"from": describe(source), "to": describe(target)}

    @server.tool(
        "add_time",
        "Add or subtract days, hours, minutes and seconds from a timestamp.",
        {
            "type": "object",
            "properties": {
                "timestamp": {"type": "string", "description": "ISO-8601 or 'YYYY-MM-DD HH:MM'"},
                "timezone": {"type": "string", "description": "IANA zone of the timestamp (default UTC)"},
                "days": {"type": "number"},
                "hours": {"type": "number"},
                "minutes": {"type": "number"},
                "seconds": {"type": "number"},
            },
            "required": ["timestamp"],
        },
    )
    def add_time(args: Dict[str, Any]) -> Dict[str, Any]:
        source = parse(args["timestamp"], args.get("timezone") or "UTC")
        delta = timedelta(
            days=float(args.get("days", 0)),
            hours=float(args.get("hours", 0)),
            minutes=float(args.get("minutes", 0)),
            seconds=float(args.get("seconds", 0)),
        )
        return {"input": describe(source), "delta_seconds": delta.total_seconds(), "result": describe(source + delta)}

    @server.tool(
        "time_diff",
        "Difference between two timestamps, in seconds and as a day/hour/minute breakdown.",
        {
            "type": "object",
            "properties": {
                "start": {"type": "string", "description": "Earlier timestamp"},
                "end": {"type": "string", "description": "Later timestamp"},
                "timezone": {"type": "string", "description": "IANA zone for naive inputs (default UTC)"},
            },
            "required": ["start", "end"],
        },
    )
    def time_diff(args: Dict[str, Any]) -> Dict[str, Any]:
        zone = args.get("timezone") or "UTC"
        start = parse(args["start"], zone)
        end = parse(args["end"], zone)
        delta = end - start
        total = int(delta.total_seconds())
        sign = -1 if total < 0 else 1
        remaining = abs(total)
        days, remaining = divmod(remaining, 86400)
        hours, remaining = divmod(remaining, 3600)
        minutes, seconds = divmod(remaining, 60)
        return {
            "start": describe(start),
            "end": describe(end),
            "total_seconds": total,
            "days": sign * days,
            "hours": sign * hours,
            "minutes": sign * minutes,
            "seconds": sign * seconds,
            "human": f"{'-' if sign < 0 else ''}{days}d {hours}h {minutes}m {seconds}s",
        }

    return server


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MCP server with clock, time-zone and date tools.")
    parser.parse_args(argv)
    build_server().serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
