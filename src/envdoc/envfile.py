"""Minimal ``.env`` reader and env-file discovery."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")

#: Ordered by preference when no ``.env`` exists.
_FALLBACKS = (".env", ".env.example", ".env.sample", ".env.template")

#: Markers a user can put in a comment to silence warnings.
IGNORE_MARKER = "envdoc:ignore"


@dataclass(frozen=True)
class EnvEntry:
    key: str
    value: str
    line: int
    source: str
    comment: str = ""
    quoted: bool = False


def _split_value(raw: str) -> tuple:
    """Strip quotes and inline comments from the right-hand side of ``KEY=``.

    Returns ``(value, quoted, inline_comment)``.
    """
    raw = raw.strip()
    if not raw:
        return "", False, ""
    if raw[0] in ("'", '"'):
        quote = raw[0]
        end = raw.find(quote, 1)
        if end == -1:
            return raw[1:], True, ""
        rest = raw[end + 1 :].strip()
        comment = rest.lstrip("#").strip()
        return raw[1:end], True, comment
    comment = ""
    if " #" in raw:
        raw, _, comment = raw.partition(" #")
        comment = comment.strip()
    elif raw.startswith("#"):
        raw, _, comment = raw.partition("#")
        comment = comment.strip()
    return raw.strip(), False, comment


def parse_env_file(path: Path) -> List[EnvEntry]:
    """Parse a dotenv-style file. Malformed lines are skipped silently."""
    entries: List[EnvEntry] = []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return entries

    pending = ""
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            pending = ""
            continue
        if stripped.startswith("#"):
            pending = stripped.lstrip("#").strip()
            continue
        match = _LINE.match(line)
        if not match:
            pending = ""
            continue
        value, quoted, inline = _split_value(match.group(2))
        entries.append(
            EnvEntry(
                key=match.group(1),
                value=value,
                line=lineno,
                source=path.name,
                comment=inline or pending,
                quoted=quoted,
            )
        )
        pending = ""
    return entries


def find_env_files(root: Path, explicit: Optional[Sequence[str]] = None) -> List[Path]:
    """Return env files, explicit paths first, otherwise root-level ``.env*``."""
    if explicit:
        out = []
        for item in explicit:
            candidate = Path(item)
            if not candidate.is_absolute():
                candidate = root / candidate
            out.append(candidate)
        return out
    try:
        return sorted(
            p for p in root.iterdir() if p.is_file() and p.name.startswith(".env")
        )
    except OSError:
        return []


def pick_primary(root: Path, files: Iterable[Path], explicit: Optional[Sequence[str]] = None) -> Optional[Path]:
    """Choose the file that counts as real configuration."""
    found = list(files)
    if not found:
        return None
    if explicit:
        return found[0]
    names = {p.name: p for p in found}
    for candidate in _FALLBACKS:
        if candidate in names:
            return names[candidate]
    return found[0]
