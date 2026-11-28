"""Human and machine readable rendering of an :class:`~envdoc.checks.Analysis`."""

from __future__ import annotations

import json
import os
import sys
from typing import List, Optional

from . import __version__
from .checks import Analysis, Finding

_RESET = "\033[0m"


class Palette:
    """ANSI colours, disabled for pipes, ``NO_COLOR`` or ``--no-color``."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        if not self.enabled:
            return text
        return f"\033[{code}m{text}{_RESET}"

    def red(self, text: str) -> str:
        return self._wrap("31", text)

    def yellow(self, text: str) -> str:
        return self._wrap("33", text)

    def green(self, text: str) -> str:
        return self._wrap("32", text)

    def cyan(self, text: str) -> str:
        return self._wrap("36", text)

    def dim(self, text: str) -> str:
        return self._wrap("2", text)

    def bold(self, text: str) -> str:
        return self._wrap("1", text)


def should_color(no_color: bool = False) -> bool:
    if no_color or os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return sys.stdout.isatty()


def _pad(name: str, width: int) -> str:
    return name.ljust(width)


def _render_findings(
    findings: List[Finding],
    symbol: str,
    label: str,
    palette: "Palette",
    paint,
    analysis: Analysis,
) -> List[str]:
    if not findings:
        return []
    width = max(len(f.name) for f in findings)
    lines = [f"  {paint(symbol)} {label} ({len(findings)})"]
    for finding in findings:
        if finding.kind == "missing":
            where = ", ".join(finding.locations[:3])
            if len(finding.locations) > 3:
                where += f" +{len(finding.locations) - 3} more"
        else:
            entry = analysis.defined.get(finding.name)
            where = f"{entry.source}:{entry.line}" if entry else ""
        lines.append(f"    {_pad(finding.name, width)}   {palette.dim(where)}")
        if finding.note:
            lines.append(f"    {' ' * width}   {palette.yellow('↳ ' + finding.note)}")
        elif finding.suggestion:
            lines.append(
                f"    {' ' * width}   {palette.cyan('↳ did you mean ' + finding.suggestion + '?')}"
            )
    return lines


def render(analysis: Analysis, color: Optional[Palette] = None) -> str:
    color = color or Palette(enabled=False)
    lines: List[str] = []

    lines.append(color.bold(f"envdoc v{__version__}"))
    lines.append(color.dim("─" * 60))
    lines.append(f"  project    {analysis.root}")
    env_name = analysis.env_file.name if analysis.env_file else "(none)"
    keys = f" ({len(analysis.defined)} keys)" if analysis.defined else ""
    lines.append(f"  env file   {env_name}{keys}")
    lines.append(
        f"  scanned    {analysis.files_scanned} files · "
        f"{analysis.referenced_count} vars referenced"
    )
    lines.append("")

    for warning in analysis.warnings:
        lines.append(f"  {color.yellow('!')} {warning}")
    if analysis.warnings:
        lines.append("")

    if analysis.missing:
        lines.extend(
            _render_findings(analysis.missing, "✖", "MISSING", color, color.red, analysis)
        )
        lines.append("")
    if analysis.unused:
        lines.extend(
            _render_findings(analysis.unused, "▲", "UNUSED", color, color.yellow, analysis)
        )
        lines.append("")

    checked = analysis.referenced_count - len(analysis.missing)
    if not analysis.issue_count:
        lines.append(f"  {color.green('✔')} all clear - {checked} vars checked")
    else:
        blocking = len(analysis.blocking)
        if blocking:
            lines.append(
                f"  {color.red('✖')} {blocking} blocking issue(s) - "
                f"the app will crash at runtime"
            )
            if len(analysis.missing) > blocking:
                soft = len(analysis.missing) - blocking
                lines.append(f"    {color.yellow('+')} {soft} missing var(s) with defaults")
        else:
            lines.append(f"  {color.yellow('▲')} {analysis.issue_count} issue(s), none blocking")
        lines.append(f"  {color.dim('exit code: 1  ·  run `envdoc example` to sync .env.example')}")

    return "\n".join(lines)


def to_json(analysis: Analysis) -> str:
    return json.dumps(analysis.to_dict(), indent=2, ensure_ascii=False)
