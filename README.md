# mcp-servers-collection

Four working [Model Context Protocol](https://modelcontextprotocol.io) servers plus the small
framework they are built on. Everything is Python standard library only: no `mcp` SDK, no pip
install, no virtualenv. The JSON-RPC 2.0 transport is implemented directly, so you can read the
whole thing in one sitting and wire it into any MCP client.

| Server | What it gives an agent | Tools |
| --- | --- | --- |
| `files` | Read-only access to a folder you choose, nothing outside it | `list_directory`, `read_file`, `search_text`, `file_info` |
| `sqlite` | Read-only SQL over a SQLite database | `list_tables`, `describe_table`, `query` |
| `http` | Fetching URLs, limited to a domain allow-list | `fetch_url`, `list_allowed_domains` |
| `time` | Clocks, IANA time zones, date arithmetic | `now`, `convert_time`, `add_time`, `time_diff` |

## Quick start

```bash
git clone https://github.com/waleedivr/mcp-servers-collection.git
cd mcp-servers-collection

# run every server and print a real protocol transcript
python3 demo.py

# run the test suite (41 tests, all standard library)
python3 -m unittest discover -s tests -t .
```

Each server is a normal stdio process:

```bash
python3 -m servers.files_server --root ~/projects/my-app
python3 -m servers.sqlite_server --db ./shop.db
python3 -m servers.http_server --allow-domain docs.python.org --allow-domain api.github.com
python3 -m servers.time_server
```

You can talk to one by hand - one JSON object per line on stdin:

```bash
echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' \
  | python3 -m servers.time_server
```

## Wiring a server into a client

### Claude Desktop

Edit `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or
`%APPDATA%\Claude\claude_desktop_config.json` (Windows). A ready copy is in
[`examples/claude_desktop_config.json`](examples/claude_desktop_config.json):

```json
{
  "mcpServers": {
    "time": {
      "command": "python3",
      "args": ["-m", "servers.time_server"],
      "cwd": "/absolute/path/to/mcp-servers-collection"
    },
    "files": {
      "command": "python3",
      "args": ["-m", "servers.files_server", "--root", "/absolute/path/to/folder"],
      "cwd": "/absolute/path/to/mcp-servers-collection"
    }
  }
}
```

Restart Claude Desktop. The tools appear under the tools menu, and Claude calls them on its own.

### Cursor

`~/.cursor/mcp.json` (global) or `.cursor/mcp.json` (per project) uses the same shape - see
[`examples/cursor_mcp.json`](examples/cursor_mcp.json). Reload the window and the servers show up
under **Settings → MCP**.

`cwd` matters: it is what makes `python3 -m servers.files_server` resolvable. If you would rather
not rely on it, point `args` at the absolute path of the file instead
(`"args": ["/abs/path/servers/time_server.py"]`).

### Any other client

The contract is the stdio transport from the MCP spec:

1. Client sends `initialize` with `protocolVersion`, `capabilities`, `clientInfo`.
2. Client sends `notifications/initialized`.
3. Client calls `tools/list`, then `tools/call` with `{"name": ..., "arguments": {...}}`.

`mcpkit/client.py` is a 130-line client that does exactly this, and it is what the tests use.

## What each server does

### `files` - sandboxed file reading

```bash
python3 -m servers.files_server --root ~/notes
```

- `list_directory(path=".", recursive=false, max_entries=200)` - folder listing with sizes.
- `read_file(path, max_bytes=100000)` - UTF-8 text, binary files refused, large files truncated
  with `truncated: true`.
- `search_text(pattern, path=".", glob="*.py", case_sensitive=false, max_results=50)` - regex
  search across files, returns path, line number and the matching line.
- `file_info(path)` - size, modified time, suffix, line count for text files.

Path handling: every path is resolved inside `--root`. Absolute paths are rejected, and
`../../etc/passwd` fails the containment check. Symlinks that point outside the root are caught by
the same check because the path is resolved before comparing.

### `sqlite` - read-only database access

```bash
python3 -m servers.sqlite_server --db ./shop.db
```

- `list_tables()` - tables and views with row counts.
- `describe_table(table)` - column name, type, nullability, primary-key flag.
- `query(sql, limit=100)` - runs a `SELECT` or `WITH` statement, returns columns and rows as JSON.

Read-only is enforced twice: the connection is opened with SQLite's `mode=ro` URI (the file cannot
be written even if the SQL slips through), and the SQL is checked for a `SELECT`/`WITH` prefix, a
single statement, and a block-list of `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`,
`ATTACH`, `PRAGMA` and friends.

### `http` - fetching with an allow-list

```bash
python3 -m servers.http_server --allow-domain docs.python.org --allow-domain api.github.com
```

- `fetch_url(url, timeout=10, max_bytes=1000000, include_headers=true)` - status, final URL after
  redirects, content type, selected headers, and the decoded body.
- `list_allowed_domains()` - what this instance can reach.

Only `http`/`https` are accepted, and the host must equal an allow-listed domain or be a subdomain
of one. A bare `example.com` entry also matches `docs.example.com`, not `notexample.com`. The
body is capped and `truncated` is reported. No POST, no cookies, no credentials.

### `time` - clocks and dates

- `now(timezone="UTC")` - ISO time, date, weekday, zone, UTC offset, epoch.
- `convert_time(timestamp, from_timezone, to_timezone)` - both sides described.
- `add_time(timestamp, days/hours/minutes/seconds, timezone)` - date arithmetic across DST.
- `time_diff(start, end, timezone)` - total seconds plus a `1d 6h 30m 0s` breakdown.

Timestamps accept ISO-8601 or `YYYY-MM-DD HH:MM`; naive values are interpreted in the given zone.

## Protocol details worth knowing

- Transport: newline-delimited JSON-RPC 2.0 over stdin/stdout. Nothing else is ever written to
  stdout; tracebacks go to stderr so a client's parser never chokes.
- Methods: `initialize`, `ping`, `tools/list`, `tools/call`, and `notifications/*` (which get no
  response, as the spec requires).
- Errors: unknown method → `-32601`, unknown tool or missing required argument → `-32602`,
  malformed JSON → `-32700`. A tool that fails on purpose (missing file, refused SQL, blocked
  domain) returns a normal result with `isError: true` and a readable message, which is what
  clients surface to the model.
- Tool results are text content. Dict and list results are JSON-encoded, so a client can parse
  them back with `json.loads`.

## Layout

```
mcpkit/           protocol framework + client (server.py, client.py)
servers/          the four servers
examples/         Claude Desktop and Cursor config files
tests/            41 tests: protocol, sandbox escapes, read-only enforcement, allow-list
demo.py           runs all four servers over real stdio and prints the transcript
```

## Adding your own tool

```python
from mcpkit.server import MCPServer, ToolError

server = MCPServer("greeter", instructions="Says hello.")

@server.tool(
    "greet",
    "Greet someone by name",
    {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
)
def greet(args):
    if not args["name"].strip():
        raise ToolError("name must not be empty")
    return {"greeting": f"hello {args['name']}"}

server.serve()
```

`required` is validated before your handler runs. Raise `ToolError` for anything the model should
read and react to; any other exception is caught, logged to stderr, and returned as `isError`.

## Security notes

- All four servers are read-only by design. There is no write, exec or delete tool anywhere.
- `files` is scoped to one root; `sqlite` opens the file read-only; `http` is scoped to a domain
  allow-list. None of them takes a path, URL or SQL string from the environment.
- Give a server only the folder, database or domain the agent actually needs. A narrower root is
  better than a block-list.
- These are reference implementations for local use. They do not authenticate clients, because the
  stdio transport assumes the client already launched the process with your permissions.

## Tests

```bash
python3 -m unittest discover -s tests -t . -v
```

Coverage highlights: initialize/capabilities, `tools/list` schemas, notification handling, parse
errors, sandbox escape attempts (`../`, absolute paths), truncation limits, SQL write refusal with
a post-check that the rows are still there, HTTP allow-list rejection, redirect following, and
time-zone conversion across DST.

## License

MIT - see [LICENSE](LICENSE).
