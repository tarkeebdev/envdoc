"""Regex rules that extract environment-variable references from source code.

Every rule must capture the variable name as **group 1**.
"""

from __future__ import annotations

import re
from typing import Pattern, Tuple

# The captured name: identifiers only, no `$`, no digits-first.
NAME = r"([A-Za-z_][A-Za-z0-9_]*)"

#: Rules applied to every scanned source file.
CODE_RULES: Tuple[Pattern[str], ...] = (
    # Python / generic ....... os.environ["X"]   environ['X']
    re.compile(rf"\benviron\s*\[\s*['\"]{NAME}['\"]\s*\]"),
    # Python ................. os.environ.get("X")
    re.compile(rf"\benviron\s*\.\s*get\s*\(\s*['\"]{NAME}['\"]"),
    # Python / PHP / Java .... getenv("X")  System.getenv("X")
    re.compile(rf"\bgetenv\s*\(\s*['\"]{NAME}['\"]"),
    # Go ..................... os.Getenv("X")
    re.compile(rf"\bGetenv\s*\(\s*['\"]{NAME}['\"]"),
    # JS / TS ................ process.env.X
    re.compile(rf"\bprocess\s*\.\s*env\s*\.\s*{NAME}"),
    # JS / TS ................ process.env["X"]
    re.compile(rf"\bprocess\s*\.\s*env\s*\[\s*['\"]{NAME}['\"]\s*\]"),
    # Deno .................... Deno.env.get("X")
    re.compile(rf"\bDeno\s*\.\s*env\s*\.\s*get\s*\(\s*['\"]{NAME}['\"]"),
    # Ruby .................... ENV["X"]
    re.compile(rf"\bENV\s*\[\s*['\"]{NAME}['\"]\s*\]"),
    # Ruby .................... ENV.fetch("X")
    re.compile(rf"\bENV\s*\.\s*fetch\s*\(\s*['\"]{NAME}['\"]"),
    # PHP ..................... $_ENV["X"]
    re.compile(rf"\$_ENV\s*\[\s*['\"]{NAME}['\"]\s*\]"),
    # Rust .................... env!("X")
    re.compile(rf"\benv!\s*\(\s*['\"]{NAME}['\"]"),
    # Vite / webpack .......... import.meta.env.X
    re.compile(rf"\bimport\s*\.\s*meta\s*\.\s*env\s*\.\s*{NAME}"),
)

#: Rules applied only to shell / container / infra files.
SHELL_RULES: Tuple[Pattern[str], ...] = (
    # ${VAR} - docker-compose, Dockerfile, k8s, shell
    re.compile(rf"\$\{{{NAME}\}}"),
    # $VAR - shell scripts (digit-leading names are skipped)
    re.compile(rf"\$(?![0-9]){NAME}"),
)

#: Rules for call-style lookups (``get``/``fetch``) - these can carry a default.
_CALL_RULE = {
    id(rule): re.search(r"(?i)get|fetch", rule.pattern) is not None
    for rule in CODE_RULES
}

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
