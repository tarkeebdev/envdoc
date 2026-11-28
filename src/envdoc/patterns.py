"""Regex rules that extract environment-variable references from source code.

Each :class:`Rule` captures the variable name as **group 1**. Rules that accept
an optional string default (``getenv("X", "0")``) expose it through
:attr:`Rule.default_group`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Tuple

# The captured name: identifiers only, no `$`, no digits-first.
NAME = r"([A-Za-z_][A-Za-z0-9_]*)"


@dataclass(frozen=True)
class Rule:
    """One extraction rule."""

    regex: object
    #: True for call-style lookups (``get`` / ``fetch``).
    is_call: bool = False
    #: Group index that holds a literal default value, if the rule captures one.
    default_group: Optional[int] = None


def _call(pattern: str, default_group: Optional[int] = None) -> Rule:
    """Append an optional ``"literal default"`` tail to a call-style pattern.

    The tail adds group 2 (quote) and group 3 (value), so ``default_group``
    callers pass ``3``. The backreference must point at the quote group.
    """
    if default_group is not None:
        pattern = pattern + r"(?:\s*,\s*(['\"])(.*?)\2)?"
    return Rule(regex=re.compile(pattern), is_call=True, default_group=default_group)


#: Rules applied to every scanned source file.
CODE_RULES: Tuple[Rule, ...] = (
    # Python / generic ....... os.environ["X"]   environ['X']
    Rule(re.compile(rf"\benviron\s*\[\s*['\"]{NAME}['\"]\s*\]")),
    # Python ................. os.environ.get("X", "fallback")
    _call(rf"\benviron\s*\.\s*get\s*\(\s*['\"]{NAME}['\"]", 3),
    # Python / PHP / Java .... getenv("X", "fallback")  System.getenv("X")
    _call(rf"\bgetenv\s*\(\s*['\"]{NAME}['\"]", 3),
    # Go ..................... os.Getenv("X")
    Rule(re.compile(rf"\bGetenv\s*\(\s*['\"]{NAME}['\"]"), is_call=True),
    # JS / TS ................ process.env.X
    Rule(re.compile(rf"\bprocess\s*\.\s*env\s*\.\s*{NAME}")),
    # JS / TS ................ process.env["X"]
    Rule(re.compile(rf"\bprocess\s*\.\s*env\s*\[\s*['\"]{NAME}['\"]\s*\]")),
    # Deno .................... Deno.env.get("X", "fallback")
    _call(rf"\bDeno\s*\.\s*env\s*\.\s*get\s*\(\s*['\"]{NAME}['\"]", 3),
    # Ruby .................... ENV["X"]
    Rule(re.compile(rf"\bENV\s*\[\s*['\"]{NAME}['\"]\s*\]")),
    # Ruby .................... ENV.fetch("X", "fallback")
    _call(rf"\bENV\s*\.\s*fetch\s*\(\s*['\"]{NAME}['\"]", 3),
    # PHP ..................... $_ENV["X"]
    Rule(re.compile(rf"\$_ENV\s*\[\s*['\"]{NAME}['\"]\s*\]")),
    # Rust .................... env!("X")
    Rule(re.compile(rf"\benv!\s*\(\s*['\"]{NAME}['\"]"), is_call=True),
    # Vite / webpack .......... import.meta.env.X
    Rule(re.compile(rf"\bimport\s*\.\s*meta\s*\.\s*env\s*\.\s*{NAME}")),
)

#: Rules applied only to shell / container / infra files.
SHELL_RULES: Tuple[Rule, ...] = (
    # ${VAR} - docker-compose, Dockerfile, k8s, shell
    Rule(re.compile(rf"\$\{{{NAME}\}}")),
    # $VAR - shell scripts (digit-leading names are skipped)
    Rule(re.compile(rf"\$(?![0-9]){NAME}")),
)

#: Environment variables supplied by the OS/shell itself - never app config.
IGNORED_NAMES: frozenset = frozenset(
    {
        # POSIX / shell
        "_",
        "HOME",
        "HOSTNAME",
        "IFS",
        "LANG",
        "LANGUAGE",
        "LC_ALL",
        "LOGNAME",
        "OLDPWD",
        "PATH",
        "PPID",
        "PS1",
        "PS2",
        "PWD",
        "RANDOM",
        "SECONDS",
        "SHELL",
        "SHLVL",
        "TERM",
        "TMPDIR",
        "TZ",
        "USER",
        # Windows
        "COMSPEC",
        "NUMBER_OF_PROCESSORS",
        "OS",
        "PATHEXT",
        "PROCESSOR_ARCHITECTURE",
        "PSModulePath",
        "SystemDrive",
        "SystemRoot",
        "USERNAME",
        "WINDIR",
        # Common runtime / editor internals
        "COLORTERM",
        "NODE_OPTIONS",
        "TERM_PROGRAM",
        "TMP",
        "TEMP",
    }
)

#: Prefixes that mark OS/tooling namespaces rather than app configuration.
IGNORED_PREFIXES: Tuple[str, ...] = ("LC_", "SSH_", "XDG_")
