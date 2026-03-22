"""jCodeMunch MCP server — precision code retrieval."""

from __future__ import annotations

import fnmatch
import json
import os
import re
from pathlib import Path
from typing import Optional

from mcp.server.fastmcp import FastMCP

from .indexer import index_repository
from .models import RepoIndex

mcp = FastMCP(
    "jCodeMunch",
    instructions=(
        "jCodeMunch indexes codebases and provides precision code retrieval. "
        "Instead of reading entire files, use these tools to fetch only the "
        "exact symbols, outlines, and context you need — cutting token usage by 95%+."
    ),
)

# In-memory store of indexes keyed by repo root path
_indexes: dict[str, RepoIndex] = {}

INDEX_DIR = Path(os.environ.get("JCODEMUNCH_INDEX_DIR", Path.home() / ".jcodemunch"))


def _get_index(repo_root: str) -> Optional[RepoIndex]:
    """Get index from memory or load from disk."""
    if repo_root in _indexes:
        return _indexes[repo_root]
    cache = INDEX_DIR / _cache_name(repo_root)
    if cache.exists():
        idx = RepoIndex.load(cache)
        _indexes[repo_root] = idx
        return idx
    return None


def _cache_name(repo_root: str) -> str:
    safe = repo_root.replace("/", "_").replace("\\", "_").strip("_")
    return f"{safe}.json"


# ---------------------------------------------------------------------------
# Tool: index_repository
# ---------------------------------------------------------------------------

@mcp.tool()
def index_repo(
    repo_path: str,
    include: Optional[str] = None,
    exclude: Optional[str] = None,
) -> str:
    """Index a code repository for precise symbol retrieval.

    Call this once per repository before using other tools.

    Args:
        repo_path: Absolute path to the repository root.
        include: Comma-separated glob patterns to include (e.g. "*.py,*.js").
        exclude: Comma-separated glob patterns to exclude.

    Returns:
        Summary of indexed files and symbols.
    """
    root = Path(repo_path).resolve()
    if not root.is_dir():
        return f"Error: {repo_path} is not a directory."

    include_list = [p.strip() for p in include.split(",")] if include else None
    exclude_list = [p.strip() for p in exclude.split(",")] if exclude else None

    idx = index_repository(root, include_list, exclude_list)
    _indexes[str(root)] = idx

    # Persist to disk
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    idx.save(INDEX_DIR / _cache_name(str(root)))

    # Language breakdown
    lang_counts: dict[str, int] = {}
    for f in idx.files.values():
        lang_counts[f.language] = lang_counts.get(f.language, 0) + 1

    kind_counts: dict[str, int] = {}
    for s in idx.symbols.values():
        kind_counts[s.kind] = kind_counts.get(s.kind, 0) + 1

    summary = [
        f"Indexed {len(idx.files)} files, {len(idx.symbols)} symbols in {root}",
        "",
        "Languages: " + ", ".join(f"{l}: {c}" for l, c in sorted(lang_counts.items())),
        "Symbols: " + ", ".join(f"{k}: {c}" for k, c in sorted(kind_counts.items())),
    ]
    return "\n".join(summary)


# ---------------------------------------------------------------------------
# Tool: search_symbols
# ---------------------------------------------------------------------------

@mcp.tool()
def search_symbols(
    repo_path: str,
    query: str,
    kind: Optional[str] = None,
    limit: int = 20,
) -> str:
    """Search for symbols by name pattern.

    Args:
        repo_path: Absolute path to the indexed repository.
        query: Search string or regex pattern to match symbol names.
        kind: Filter by kind: "function", "class", "method", "constant".
        limit: Maximum results to return (default 20).

    Returns:
        Matching symbols with file, line range, and signature.
    """
    idx = _get_index(str(Path(repo_path).resolve()))
    if idx is None:
        return "Error: Repository not indexed. Call index_repo first."

    try:
        pattern = re.compile(query, re.IGNORECASE)
    except re.error:
        pattern = re.compile(re.escape(query), re.IGNORECASE)

    results = []
    for key, sym in idx.symbols.items():
        if kind and sym.kind != kind:
            continue
        if pattern.search(sym.qualified_name):
            results.append(sym)
        if len(results) >= limit:
            break

    if not results:
        return f"No symbols matching '{query}' found."

    lines = []
    for s in results:
        loc = f"{s.file}:{s.line_start}-{s.line_end}"
        parent_info = f" (in {s.parent})" if s.parent else ""
        lines.append(f"[{s.kind}] {s.qualified_name}{parent_info}")
        lines.append(f"  {loc}")
        lines.append(f"  {s.signature}")
        if s.docstring:
            doc = s.docstring[:150].replace("\n", " ")
            lines.append(f"  doc: {doc}")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool: get_symbol
# ---------------------------------------------------------------------------

