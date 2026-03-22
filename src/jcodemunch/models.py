"""Data models for jCodeMunch index."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional


@dataclass
class Symbol:
    """A code symbol (function, class, method, constant, etc.)."""

    name: str
    kind: str  # "function", "class", "method", "constant", "variable"
    file: str  # relative path from repo root
    line_start: int
    line_end: int
    byte_start: int
    byte_end: int
    signature: str = ""  # e.g. "def foo(x: int, y: str) -> bool"
    parent: Optional[str] = None  # parent class name for methods
    docstring: Optional[str] = None
    imports: list[str] = field(default_factory=list)  # symbols this depends on

    @property
    def qualified_name(self) -> str:
        if self.parent:
            return f"{self.parent}.{self.name}"
        return self.name


@dataclass
class FileEntry:
    """A file in the indexed repository."""

    path: str  # relative path
    language: str
    size_bytes: int
    symbols: list[str] = field(default_factory=list)  # symbol qualified names


@dataclass
class RepoIndex:
    """Full repository index."""

    root: str
    files: dict[str, FileEntry] = field(default_factory=dict)
    symbols: dict[str, Symbol] = field(default_factory=dict)  # keyed by "file::qualified_name"

    def save(self, path: Path) -> None:
        data = {
            "root": self.root,
            "files": {k: asdict(v) for k, v in self.files.items()},
            "symbols": {k: asdict(v) for k, v in self.symbols.items()},
        }
        path.write_text(json.dumps(data, indent=2))

    @classmethod
    def load(cls, path: Path) -> RepoIndex:
        data = json.loads(path.read_text())
        idx = cls(root=data["root"])
        for k, v in data.get("files", {}).items():
            idx.files[k] = FileEntry(**v)
        for k, v in data.get("symbols", {}).items():
            v.pop("qualified_name", None)  # computed property, not a field
            idx.symbols[k] = Symbol(**v)
        return idx
