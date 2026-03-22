"""Language-aware code parsers for jCodeMunch."""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Optional

from .models import Symbol

# ---------------------------------------------------------------------------
# Language detection
# ---------------------------------------------------------------------------

LANG_MAP: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".go": "go",
    ".rs": "rust",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".hpp": "cpp",
    ".cc": "cpp",
    ".rb": "ruby",
    ".php": "php",
    ".swift": "swift",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".cs": "csharp",
    ".scala": "scala",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".lua": "lua",
    ".r": "r",
    ".R": "r",
}


def detect_language(path: Path) -> Optional[str]:
    return LANG_MAP.get(path.suffix)


# ---------------------------------------------------------------------------
# Python parser (AST-based, high fidelity)
# ---------------------------------------------------------------------------


def _get_end_line(node: ast.AST, source_lines: list[str]) -> int:
    if hasattr(node, "end_lineno") and node.end_lineno is not None:
        return node.end_lineno
    return node.lineno


def _get_docstring(node: ast.AST) -> Optional[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        ds = ast.get_docstring(node)
        return ds
    return None


def _signature_from_funcdef(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    try:
        args = ast.unparse(node.args)
    except Exception:
        args = "..."
    ret = ""
    if node.returns:
        try:
            ret = f" -> {ast.unparse(node.returns)}"
        except Exception:
            pass
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    return f"{prefix} {node.name}({args}){ret}"


def parse_python(source: str, rel_path: str) -> list[Symbol]:
    """Parse Python source using the ast module."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    lines = source.split("\n")
    line_offsets = _compute_line_offsets(source)
    symbols: list[Symbol] = []

    # Collect top-level imports for dependency tracking
    import_names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                import_names.append(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                import_names.append(alias.asname or alias.name)

    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = _get_end_line(node, lines)
            symbols.append(Symbol(
                name=node.name,
                kind="function",
                file=rel_path,
                line_start=node.lineno,
                line_end=end,
                byte_start=line_offsets[node.lineno - 1],
                byte_end=line_offsets[end] if end < len(line_offsets) else len(source),
                signature=_signature_from_funcdef(node),
                docstring=_get_docstring(node),
                imports=import_names,
            ))
        elif isinstance(node, ast.ClassDef):
            end = _get_end_line(node, lines)
            symbols.append(Symbol(
                name=node.name,
                kind="class",
                file=rel_path,
                line_start=node.lineno,
                line_end=end,
                byte_start=line_offsets[node.lineno - 1],
                byte_end=line_offsets[end] if end < len(line_offsets) else len(source),
                signature=f"class {node.name}",
                docstring=_get_docstring(node),
                imports=import_names,
            ))
            # Parse methods
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    m_end = _get_end_line(child, lines)
                    symbols.append(Symbol(
                        name=child.name,
                        kind="method",
                        file=rel_path,
                        line_start=child.lineno,
                        line_end=m_end,
                        byte_start=line_offsets[child.lineno - 1],
                        byte_end=line_offsets[m_end] if m_end < len(line_offsets) else len(source),
                        signature=_signature_from_funcdef(child),
                        parent=node.name,
                        docstring=_get_docstring(child),
                    ))

        elif isinstance(node, ast.Assign):
            # Top-level constants (ALL_CAPS names)
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.isupper():
                    end = _get_end_line(node, lines)
                    try:
                        val_repr = ast.unparse(node.value)
                        if len(val_repr) > 100:
                            val_repr = val_repr[:100] + "..."
                    except Exception:
                        val_repr = "..."
                    symbols.append(Symbol(
                        name=target.id,
                        kind="constant",
                        file=rel_path,
                        line_start=node.lineno,
                        line_end=end,
                        byte_start=line_offsets[node.lineno - 1],
                        byte_end=line_offsets[end] if end < len(line_offsets) else len(source),
                        signature=f"{target.id} = {val_repr}",
                    ))

    return symbols


# ---------------------------------------------------------------------------
# Generic regex-based parser (JS/TS/Java/Go/Rust/C/C++/Ruby/etc.)
# ---------------------------------------------------------------------------

# Patterns keyed by language
_PATTERNS: dict[str, list[tuple[str, re.Pattern[str]]]] = {
    "javascript": [
        ("function", re.compile(
            r"^(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(", re.MULTILINE
        )),
        ("function", re.compile(
            r"^(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?\(", re.MULTILINE
        )),
        ("class", re.compile(
            r"^(?:export\s+)?class\s+(\w+)", re.MULTILINE
        )),
    ],
    "go": [
        ("function", re.compile(
            r"^func\s+(\w+)\s*\(", re.MULTILINE
        )),
        ("method", re.compile(
            r"^func\s+\(\w+\s+\*?(\w+)\)\s+(\w+)\s*\(", re.MULTILINE
        )),
        ("class", re.compile(
            r"^type\s+(\w+)\s+struct\s*\{", re.MULTILINE
        )),
        ("class", re.compile(
            r"^type\s+(\w+)\s+interface\s*\{", re.MULTILINE
        )),
    ],
    "rust": [
        ("function", re.compile(
            r"^(?:pub\s+)?(?:async\s+)?fn\s+(\w+)", re.MULTILINE
        )),
        ("class", re.compile(
            r"^(?:pub\s+)?struct\s+(\w+)", re.MULTILINE
        )),
        ("class", re.compile(
            r"^(?:pub\s+)?enum\s+(\w+)", re.MULTILINE
        )),
        ("class", re.compile(
            r"^(?:pub\s+)?trait\s+(\w+)", re.MULTILINE
        )),
    ],
    "java": [
        ("class", re.compile(
            r"^(?:public|private|protected)?\s*(?:static\s+)?(?:abstract\s+)?class\s+(\w+)",
            re.MULTILINE,
        )),
        ("class", re.compile(
            r"^(?:public|private|protected)?\s*interface\s+(\w+)", re.MULTILINE
        )),
        ("function", re.compile(
            r"^\s+(?:public|private|protected)\s+(?:static\s+)?(?:\w+(?:<[^>]+>)?)\s+(\w+)\s*\(",
            re.MULTILINE,
        )),
    ],
    "ruby": [
        ("function", re.compile(r"^\s*def\s+(\w+)", re.MULTILINE)),
        ("class", re.compile(r"^class\s+(\w+)", re.MULTILINE)),
        ("class", re.compile(r"^module\s+(\w+)", re.MULTILINE)),
    ],
    "csharp": [
        ("class", re.compile(
            r"^(?:public|private|protected|internal)?\s*(?:static\s+)?(?:partial\s+)?class\s+(\w+)",
            re.MULTILINE,
        )),
        ("function", re.compile(
            r"^\s+(?:public|private|protected|internal)\s+(?:static\s+)?(?:async\s+)?(?:\w+(?:<[^>]+>)?)\s+(\w+)\s*\(",
            re.MULTILINE,
        )),
    ],
    "php": [
        ("function", re.compile(r"^\s*(?:public|private|protected)?\s*function\s+(\w+)", re.MULTILINE)),
        ("class", re.compile(r"^class\s+(\w+)", re.MULTILINE)),
    ],
    "swift": [
        ("function", re.compile(r"^\s*(?:public|private|internal|open)?\s*func\s+(\w+)", re.MULTILINE)),
        ("class", re.compile(r"^(?:public|private|internal|open)?\s*class\s+(\w+)", re.MULTILINE)),
        ("class", re.compile(r"^(?:public|private|internal|open)?\s*struct\s+(\w+)", re.MULTILINE)),
    ],
    "kotlin": [
        ("function", re.compile(r"^\s*(?:fun|suspend\s+fun)\s+(\w+)", re.MULTILINE)),
        ("class", re.compile(r"^(?:data\s+)?class\s+(\w+)", re.MULTILINE)),
    ],
    "scala": [
        ("function", re.compile(r"^\s*def\s+(\w+)", re.MULTILINE)),
        ("class", re.compile(r"^(?:case\s+)?class\s+(\w+)", re.MULTILINE)),
        ("class", re.compile(r"^object\s+(\w+)", re.MULTILINE)),
        ("class", re.compile(r"^trait\s+(\w+)", re.MULTILINE)),
    ],
}
# TypeScript uses the same patterns as JavaScript
_PATTERNS["typescript"] = _PATTERNS["javascript"]
_PATTERNS["c"] = [
    ("function", re.compile(
        r"^(?:\w+[\s*]+)+(\w+)\s*\([^)]*\)\s*\{", re.MULTILINE
    )),
]
_PATTERNS["cpp"] = _PATTERNS["c"] + [
    ("class", re.compile(r"^class\s+(\w+)", re.MULTILINE)),
    ("class", re.compile(r"^struct\s+(\w+)", re.MULTILINE)),
]


def _compute_line_offsets(source: str) -> list[int]:
    """Return byte offset of the start of each line."""
    offsets = [0]
    encoded = source.encode("utf-8")
    for i, b in enumerate(encoded):
        if b == ord("\n"):
            offsets.append(i + 1)
    return offsets


def _find_block_end(source: str, start_pos: int) -> int:
    """Find the end of a brace-delimited block starting near start_pos."""
    brace_pos = source.find("{", start_pos)
    if brace_pos == -1:
        # No braces — take to end of line
        nl = source.find("\n", start_pos)
        return nl if nl != -1 else len(source)
    depth = 0
    in_string = False
    escape = False
    quote_char = ""
    i = brace_pos
    while i < len(source):
        ch = source[i]
        if escape:
            escape = False
            i += 1
            continue
        if ch == "\\":
            escape = True
            i += 1
            continue
        if in_string:
            if ch == quote_char:
                in_string = False
        else:
            if ch in ('"', "'", "`"):
                in_string = True
                quote_char = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i + 1
        i += 1
    return len(source)


def _find_python_style_block_end(lines: list[str], start_line: int) -> int:
    """Find end of an indented block (Ruby, Python-like)."""
    if start_line >= len(lines):
        return start_line
    # Determine indentation of the definition line
    def_indent = len(lines[start_line]) - len(lines[start_line].lstrip())
    end = start_line
    for i in range(start_line + 1, len(lines)):
        stripped = lines[i].strip()
        if not stripped:
            end = i
            continue
        indent = len(lines[i]) - len(lines[i].lstrip())
        if indent > def_indent:
            end = i
        else:
            break
    return end


def parse_generic(source: str, rel_path: str, language: str) -> list[Symbol]:
    """Parse source code using regex patterns for the given language."""
    patterns = _PATTERNS.get(language, [])
    if not patterns:
        return []

    lines = source.split("\n")
    line_offsets = _compute_line_offsets(source)
    symbols: list[Symbol] = []
    uses_braces = language not in ("ruby", "python")

    for kind, pattern in patterns:
        for match in pattern.finditer(source):
            # Handle Go methods which have receiver type as group 1 and name as group 2
            if language == "go" and kind == "method" and match.lastindex and match.lastindex >= 2:
                parent_name = match.group(1)
                name = match.group(2)
            else:
                name = match.group(1)
                parent_name = None

            start_pos = match.start()
            # Calculate line number
            line_start = source[:start_pos].count("\n") + 1

            # Find block end
            if uses_braces:
                end_pos = _find_block_end(source, start_pos)
            else:
                end_pos_line = _find_python_style_block_end(lines, line_start - 1)
                end_pos = line_offsets[end_pos_line + 1] if end_pos_line + 1 < len(line_offsets) else len(source)

            line_end = source[:end_pos].count("\n") + 1

            # Build signature from first line of match
            sig_end = source.find("\n", start_pos)
            signature = source[start_pos:sig_end].strip() if sig_end != -1 else source[start_pos:].strip()
            if len(signature) > 120:
                signature = signature[:120] + "..."

            actual_kind = kind
            if language == "go" and kind == "method":
                actual_kind = "method"

            symbols.append(Symbol(
                name=name,
                kind=actual_kind,
                file=rel_path,
                line_start=line_start,
                line_end=line_end,
                byte_start=start_pos,
                byte_end=end_pos,
                signature=signature,
                parent=parent_name,
            ))

    return symbols
