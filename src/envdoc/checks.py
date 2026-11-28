"""Compare code references with env-file keys and classify the differences."""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set

from .envfile import EnvEntry, IGNORE_MARKER
from .patterns import IGNORED_NAMES, IGNORED_PREFIXES
from .scanner import Ref, ScanResult

KIND_MISSING = "missing"
KIND_UNUSED = "unused"


@dataclass
class Finding:
    name: str
    kind: str
    refs: List[Ref] = field(default_factory=list)
    suggestion: Optional[str] = None
    note: Optional[str] = None

    @property
    def blocking(self) -> bool:
        """Missing vars without a fallback in code crash the app."""
        if self.kind != KIND_MISSING:
            return False
        return not all(ref.has_default for ref in self.refs)

    @property
    def locations(self) -> List[str]:
        seen: List[str] = []
        for ref in self.refs:
            where = f"{ref.path}:{ref.line}"
            if where not in seen:
                seen.append(where)
        return seen


@dataclass
class Analysis:
    root: Path
    refs: List[Ref]
    defined: Dict[str, EnvEntry]
    missing: List[Finding]
    unused: List[Finding]
    provided: Set[str]
    files_scanned: int
    env_file: Optional[Path]
    env_files: List[Path]
    warnings: List[str] = field(default_factory=list)
    ignored: Set[str] = field(default_factory=set)

    @property
    def blocking(self) -> List[Finding]:
        return [f for f in self.missing if f.blocking]

    @property
    def referenced_count(self) -> int:
        return len({ref.name for ref in self.refs})

    @property
    def ok(self) -> bool:
        return not self.blocking

    @property
    def issue_count(self) -> int:
        return len(self.missing) + len(self.unused)

    def to_dict(self) -> dict:
        return {
            "project": str(self.root),
            "env_file": self.env_file.name if self.env_file else None,
            "env_files": [p.name for p in self.env_files],
            "files_scanned": self.files_scanned,
            "referenced": sorted({ref.name for ref in self.refs}),
            "defined": sorted(self.defined),
            "provided_in_code": sorted(self.provided),
            "missing": [
                {
                    "name": f.name,
                    "blocking": f.blocking,
                    "note": f.note,
                    "suggestion": f.suggestion,
                    "locations": f.locations,
                }
                for f in self.missing
            ],
            "unused": [
                {
                    "name": f.name,
                    "suggestion": f.suggestion,
                    "defined_in": self.defined[f.name].source if f.name in self.defined else None,
                    "line": self.defined[f.name].line if f.name in self.defined else None,
                }
                for f in self.unused
            ],
            "warnings": self.warnings,
            "ok": self.ok,
            "issues": self.issue_count,
        }


def _is_os_var(name: str) -> bool:
    if name in IGNORED_NAMES:
        return True
    return any(name.startswith(prefix) for prefix in IGNORED_PREFIXES)


def _closest(name: str, options: Sequence[str]) -> Optional[str]:
    if not options:
        return None
    matches = difflib.get_close_matches(name, list(options), n=1, cutoff=0.72)
    if not matches or matches[0] == name:
        return None
    return matches[0]


def analyze(result: ScanResult, ignore: Sequence[str] = ()) -> Analysis:
    """Turn a :class:`ScanResult` into classified findings."""
    ignored: Set[str] = set(ignore)
    referenced = result.referenced
    defined = {k: v for k, v in result.defined.items() if k not in ignored}

    missing: List[Finding] = []
    for name, refs in sorted(referenced.items()):
        if name in ignored or _is_os_var(name):
            continue
        if any(ref.provided for ref in refs):
            continue  # the code sets it itself
        if name in defined:
            continue
        missing.append(
            Finding(
                name=name,
                kind=KIND_MISSING,
                refs=refs,
                suggestion=_closest(name, sorted(defined)),
                note="has default in code" if all(ref.has_default for ref in refs) else None,
            )
        )

    unused: List[Finding] = []
    ref_names = sorted(referenced)
    for key, entry in sorted(defined.items()):
        if key in referenced or key in ignored:
            continue
        if IGNORE_MARKER in entry.comment:
            continue
        unused.append(
            Finding(
                name=key,
                kind=KIND_UNUSED,
                suggestion=_closest(key, ref_names),
            )
        )

    # A typo usually shows up on both sides - link them together.
    missing_names = {f.name for f in missing}
    for finding in unused:
        if finding.suggestion in missing_names:
            finding.note = "typo? code uses " + str(finding.suggestion)
    unused_names = {f.name for f in unused}
    for finding in missing:
        if finding.suggestion in unused_names:
            finding.note = "typo? .env has " + str(finding.suggestion)

    return Analysis(
        root=result.root,
        refs=result.refs,
        defined=result.defined,
        missing=missing,
        unused=unused,
        provided={ref.name for ref in result.refs if ref.provided},
        files_scanned=result.files_scanned,
        env_file=result.primary,
        env_files=result.env_files,
        warnings=result.warnings,
        ignored=ignored,
    )
