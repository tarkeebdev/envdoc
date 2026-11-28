"""Pattern extraction across supported languages."""

import pytest

from envdoc.patterns import CODE_RULES, SHELL_RULES


def extract(code, shellish=False):
    import re

    from envdoc.scanner import _extract

    return {ref.name for ref in _extract(code, "sample", shellish)}


@pytest.mark.parametrize(
    "code,expected",
    [
        ('os.environ["DATABASE_URL"]', "DATABASE_URL"),
        ("os.environ['API_KEY']", "API_KEY"),
        ('url = os.environ.get("REDIS_URL")', "REDIS_URL"),
        ('timeout = os.getenv("TIMEOUT", "10")', "TIMEOUT"),
        ('System.getenv("JAVA_OPTS")', "JAVA_OPTS"),
        ('os.Getenv("GOPATH")', "GOPATH"),
        ('const x = process.env.SECRET_TOKEN', "SECRET_TOKEN"),
        ('const y = process.env["SECRET_TOKEN"]', "SECRET_TOKEN"),
        ("const z = process.env['SECRET_TOKEN']", "SECRET_TOKEN"),
        ('value = Deno.env.get("DENO_KEY")', "DENO_KEY"),
        ('key = ENV["RAILS_MASTER_KEY"]', "RAILS_MASTER_KEY"),
        ('key = ENV.fetch("RAILS_MASTER_KEY", nil)', "RAILS_MASTER_KEY"),
        ('$dsn = $_ENV["DB_DSN"];', "DB_DSN"),
        ('const s = env!("STATIC_DIR");', "STATIC_DIR"),
        ('mode = import.meta.env.MODE', "MODE"),
    ],
)
def test_single_reference(code, expected):
    assert expected in extract(code)


def test_defaults_are_flagged():
    from envdoc.scanner import _extract

    refs = {r.name: r for r in _extract('x = os.getenv("TIMEOUT", "10")', "a.py", False)}
    assert refs["TIMEOUT"].has_default is True

    refs = {r.name: r for r in _extract('x = os.environ["TIMEOUT"]', "a.py", False)}
    assert refs["TIMEOUT"].has_default is False


def test_assignment_is_provided():
    from envdoc.scanner import _extract

    refs = {r.name: r for r in _extract('os.environ["LOAD_TEST"] = "1"', "a.py", False)}
    assert refs["LOAD_TEST"].provided is True


def test_non_assignment_not_provided():
    from envdoc.scanner import _extract

    refs = {r.name: r for r in _extract('if os.environ["LOAD_TEST"] == "1": pass', "a.py", False)}
    assert refs["LOAD_TEST"].provided is False


def test_os_noise_is_skipped():
    code = 'os.environ["PATH"]; os.environ["HOME"]; os.environ["LC_ALL"]'
    assert extract(code) == set()


def test_shell_interpolation_only_in_shellish_files():
    code = "docker run -e ${DATABASE_URL} -e $PORT"
    assert "DATABASE_URL" in extract(code, shellish=True)
    assert extract(code, shellish=False) == set()


def test_shell_digit_vars_ignored():
    assert extract("echo $1 $2", shellish=True) == set()


def test_multiple_references_same_line():
    from envdoc.scanner import _extract

    refs = _extract('os.environ["A"], os.environ["B"]', "a.py", False)
    assert {r.name for r in refs} == {"A", "B"}


def test_line_numbers():
    from envdoc.scanner import _extract

    code = "line one\nline two = os.environ['SECOND']\n"
    refs = _extract(code, "a.py", False)
    assert refs[0].line == 2


def test_rule_groups_are_consistent():
    for rule in CODE_RULES + SHELL_RULES:
        match = rule.regex.search("VARNAME")
        if match:
            assert match.group(1) is not None


def test_literal_defaults_are_captured():
    from envdoc.scanner import _extract

    refs = {r.name: r for r in _extract('x = os.getenv("RETRIES", "3")', "a.py", False)}
    assert refs["RETRIES"].default == "3"

    refs = {r.name: r for r in _extract("x = process.env.HOST", "a.ts", False)}
    assert refs["HOST"].default is None
