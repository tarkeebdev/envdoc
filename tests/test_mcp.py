"""MCP server: protocol handling and tool dispatch."""

import io
import json

import pytest

from envdoc.mcp import TOOLS, call_tool, handle, serve


def rpc(method, params=None, msg_id=1):
    return {"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}}


def project(tmp_path):
    (tmp_path / "app.py").write_text(
        "import os\nurl = os.environ['DATABASE_URL']\nkey = os.getenv('API_KEY')\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text("DATABASE_URL=postgres://x\nAPI_KEYS=typo\n", encoding="utf-8")
    return tmp_path


def test_initialize_handshake():
    res = handle(rpc("initialize", {"protocolVersion": "2025-06-18"}))
    assert res["result"]["serverInfo"]["name"] == "envdoc"
    assert "tools" in res["result"]["capabilities"]


def test_initialized_notification_returns_none():
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_tools_list():
    res = handle(rpc("tools/list", msg_id=2))
    names = [t["name"] for t in res["result"]["tools"]]
    assert names == ["env_check", "env_fix", "env_example"]
    for tool in TOOLS:
        assert tool["description"]
        assert "project_path" in tool["inputSchema"]["properties"]


def test_env_check_strict_counts_unused(tmp_path):
    (tmp_path / "app.py").write_text("import os\nos.environ['A']\n", encoding="utf-8")
    (tmp_path / ".env").write_text("A=1\nB=2\n", encoding="utf-8")

    args = {"project_path": str(tmp_path)}
    res = handle(rpc("tools/call", {"name": "env_check", "arguments": args}))
    data = json.loads(res["result"]["content"][0]["text"])
    assert data["ok"] is True  # non-strict: unused is only a warning

    res = handle(
        rpc("tools/call", {"name": "env_check", "arguments": dict(args, strict=True)})
    )
    data = json.loads(res["result"]["content"][0]["text"])
    assert data["ok"] is False
    assert data["strict"] is True
    assert data["issues"] == 1


def test_unknown_method_is_error():
    res = handle(rpc("nope/nothing", msg_id=9))
    assert res["error"]["code"] == -32601


def test_env_check_reports_typo(tmp_path):
    project(tmp_path)
    res = handle(rpc("tools/call", {"name": "env_check", "arguments": {"project_path": str(tmp_path)}}))
    assert res["result"]["isError"] is False
    data = json.loads(res["result"]["content"][0]["text"])
    assert data["ok"] is False
    assert data["missing"][0]["name"] == "API_KEY"
    assert data["missing"][0]["suggestion"] == "API_KEYS"
    assert data["fixable"] is True
    assert data["missing"][0]["locations"] == ["app.py:3"]


def test_env_fix_dry_run_then_apply(tmp_path):
    p = project(tmp_path)
    env = p / ".env"
    original = env.read_text(encoding="utf-8")

    res = handle(rpc("tools/call", {"name": "env_fix", "arguments": {"project_path": str(p)}}))
    out = json.loads(res["result"]["content"][0]["text"])
    assert out["dry_run"] is True
    assert out["written"] is False
    assert out["patch"].startswith("--- a/.env")
    assert env.read_text(encoding="utf-8") == original

    res = handle(
        rpc("tools/call", {"name": "env_fix", "arguments": {"project_path": str(p), "apply": True}})
    )
    out = json.loads(res["result"]["content"][0]["text"])
    assert out["written"] is True
    assert "API_KEY=typo" in env.read_text(encoding="utf-8")


def test_env_fix_clean_project(tmp_path):
    (tmp_path / "app.py").write_text("import os\nos.environ['A']\n", encoding="utf-8")
    (tmp_path / ".env").write_text("A=1\n", encoding="utf-8")
    res = handle(rpc("tools/call", {"name": "env_fix", "arguments": {"project_path": str(tmp_path)}}))
    out = json.loads(res["result"]["content"][0]["text"])
    assert out["status"] == "clean"


def test_env_example_returns_text(tmp_path):
    project(tmp_path)
    res = handle(
        rpc("tools/call", {"name": "env_example", "arguments": {"project_path": str(tmp_path)}})
    )
    assert res["result"]["isError"] is False
    text = res["result"]["content"][0]["text"]
    assert "DATABASE_URL=" in text
    assert "postgres://x" not in text  # no secrets leaked


def test_env_example_write_needs_force(tmp_path):
    project(tmp_path)
    out = tmp_path / ".env.example"
    out.write_text("keep me\n", encoding="utf-8")

    res = handle(
        rpc("tools/call", {"name": "env_example", "arguments": {"project_path": str(tmp_path), "write": True}})
    )
    assert res["result"]["isError"] is True
    assert out.read_text(encoding="utf-8") == "keep me\n"

    res = handle(
        rpc(
            "tools/call",
            {"name": "env_example", "arguments": {"project_path": str(tmp_path), "write": True, "force": True}},
        )
    )
    assert res["result"]["isError"] is False
    assert "DATABASE_URL=" in out.read_text(encoding="utf-8")


def test_bad_tool_is_error_result_not_exception():
    res = handle(rpc("tools/call", {"name": "does_not_exist", "arguments": {}}))
    assert res["result"]["isError"] is True
    assert "unknown tool" in res["result"]["content"][0]["text"]


def test_nonexistent_path_is_tool_error():
    res = handle(
        rpc("tools/call", {"name": "env_check", "arguments": {"project_path": "no/such/dir"}})
    )
    assert res["result"]["isError"] is True
    assert "not a directory" in res["result"]["content"][0]["text"]


def test_serve_roundtrip(tmp_path):
    project(tmp_path)
    stdin = io.StringIO(
        json.dumps(rpc("initialize", msg_id=1)) + "\n"
        + json.dumps(rpc("tools/list", msg_id=2)) + "\n"
        + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
    )
    stdout = io.StringIO()
    assert serve(stdin, stdout) == 0
    lines = [json.loads(l) for l in stdout.getvalue().splitlines()]
    assert [l["id"] for l in lines] == [1, 2]
    assert lines[0]["result"]["serverInfo"]["name"] == "envdoc"
    assert len(lines[1]["result"]["tools"]) == 3


def test_serve_ignores_bad_json():
    stdin = io.StringIO("not json\n")
    stdout = io.StringIO()
    assert serve(stdin, stdout) == 0
    assert stdout.getvalue() == ""