@mcp.tool()
def get_symbol(
    repo_path: str,
    symbol_name: str,
    file_path: Optional[str] = None,
) -> str:
    """Get the exact source code of a symbol.

    Args:
        repo_path: Absolute path to the indexed repository.
        symbol_name: Qualified symbol name (e.g. "MyClass.my_method" or "my_function").
        file_path: Optional relative file path to disambiguate.

    Returns:
        The exact source code of the symbol with file and line info.
    """
    idx = _get_index(str(Path(repo_path).resolve()))
    if idx is None:
        return "Error: Repository not indexed. Call index_repo first."

    root = Path(idx.root)
    candidates = []
    for key, sym in idx.symbols.items():
        if sym.qualified_name == symbol_name or sym.name == symbol_name:
            if file_path and sym.file != file_path:
                continue
            candidates.append(sym)

    if not candidates:
        return f"Symbol '{symbol_name}' not found. Try search_symbols to find it."

    parts = []
    for sym in candidates[:5]:  # Limit to 5 matches
        fpath = root / sym.file
        try:
            source = fpath.read_text(encoding="utf-8", errors="replace")
        except OSError:
            parts.append(f"# {sym.file} — could not read file")
            continue

        # Extract using byte offsets
        code = source[sym.byte_start:sym.byte_end]
        parts.append(f"# {sym.file}:{sym.line_start}-{sym.line_end} [{sym.kind}]")
        parts.append(code.rstrip())
        parts.append("")

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Tool: get_file_outline
# ---------------------------------------------------------------------------

