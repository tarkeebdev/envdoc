"""End-to-end checks on synthetic projects."""

from pathlib import Path

from envdoc.checks import analyze
from envdoc.envfile import parse_env_file
from envdoc.example import write_example
from envdoc.scanner import scan


def make_project(tmp_path: Path) -> Path:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text(
        "import os\n"
        "url = os.environ['DATABASE_URL']\n"
        "key = os.getenv('API_KEY')\n"
        "token = os.getenv('TOKEN', 'dev')\n"
        "secret = os.environ['SECRET_KEY']  # typo target\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text(
        "# Primary config\n"
        "DATABASE_URL=postgres://localhost/db\n"
        "API_KEYS=wrong-spelling\n"
        "OLD_TOKEN=abc\n"
        "SOMETHING_ELSE=1  # envdoc:ignore\n",
        encoding="utf-8",
    )
    return tmp_path


def test_parse_env_file(tmp_path):
    path = tmp_path / ".env"
    path.write_text(
        "# comment\n"
        "export FOO=bar\n"
        'QUOTED="has spaces # not a comment"\n'
        "INLINE=value # trailing comment\n"
        "not a kv line\n",
        encoding="utf-8",
    )
    entries = parse_env_file(path)
    by_key = {e.key: e for e in entries}
    assert by_key["FOO"].value == "bar"
    assert by_key["QUOTED"].value == "has spaces # not a comment"
    assert by_key["QUOTED"].quoted is True
    assert by_key["INLINE"].value == "value"
    assert by_key["INLINE"].comment == "trailing comment"
    assert by_key["FOO"].comment == "comment"
    assert "notakvline" not in by_key


def test_missing_and_typo_detection(tmp_path):
    project = make_project(tmp_path)
    analysis = analyze(scan(project))

    missing = {f.name: f for f in analysis.missing}
    assert "DATABASE_URL" not in missing
    assert "API_KEY" in missing
    assert "SECRET_KEY" in missing

    # API_KEY is almost certainly a typo for API_KEYS in .env
    assert missing["API_KEY"].suggestion == "API_KEYS"

    unused = {f.name: f for f in analysis.unused}
    assert "API_KEYS" in unused
    assert unused["API_KEYS"].suggestion == "API_KEY"
    assert "SOMETHING_ELSE" not in unused  # envdoc:ignore marker
    assert "OLD_TOKEN" in unused


def test_defaulted_var_is_not_blocking(tmp_path):
    project = make_project(tmp_path)
    analysis = analyze(scan(project))
    blocking = {f.name for f in analysis.blocking}
    assert "TOKEN" not in blocking  # os.getenv('TOKEN', 'dev')
    assert "SECRET_KEY" in blocking


def test_skip_code_provided_vars(tmp_path):
    (tmp_path / "s.py").write_text('os.environ["LOAD_TEST"] = "1"\n', encoding="utf-8")
    (tmp_path / ".env").write_text("OTHER=1\n", encoding="utf-8")
    analysis = analyze(scan(tmp_path))
    assert analysis.missing == []
    assert "LOAD_TEST" in analysis.provided


def test_example_generation(tmp_path):
    project = make_project(tmp_path)
    analysis = analyze(scan(project))
    out = project / ".env.example"
    stats = write_example(analysis, out)
    content = out.read_text(encoding="utf-8")
    assert "DATABASE_URL=" in content
    assert "API_KEY=" in content
    assert "POSTGRES" not in content  # no real values leaked
    assert stats["total"] >= 4

    # merging appends only what is missing
    out.write_text("DATABASE_URL=\n", encoding="utf-8")
    write_example(analysis, out)
    merged = out.read_text(encoding="utf-8")
    assert merged.startswith("DATABASE_URL=")
    assert "API_KEY=" in merged


def test_gitignore_respected(tmp_path):
    (tmp_path / ".gitignore").write_text("ignored/\n*.log\n", encoding="utf-8")
    (tmp_path / "ignored").mkdir()
    (tmp_path / "ignored" / "x.py").write_text(
        'os.environ["IGNORED_VAR"]\n', encoding="utf-8"
    )
    (tmp_path / "debug.log").write_text('os.environ["LOG_VAR"]\n', encoding="utf-8")
    (tmp_path / "app.py").write_text('os.environ["KEEP_VAR"]\n', encoding="utf-8")
    analysis = analyze(scan(tmp_path))
    assert {f.name for f in analysis.missing} == {"KEEP_VAR"}


def test_ignore_flag(tmp_path):
    project = make_project(tmp_path)
    analysis = analyze(scan(project), ignore=["SECRET_KEY"])
    assert "SECRET_KEY" not in {f.name for f in analysis.missing}


def test_json_shape(tmp_path):
    import json

    from envdoc.report import to_json

    project = make_project(tmp_path)
    data = json.loads(to_json(analyze(scan(project))))
    assert data["ok"] is False
    assert data["env_file"] == ".env"
    assert isinstance(data["missing"], list) and data["missing"]
    assert data["missing"][0]["locations"][0].startswith("app/")
