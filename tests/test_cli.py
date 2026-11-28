"""CLI behaviour: exit codes, default command, JSON output."""

import json

import pytest

from envdoc.cli import main


def make_project(tmp_path):
    (tmp_path / "app.py").write_text(
        "import os\ndb = os.environ['DATABASE_URL']\n", encoding="utf-8"
    )
    (tmp_path / ".env").write_text("UNUSED_ONE=1\n", encoding="utf-8")
    return tmp_path


def test_check_fails_on_missing(tmp_path, capsys):
    make_project(tmp_path)
    assert main(["check", str(tmp_path), "--no-color"]) == 1
    out = capsys.readouterr().out
    assert "MISSING" in out
    assert "DATABASE_URL" in out


def test_default_command_is_check(tmp_path, capsys):
    make_project(tmp_path)
    assert main([str(tmp_path), "--no-color"]) == 1
    assert "MISSING" in capsys.readouterr().out


def test_clean_project_exits_zero(tmp_path, capsys):
    (tmp_path / "app.py").write_text(
        "import os\nx = os.environ['DATABASE_URL']\n", encoding="utf-8"
    )
    (tmp_path / ".env").write_text("DATABASE_URL=postgres://x\n", encoding="utf-8")
    assert main(["check", str(tmp_path), "--no-color"]) == 0
    assert "all clear" in capsys.readouterr().out


def test_strict_fails_on_unused(tmp_path):
    (tmp_path / "app.py").write_text(
        "import os\nx = os.environ['DATABASE_URL']\n", encoding="utf-8"
    )
    (tmp_path / ".env").write_text(
        "DATABASE_URL=postgres://x\nUNUSED_ONE=1\n", encoding="utf-8"
    )
    assert main(["check", str(tmp_path), "--no-color"]) == 0
    assert main(["check", str(tmp_path), "--no-color", "--strict"]) == 1


def test_json_output(tmp_path, capsys):
    make_project(tmp_path)
    assert main(["check", str(tmp_path), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["missing"][0]["name"] == "DATABASE_URL"
    assert data["unused"][0]["name"] == "UNUSED_ONE"


def test_list_command(tmp_path, capsys):
    make_project(tmp_path)
    assert main(["list", str(tmp_path)]) == 0
    assert capsys.readouterr().out.split() == ["DATABASE_URL"]


def test_list_missing(tmp_path, capsys):
    make_project(tmp_path)
    main(["list", str(tmp_path), "--missing"])
    assert capsys.readouterr().out.strip() == "DATABASE_URL"


def test_example_command(tmp_path, capsys):
    make_project(tmp_path)
    assert main(["example", str(tmp_path)]) == 0
    content = (tmp_path / ".env.example").read_text(encoding="utf-8")
    assert "DATABASE_URL=" in content
    assert "example" in capsys.readouterr().out


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "envdoc 0.2.0" in capsys.readouterr().out


def test_help_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    assert "mcp" in capsys.readouterr().out


def test_bad_path_exits_two(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["check", "definitely-not-a-real-dir-xyz"])
    assert exc.value.code == 2
