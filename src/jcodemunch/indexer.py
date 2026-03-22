"""Repository indexer for jCodeMunch."""

from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Optional

from .models import FileEntry, RepoIndex, Symbol
from .parser import detect_language, parse_python, parse_generic

# Directories and files to skip
SKIP_DIRS: set[str] = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".tox", ".mypy_cache",
    ".pytest_cache", "venv", ".venv", "env", ".env", "dist", "build", ".next",
    ".nuxt", "target", "vendor", ".idea", ".vscode", "coverage", ".cache",
    ".eggs", "*.egg-info",
}

SKIP_FILES: set[str] = {
    ".DS_Store", "Thumbs.db", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
    "poetry.lock", "Pipfile.lock", "Cargo.lock", "go.sum", "composer.lock",
}

# Max file size to index (1 MB)
MAX_FILE_SIZE = 1_048_576


def _should_skip_dir(name: str) -> bool:
    for pattern in SKIP_DIRS:
        if fnmatch.fnmatch(name, pattern):
            return True
    return False


def index_repository(
    root: str | Path,
    include_patterns: Optional[list[str]] = None,
    exclude_patterns: Optional[list[str]] = None,
) -> RepoIndex:
    """Walk a repository and build a symbol index.

    Args:
        root: Path to the repository root.
        include_patterns: Optional glob patterns to include (e.g. ["*.py", "*.js"]).
        exclude_patterns: Optional glob patterns to exclude.

    Returns:
        A populated RepoIndex.
    """
    root = Path(root).resolve()
    index = RepoIndex(root=str(root))

    for path in _walk_files(root, include_patterns, exclude_patterns):
        rel = str(path.relative_to(root))
        lang = detect_language(path)
        if lang is None:
            continue

        try:
            size = path.stat().st_size
            if size > MAX_FILE_SIZE:
                continue
            source = path.read_text(encoding="utf-8", errors="replace")
        except (OSError, UnicodeDecodeError):
            continue

        # Parse symbols
        if lang == "python":
            symbols = parse_python(source, rel)
        else:
            symbols = parse_generic(source, rel, lang)

        # Register file
        sym_names = [s.qualified_name for s in symbols]
        index.files[rel] = FileEntry(
            path=rel, language=lang, size_bytes=size, symbols=sym_names
        )

        # Register symbols
        for sym in symbols:
            key = f"{rel}::{sym.qualified_name}"
            index.symbols[key] = sym

    return index


def _walk_files(
    root: Path,
    include_patterns: Optional[list[str]],
    exclude_patterns: Optional[list[str]],
):
    """Yield files from the repo, respecting skip lists and user patterns."""
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = sorted(current.iterdir(), key=lambda e: e.name)
        except PermissionError:
            continue
        for entry in entries:
            if entry.is_dir():
                if not _should_skip_dir(entry.name):
                    stack.append(entry)
                continue

            if entry.name in SKIP_FILES:
                continue

            if include_patterns:
                if not any(fnmatch.fnmatch(entry.name, p) for p in include_patterns):
                    continue
            if exclude_patterns:
                if any(fnmatch.fnmatch(entry.name, p) for p in exclude_patterns):
                    continue

            yield entry
