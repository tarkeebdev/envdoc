"""MCP server exposing envdoc tools to AI coding agents.

Transport: stdio, one JSON-RPC 2.0 message per line. Zero dependencies, so
``envdoc mcp`` runs anywhere Python does.

Register with Claude Code::

    claude mcp add envdoc -- envdoc mcp

or any MCP client::

    {"mcpServers": {"envdoc": {"command": "envdoc", "args": ["mcp"]}}}
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .checks import analyze
from .example import build_example
from .fixes import apply_fixes, plan_as_text, plan_fixes
from .report import to_json
from .scanner import scan

SERVER_NAME = "envdoc"
PROTOCOL_VERSION = "2025-06-18"

PROJECT_PATH = {
    "type": "string",
    "description": "Absolute path of the project to inspect. Defaults to the server's working directory.",
}

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "env_check",
        "description": (
            "Audit a project's environment variables. Returns MISSING variables "
            "(read by code but absent from .env - these crash at runtime), UNUSED "
            "variables, and typo suggestions linking the two (e.g. API_KEY in code "
            "vs API_KEYS in .env). "
            "CALL THIS BEFORE running, building, deploying or debugging an app "
            "that failed with a KeyError/undefined-variable error. "
            "Output is JSON: use missing[].locations to jump to the source."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"project_path": PROJECT_PATH, "strict": {
                "type": "boolean",
                "description": "Also count unused variables as failures.",
                "default": False,
            }},
            "additionalProperties": False,
        },
    },
    {
        "name": "env_fix",
        "description": (
            "Propose a patch for the project's .env file: renames typo'd keys to "
            "the name the code actually reads, and appends missing keys (using the "
            "code's default value when one exists). "
            "DRY RUN by default - returns a unified diff without touching disk. "
            "Set apply=true to write the file. "
            "Use env_check first to see the problems."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": PROJECT_PATH,
                "apply": {
                    "type": "boolean",
                    "description": "Write the changes to .env (default false = dry run).",
                    "default": False,
                },
                "include_unused": {
                    "type": "boolean",
                    "description": "Also remove .env keys that nothing reads. Off by default.",
                    "default": False,
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "env_example",
        "description": (
            "Generate .env.example content: every variable the code reads plus "
            "everything already configured, with empty values (or existing comments). "
            "Returns the file content as text - write it yourself, or pass "
            "write=true to save it. Useful when scaffolding a project or onboarding."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": PROJECT_PATH,
                "write": {
                    "type": "boolean",
                    "description": "Save to .env.example instead of only returning it.",
                    "default": False,
                },
                "force": {
                    "type": "boolean",
                    "description": "Overwrite an existing .env.example (only with write=true).",
                    "default": False,
                },
            },
            "additionalProperties": False,
        },
    },
]


class ToolError(Exception):
    """Raised for expected tool failures; reported as an MCP error result."""


def _resolve(path: Optional[str]) -> Path:
    target = Path(path).expanduser() if path else Path.cwd()
    if not target.is_dir():
        raise ToolError(f"not a directory: {target}")
    return target


def _analysis(project_path: Optional[str], ignore=()):
    root = _resolve(project_path)
    return analyze(scan(root), ignore=ignore)


def call_tool(name: str, args: Dict[str, Any]) -> str:
    """Dispatch a tool call and return text content."""
    if name == "env_check":
        analysis = _analysis(args.get("project_path"))
        payload = json.loads(to_json(analysis))
        payload["fixable"] = bool(plan_fixes(analysis))
        if args.get("strict"):
            # In strict mode an unused key is also a failure for the agent.
            payload["ok"] = analysis.ok and not analysis.unused
            payload["strict"] = True
            payload["issues"] = len(analysis.missing) + len(analysis.unused)
        return json.dumps(payload, indent=2, ensure_ascii=False)

    if name == "env_fix":
        root = _resolve(args.get("project_path"))
        analysis = analyze(scan(root))
        fixes = plan_fixes(analysis, include_unused=bool(args.get("include_unused")))
        if not fixes:
            return json.dumps(
                {"status": "clean", "file": str(root / ".env"), "changed": []},
                indent=2,
            )
        result = apply_fixes(
            analysis, root / ".env", fixes, dry_run=not bool(args.get("apply"))
        )
        result["plan"] = plan_as_text(fixes)
        return json.dumps(result, indent=2, ensure_ascii=False)

    if name == "env_example":
        analysis = _analysis(args.get("project_path"))
        content = build_example(analysis)
        if args.get("write"):
            root = _resolve(args.get("project_path"))
            out = root / ".env.example"
            if out.exists() and not args.get("force"):
                raise ToolError(
                    f"{out.name} already exists; pass force=true to overwrite it"
                )
            out.write_text(content, encoding="utf-8")
            return json.dumps(
                {"written": str(out), "bytes": len(content)}, indent=2
            )
        return content

    raise ToolError(f"unknown tool: {name}")


def handle(message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Handle one JSON-RPC message. Returns None for notifications."""
    method = message.get("method", "")
    msg_id = message.get("id")
    params = message.get("params") or {}

    if method.startswith("notifications/"):
        return None

    if method == "initialize":
        return _ok(
            msg_id,
            {
                "protocolVersion": params.get("protocolVersion", PROTOCOL_VERSION),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": __version__},
                "instructions": (
                    "envdoc audits environment variables. Call env_check before "
                    "running or debugging an app, env_fix to repair .env, and "
                    "env_example to scaffold .env.example."
                ),
            },
        )

    if method == "ping":
        return _ok(msg_id, {})

    if method == "tools/list":
        return _ok(msg_id, {"tools": TOOLS})

    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        try:
            text = call_tool(name, args)
            return _ok(msg_id, {"content": [{"type": "text", "text": text}], "isError": False})
        except ToolError as exc:
            return _ok(
                msg_id,
                {"content": [{"type": "text", "text": str(exc)}], "isError": True},
            )
        except Exception as exc:  # pragma: no cover - defensive
            return _ok(
                msg_id,
                {
                    "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                    "isError": True,
                },
            )

    if msg_id is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"method not found: {method}"},
    }


def _ok(msg_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def serve(stream_in=None, stream_out=None) -> int:
    """Read newline-delimited JSON-RPC from stdin, write replies to stdout."""
    stream_in = stream_in or sys.stdin
    stream_out = stream_out or sys.stdout

    for raw in stream_in:
        line = raw.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle(message)
        if response is None:
            continue
        stream_out.write(json.dumps(response, ensure_ascii=False) + "\n")
        stream_out.flush()
    return 0
