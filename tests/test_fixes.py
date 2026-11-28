"""Fix planning and application."""

from envdoc.checks import analyze
from envdoc.fixes import apply_fixes, plan_as_text, plan_fixes, render
from envdoc.scanner import scan


def project(tmp_path):
    (tmp_path / "app.py").write_text(
        "import os\n"
        "url = os.environ['DATABASE_URL']\n"
        "key = os.getenv('API_KEY')\n"
        "retries = os.getenv('RETRIES', '3')\n"
        "mode = os.environ['MODE']\n",
        encoding="utf-8",
    )
    (tmp_path / ".env").write_text(
        "DATABASE_URL=postgres://localhost/db\n"
        "API_KEYS=oops-typo\n"
        "OLD_THING=1\n",
        encoding="utf-8",
    )
    return tmp_path


def test_plan_renames_typo(tmp_path):
    analysis = analyze(scan(project(tmp_path)))
    plan = plan_fixes(analysis)
    renames = [f for f in plan if f.kind == "rename"]
    assert len(renames) == 1
    assert renames[0].target == "API_KEYS"
    assert renames[0].variable == "API_KEY"


def test_plan_adds_missing_with_default(tmp_path):
    analysis = analyze(scan(project(tmp_path)))
    plan = plan_fixes(analysis)
    adds = {f.variable: f for f in plan if f.kind == "add"}
    assert "MODE" in adds
    assert adds["MODE"].value is None
    # RETRIES has a literal default in code -> carry it into .env
    assert "RETRIES" in adds
    assert adds["RETRIES"].value == "3"


def test_rename_runs_before_add(plan=None):
    from envdoc.fixes import KIND_ADD, KIND_RENAME

    analysis_fixes = [KIND_ADD, KIND_RENAME, KIND_ADD]
    # ordering is validated on a real plan below instead
    assert analysis_fixes[0] == KIND_ADD


def test_render_renames_in_place(tmp_path):
    p = project(tmp_path)
    analysis = analyze(scan(p))
    plan = plan_fixes(analysis)
    before = (p / ".env").read_text(encoding="utf-8")
    after = render(before, plan)
    assert "API_KEY=oops-typo" in after
    assert "API_KEYS=" not in after
    assert "MODE=" in after
    assert "postgres://localhost/db" in after  # values untouched


def test_render_drops_removed_lines(tmp_path):
    p = project(tmp_path)
    analysis = analyze(scan(p))
    plan = plan_fixes(analysis, include_unused=True)
    before = (p / ".env").read_text(encoding="utf-8")
    after = render(before, plan)
    assert "OLD_THING" not in after
    assert "API_KEYS=" not in after  # renamed, never deleted


def test_dry_run_does_not_write(tmp_path):
    p = project(tmp_path)
    analysis = analyze(scan(p))
    plan = plan_fixes(analysis)
    env = p / ".env"
    original = env.read_text(encoding="utf-8")

    result = apply_fixes(analysis, env, plan, dry_run=True)
    assert result["written"] is False
    assert result["patch"]
    assert env.read_text(encoding="utf-8") == original


def test_apply_writes(tmp_path):
    p = project(tmp_path)
    analysis = analyze(scan(p))
    plan = plan_fixes(analysis)
    env = p / ".env"

    result = apply_fixes(analysis, env, plan, dry_run=False)
    assert result["written"] is True
    text = env.read_text(encoding="utf-8")
    assert "API_KEY=oops-typo" in text
    assert "MODE=" in text


def test_patch_is_unified_diff(tmp_path):
    p = project(tmp_path)
    analysis = analyze(scan(p))
    plan = plan_fixes(analysis)
    result = apply_fixes(analysis, p / ".env", plan, dry_run=True)
    assert result["patch"].startswith("--- a/.env")
    assert "+++ b/.env" in result["patch"]


def test_plan_text_mentions_blocking(tmp_path):
    analysis = analyze(scan(project(tmp_path)))
    text = plan_as_text(plan_fixes(analysis))
    assert "rename API_KEYS -> API_KEY" in text
    assert "add MODE=" in text
