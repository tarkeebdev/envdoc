"""Fix planning: turn findings into concrete, reviewable edits to ``.env``."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .checks import Analysis, Finding

KIND_ADD = "add"
KIND_RENAME = "rename"
KIND_REMOVE = "remove"
KIND_KEEP = "keep"


@dataclass
class Fix:
    kind: str
    variable: str
    reason: str
    target: Optional[str] = None  # old name for a rename
    value: Optional[str] = None  # suggested value for an add
    line: Optional[int] = None
    blocking: bool = False

    @property
    def summary(self) -> str:
        if self.kind == KIND_ADD:
            return f"add {self.variable}={self.value or ''}"
        if self.kind == KIND_RENAME:
            return f"rename {self.target} -> {self.variable}"
        if self.kind == KIND_REMOVE:
            return f"remove {self.variable} (unused)"
        return f"keep {self.variable}"


def plan_fixes(analysis: Analysis, include_unused: bool = False) -> List[Fix]:
    """Build an ordered, safe-to-apply list of edits.

    Renames run before additions so a typo repair frees the name it needs.
    """
    fixes: List[Fix] = []

    renames: Dict[str, Finding] = {}
    for finding in analysis.missing:
        # Only rename when the .env side is clearly unused - never lose a value.
        if (
            finding.suggestion
            and finding.suggestion in {f.name for f in analysis.unused}
        ):
            renames[finding.suggestion] = finding

    for old_name, finding in sorted(renames.items()):
        entry = analysis.defined.get(old_name)
        fixes.append(
            Fix(
                kind=KIND_RENAME,
                variable=finding.name,
                target=old_name,
                reason=f"code reads {finding.name}; .env has {old_name}",
                line=entry.line if entry else None,
                blocking=finding.blocking,
            )
        )

    renamed = {f.target for f in fixes if f.kind == KIND_RENAME}
    for finding in analysis.missing:
        if finding.name in {f.variable for f in fixes if f.kind == KIND_RENAME}:
            continue
        if finding.suggestion in renamed:
            continue  # covered by the rename above
        default = next(
            (r.default for r in finding.refs if r.default is not None), None
        )
        fixes.append(
            Fix(
                kind=KIND_ADD,
                variable=finding.name,
                value=default,
                reason="read by the code but not configured",
                blocking=finding.blocking,
            )
        )

    if include_unused:
        protected = {f.target for f in fixes if f.kind == KIND_RENAME}
        for finding in analysis.unused:
            if finding.name in protected:
                continue
            if finding.suggestion:
                continue  # looks like a typo - do not delete automatically
            entry = analysis.defined.get(finding.name)
            fixes.append(
                Fix(
                    kind=KIND_REMOVE,
                    variable=finding.name,
                    line=entry.line if entry else None,
                    reason="not referenced anywhere in the code",
                )
            )

    order = {KIND_RENAME: 0, KIND_ADD: 1, KIND_REMOVE: 2}
    return sorted(fixes, key=lambda f: (order.get(f.kind, 9), f.variable))


_KEY_LINE = re.compile(
    r"^(?P<prefix>\s*(?:export\s+)?)(?P<key>[A-Za-z_][A-Za-z0-9_]*)(?P<sep>\s*=)"
)


def render(env_text: str, fixes: Sequence[Fix]) -> str:
    """Apply fixes to env-file text. Pure function - never touches disk."""
    lines = env_text.splitlines()
    out: List[str] = []

    renames = {f.target: f for f in fixes if f.kind == KIND_RENAME}
    removes = {f.variable for f in fixes if f.kind == KIND_REMOVE}
    adds = [f for f in fixes if f.kind == KIND_ADD]
    already = set()

    for line in lines:
        match = _KEY_LINE.match(line)
        if match:
            key = match.group("key")
            if key in removes:
                continue
            if key in renames:
                fix = renames[key]
                line = (
                    match.group("prefix")
                    + fix.variable
                    + match.group("sep")
                    + line[match.end() :]
                )
                already.add(fix.variable)
        out.append(line)

    for fix in adds:
        if fix.variable in already:
            continue
        out.append(f"{fix.variable}={fix.value or ''}")

    if out and out[-1] != "":
        out.append("")
    return "\n".join(out)


def diff(before: str, after: str, filename: str = ".env") -> str:
    """Unified diff for humans and for LLM context."""
    if before == after:
        return ""
    return "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"a/{filename}",
            tofile=f"b/{filename}",
        )
    )


def apply_fixes(
    analysis: Analysis, env_path: Path, fixes: Sequence[Fix], dry_run: bool = True
) -> Dict[str, object]:
    """Return what *would* change, and change it when ``dry_run`` is False."""
    try:
        before = env_path.read_text(encoding="utf-8")
    except OSError:
        before = ""

    after = render(before, fixes)
    patch = diff(before, after, env_path.name or ".env")

    changed = [f.summary for f in fixes] if before != after else []
    written = False
    if not dry_run and before != after:
        env_path.write_text(after, encoding="utf-8")
        written = True

    return {
        "dry_run": dry_run,
        "written": written,
        "file": str(env_path),
        "changed": changed,
        "patch": patch,
        "blocking": sum(1 for f in fixes if f.blocking),
    }


def plan_as_text(fixes: Sequence[Fix], empty_message: str = "nothing to fix") -> str:
    if not fixes:
        return empty_message
    width = max(len(f.summary) for f in fixes)
    rows = []
    for fix in fixes:
        flag = "!" if fix.blocking else " "
        rows.append(f" {flag} {fix.summary.ljust(width)}   ({fix.reason})")
    return "\n".join(rows)
