# jCodeMunch

**Cut code-reading token usage by 95%+**

Most AI agents explore repositories the expensive way: open entire files, skim thousands of irrelevant lines, repeat. jCodeMunch indexes a codebase once and lets agents retrieve only the exact code they need — functions, classes, methods, constants, outlines, and tightly scoped context bundles — with byte-level precision.

## MCP Tools

| Tool | What it does |
|------|-------------|
| `index_repo` | Parse and index a codebase (call once per repo) |
| `search_symbols` | Search symbols by name or regex pattern |
| `get_symbol` | Fetch the exact source code of a function/class/method |
| `get_file_outline` | Get a compact outline of a file (signatures only, no bodies) |
| `get_repo_tree` | Directory tree with optional symbol annotations |
| `get_context_bundle` | Symbol + imports + related symbols in one call |
| `list_files` | List indexed files by language or glob pattern |

## Quick Start

### Install

```bash
pip install -e .
```

### Run as MCP server

```bash
# stdio transport (for Claude Code, Cursor, etc.)
jcodemunch

# or with SSE transport
mcp run src/jcodemunch/server.py --transport sse
```

### Configure in Claude Code

Add to your `~/.claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "jcodemunch": {
      "command": "jcodemunch"
    }
  }
}
```

Or use the Claude Code CLI:

```bash
claude mcp add jcodemunch -- jcodemunch
```

### Usage

Once connected, the agent can:

1. **Index a repo**: `index_repo("/path/to/project")`
2. **Search**: `search_symbols("/path/to/project", "handle_request")`
3. **Fetch code**: `get_symbol("/path/to/project", "MyClass.handle_request")`
4. **Outlines**: `get_file_outline("/path/to/project", "src/server.py")`
5. **Context bundles**: `get_context_bundle("/path/to/project", "process_data")`

## Supported Languages

Python (AST-based, high fidelity), JavaScript, TypeScript, Java, Go, Rust, C, C++, Ruby, PHP, Swift, Kotlin, C#, Scala.

## How It Works

- **Python**: Full AST parsing via the `ast` module — extracts functions, classes, methods, constants, docstrings, and signatures with exact byte offsets
- **Other languages**: Regex-based pattern matching for function/class/method definitions with brace-aware block detection
- **Index persistence**: Indexes are cached at `~/.jcodemunch/` and reloaded automatically

## License

MIT