@mcp.tool()
def get_file_outline(
    repo_path: str,
    file_path: str,
) -> str:
    """Get a compact outline of a file showing all symbols without their bodies.

    Args:
        repo_path: Absolute path to the indexed repository.
        file_path: Relative path to the file within the repo.

    Returns:
        File outline with symbol names, kinds, signatures, and line numbers.
    """
    idx = _get_index(str(Path(repo_path).resolve()))
    if idx is None:
        return "Error: Repository not indexed. Call index_repo first."

    file_entry = idx.files.get(file_path)
    if file_entry is None:
        # Try partial match
        matches = [f for f in idx.files if f.endswith(file_path) or file_path in f]
        if len(matches) == 1:
            file_path = matches[0]
            file_entry = idx.files[file_path]
        elif matches:
            return "Multiple files match:\n" + "\n".join(f"  {m}" for m in matches[:10])
        else:
            return f"File '{file_path}' not found in index."

    symbols = []
    for key, sym in idx.symbols.items():
        if sym.file == file_path:
            symbols.append(sym)

    symbols.sort(key=lambda s: s.line_start)

    lines = [
        f"# {file_path} ({file_entry.language}, {file_entry.size_bytes} bytes)",
        f"# {len(symbols)} symbols",
        "",
    ]
    for s in symbols:
        indent = "  " if s.parent else ""
        doc = ""
        if s.docstring:
            doc = f'  — "{s.docstring[:80]}"'
        lines.append(f"{indent}L{s.line_start}-{s.line_end} [{s.kind}] {s.signature}{doc}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool: get_repo_tree
# ---------------------------------------------------------------------------

@mcp.tool()
def get_repo_tree(
    repo_path: str,
    path: Optional[str] = None,
    max_depth: int = 3,
    show_symbols: bool = False,
) -> str:
    """Get the directory tree of the indexed repository.

    Args:
        repo_path: Absolute path to the indexed repository.
        path: Optional subdirectory to start from (relative path).
        max_depth: Maximum directory depth to show (default 3).
        show_symbols: If true, show symbol names under each file.

    Returns:
        Tree-formatted directory listing.
    """
    idx = _get_index(str(Path(repo_path).resolve()))
    if idx is None:
        return "Error: Repository not indexed. Call index_repo first."

    prefix = path.rstrip("/") + "/" if path else ""

    # Build tree structure
    tree: dict = {}
    for fpath, entry in sorted(idx.files.items()):
        if prefix and not fpath.startswith(prefix):
            continue
        rel = fpath[len(prefix):] if prefix else fpath
        parts = rel.split("/")
        if len(parts) - 1 > max_depth:
            # Truncate to max depth
            parts = parts[:max_depth + 1]
            parts[-1] = "..."

        node = tree
        for part in parts[:-1]:
            node = node.setdefault(part + "/", {})
        # Leaf is the filename
        if show_symbols and entry.symbols:
            node[parts[-1]] = entry.symbols
        else:
            node[parts[-1]] = None

    def render(node: dict, indent: str = "") -> list[str]:
        lines = []
        items = sorted(node.items(), key=lambda x: (not x[0].endswith("/"), x[0]))
        for i, (name, child) in enumerate(items):
            is_last = i == len(items) - 1
            connector = "└── " if is_last else "├── "
            lines.append(f"{indent}{connector}{name}")
            if isinstance(child, dict):
                ext = "    " if is_last else "│   "
                lines.extend(render(child, indent + ext))
            elif isinstance(child, list) and show_symbols:
                ext = "    " if is_last else "│   "
                for sym_name in child:
                    lines.append(f"{indent}{ext}  · {sym_name}")
        return lines

    root_label = path or str(Path(idx.root).name)
    output = [f"{root_label}/"] + render(tree)
    return "\n".join(output)


# ---------------------------------------------------------------------------
# Tool: get_context_bundle
# ---------------------------------------------------------------------------

@mcp.tool()
def get_context_bundle(
    repo_path: str,
    symbol_name: str,
    include_imports: bool = True,
    include_related: bool = True,
) -> str:
    """Get a symbol plus its surrounding context (imports, related symbols).

    Use this when you need to understand how a symbol fits into the codebase.

    Args:
        repo_path: Absolute path to the indexed repository.
        symbol_name: The symbol to build context around.
        include_imports: Include import statements from the file.
        include_related: Include other symbols referenced by this one.

    Returns:
        Bundled context: the symbol's code, imports, and related symbols.
    """
    idx = _get_index(str(Path(repo_path).resolve()))
    if idx is None:
        return "Error: Repository not indexed. Call index_repo first."

    root = Path(idx.root)

    # Find the symbol
    target = None
    for key, sym in idx.symbols.items():
        if sym.qualified_name == symbol_name or sym.name == symbol_name:
            target = sym
            break

    if target is None:
        return f"Symbol '{symbol_name}' not found. Try search_symbols."

    fpath = root / target.file
    try:
        source = fpath.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return f"Could not read {target.file}"

    parts = [
        f"# Context bundle for: {target.qualified_name}",
        f"# File: {target.file}:{target.line_start}-{target.line_end}",
        "",
    ]

    # Extract imports from top of file
    if include_imports:
        import_lines = []
        for line in source.split("\n"):
            stripped = line.strip()
            if stripped.startswith(("import ", "from ", "#include", "use ", "require",
                                     "const ", "using ", "package ")):
                import_lines.append(line)
            elif stripped.startswith(("def ", "class ", "function ", "fn ", "func ",
                                       "pub ", "type ", "struct ", "enum ", "trait ")):
                break  # Stop at first definition
        if import_lines:
            parts.append("## Imports")
            parts.extend(import_lines)
            parts.append("")

    # The symbol itself
    parts.append("## Implementation")
    code = source[target.byte_start:target.byte_end]
    parts.append(code.rstrip())
    parts.append("")

    # If it's a method, include the class outline
    if target.parent and include_related:
        for key, sym in idx.symbols.items():
            if sym.name == target.parent and sym.kind == "class" and sym.file == target.file:
                parts.append(f"## Parent class: {sym.name}")
                parts.append(f"# {sym.file}:{sym.line_start}-{sym.line_end}")
                parts.append(sym.signature)
                # List other methods
                siblings = [
                    s for s in idx.symbols.values()
                    if s.parent == target.parent and s.file == target.file and s.name != target.name
                ]
                if siblings:
                    parts.append("# Other members:")
                    for sib in sorted(siblings, key=lambda s: s.line_start):
                        parts.append(f"#   L{sib.line_start} {sib.signature}")
                parts.append("")
                break

    # Related symbols (same file, referenced by imports)
    if include_related and target.imports:
        related_found = []
        for imp_name in target.imports:
            for key, sym in idx.symbols.items():
                if sym.name == imp_name and sym.file != target.file:
                    related_found.append(sym)
                    break
        if related_found:
            parts.append("## Related symbols (from imports)")
            for r in related_found[:10]:
                parts.append(f"[{r.kind}] {r.qualified_name} — {r.file}:{r.line_start}")
                parts.append(f"  {r.signature}")
            parts.append("")

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Tool: list_files
# ---------------------------------------------------------------------------

@mcp.tool()
def list_files(
    repo_path: str,
    pattern: Optional[str] = None,
    language: Optional[str] = None,
) -> str:
    """List indexed files, optionally filtered by glob pattern or language.

    Args:
        repo_path: Absolute path to the indexed repository.
        pattern: Optional glob pattern to filter files (e.g. "*.py", "src/**/*.ts").
        language: Optional language filter (e.g. "python", "typescript").

    Returns:
        List of matching files with language and symbol count.
    """
    idx = _get_index(str(Path(repo_path).resolve()))
    if idx is None:
        return "Error: Repository not indexed. Call index_repo first."

    results = []
    for fpath, entry in sorted(idx.files.items()):
        if language and entry.language != language:
            continue
        if pattern and not fnmatch.fnmatch(fpath, pattern):
            continue
        results.append(f"{fpath}  ({entry.language}, {len(entry.symbols)} symbols)")

    if not results:
        return "No matching files found."

    return f"{len(results)} files:\n" + "\n".join(results)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    mcp.run()


if __name__ == "__main__":
    main()
