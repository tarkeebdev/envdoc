"""Walk a project, extract env-var references and load the env files."""

from __future__ import annotations

import fnmatch
import os
import re
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .envfile import EnvEntry, find_env_files, parse_env_file, pick_primary
from .patterns import CODE_RULES, IGNORED_NAMES, IGNORED_PREFIXES, SHELL_RULES

#: Directories that never contain application configuration.
SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".tox",
    ".nox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".eggs",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    "target",
    "vendor",
    "coverage",
    ".next",
    ".nuxt",
    ".idea",
    ".vscode",
    ".github",
}

#: Binary / asset / generated suffixes - skipped without reading.
SKIP_SUFFIXES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".svg",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".eot",
    ".mp3",
    ".mp4",
    ".mov",
    ".zip",
    ".tar",
    ".gz",
    ".bz2",
    ".7z",
    ".rar",
    ".pdf",
    ".pyc",
    ".pyo",
    ".so",
    ".dylib",
    ".dll",
    ".exe",
    ".bin",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".lock",
    ".min.js",
    ".min.css",
    ".map",
    ".pickle",
    ".parquet",
)

MAX_FILE_BYTES = 1_000_000

#: Files where ``$VAR`` / ``${VAR}`` interpolation is meaningful.
SHELL_SUFFIXES = {".sh", ".bash", ".zsh", ".fish", ".yml", ".yaml", ".tf"}
SHELL_NAMES = {
    "Dockerfile",
    "dockerfile",
    ".bashrc",
    ".zshrc",
    ".profile",
    ".envrc",
    "Makefile",
}
SHELL_PREFIXES = ("docker-compose", "compose.", "Dockerfile.")


@dataclass(frozen=True)
class Ref:
    """One reference to an environment variable."""

    name: str
    path: str  # project-relative, POSIX separators
    line: int
    has_default: bool = False
    provided: bool = False  # assigned by the code itself -> not an input
    default: Optional[str] = None  # literal fallback captured from the code


@dataclass
class ScanResult:
    root: Path
    refs: List[Ref] = field(default_factory=list)
    files_scanned: int = 0
    env_files: List[Path] = field(default_factory=list)
    primary: Optional[Path] = None
    defined: Dict[str, EnvEntry] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)

    @property
    def referenced(self) -> Dict[str, List[Ref]]:
        grouped: Dict[str, List[Ref]] = {}
        for ref in self.refs:
            grouped.setdefault(ref.name, []).append(ref)
        return grouped


def _is_ignored_name(name: str) -> bool:
    if name in IGNORED_NAMES:
        return True
    return any(name.startswith(prefix) for prefix in IGNORED_PREFIXES)


def _is_shellish(path: Path) -> bool:
    name = path.name
    if path.suffix.lower() in SHELL_SUFFIXES:
        return True
    if name in SHELL_NAMES:
        return True
    return any(name.startswith(prefix) for prefix in SHELL_PREFIXES)


def _skip_file(name: str) -> bool:
    lowered = name.lower()
    if lowered.startswith(".env"):
        return True  # env files are config, not source
    if lowered in ("makefile", "procfile", "dockerfile"):
        return False
    return any(lowered.endswith(suffix) for suffix in SKIP_SUFFIXES)


def _read_text(path: Path) -> Optional[str]:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) > MAX_FILE_BYTES:
        return None
    if b"\x00" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def _load_gitignore(root: Path) -> List[str]:
    path = root / ".gitignore"
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def _is_ignored(rel: str, patterns: Sequence[str]) -> bool:
    """Basic ``.gitignore`` support: globs, dirs and negation."""
    if not patterns:
        return False
    name = rel.rsplit("/", 1)[-1]
    parts = rel.split("/")
    ignored = False
    for raw in patterns:
        negate = raw.startswith("!")
        pattern = raw[1:] if negate else raw
        if pattern.startswith("/"):
            pattern = pattern[1:]
        if pattern.endswith("/"):
            pattern = pattern[:-1]
        if not pattern:
            continue
        candidates = [rel, name] + ["/".join(parts[:i]) for i in range(1, len(parts))]
        hit = any(fnmatch.fnmatchcase(candidate, pattern) for candidate in candidates)
        if not hit and "/" not in pattern:
            hit = any(fnmatch.fnmatchcase(part, pattern) for part in parts)
        if hit:
            ignored = not negate
    return ignored


def _iter_files(root: Path, gitignore: Sequence[str], exclude: Sequence[str]) -> Iterable[Tuple[Path, str]]:
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        keep = []
        for dirname in dirnames:
            if dirname in SKIP_DIRS:
                continue
            rel = dirname if rel_dir == "." else f"{rel_dir}/{dirname}"
            if _is_ignored(rel, gitignore):
                continue
            keep.append(dirname)
        dirnames[:] = keep

        for filename in filenames:
            if _skip_file(filename):
                continue
            rel = filename if rel_dir == "." else f"{rel_dir}/{filename}"
            if _is_ignored(rel, gitignore):
                continue
            if any(fnmatch.fnmatchcase(rel, pat) or fnmatch.fnmatchcase(filename, pat) for pat in exclude):
                continue
            yield Path(dirpath) / filename, rel


def _line_starts(text: str) -> List[int]:
    starts = [0]
    for index, char in enumerate(text):
        if char == "\n":
            starts.append(index + 1)
    return starts


def _extract(text: str, rel: str, shellish: bool) -> List[Ref]:
    starts = _line_starts(text)
    rules = CODE_RULES + (SHELL_RULES if shellish else ())
    found: Dict[Tuple[str, int], Ref] = {}
    for rule in rules:
        for match in rule.regex.finditer(text):
            name = match.group(1)
            if _is_ignored_name(name):
                continue
            line = bisect_right(starts, match.start(1))
            tail = text[match.end() : match.end() + 32]
            provided = re.match(r"\s*\]?\s*=(?!=)", tail) is not None

            default = None
            if rule.default_group is not None:
                captured = match.group(rule.default_group)
                if captured is not None:
                    default = captured
            # A non-literal default (getenv("X", other_var)) still counts.
            has_default = default is not None or (
                rule.is_call and re.match(r"\s*,", tail) is not None
            )

            found.setdefault(
                (name, line),
                Ref(
                    name=name,
                    path=rel,
                    line=line,
                    has_default=has_default,
                    provided=provided,
                    default=default,
                ),
            )
    return list(found.values())


def scan(
    root: Path,
    env_files: Optional[Sequence[str]] = None,
    exclude: Sequence[str] = (),
) -> ScanResult:
    """Scan ``root`` for env-var references and load its env files."""
    root = Path(root).resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"not a directory: {root}")

    gitignore = _load_gitignore(root)
    result = ScanResult(root=root)

    for path, rel in _iter_files(root, gitignore, exclude):
        text = _read_text(path)
        if text is None:
            continue
        result.files_scanned += 1
        result.refs.extend(_extract(text, rel, _is_shellish(path)))

    result.env_files = find_env_files(root, env_files)
    result.primary = pick_primary(root, result.env_files, env_files)
    if result.primary:
        if not result.primary.is_file():
            result.warnings.append(f"env file not found: {result.primary.name}")
        for entry in parse_env_file(result.primary):
            result.defined.setdefault(entry.key, entry)
    else:
        result.warnings.append("no .env file found - run `envdoc example` to create one")

    return result
