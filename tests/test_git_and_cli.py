"""End-to-end git repository, configuration, reporter, and CLI integration tests."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from honestdiff.cli import main


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_sample_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "sample_repo"
    (repo / "src" / "calc").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)

    (repo / "src" / "calc" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "src" / "calc" / "core.py").write_text(
        "def divide(num: int, den: int) -> float:\n"
        "    if den == 0:\n"
        "        raise ZeroDivisionError('zero denominator')\n"
        "    return num / den\n",
        encoding="utf-8",
    )
    (repo / "src" / "calc" / "report.py").write_text(
        "from calc.core import divide\n\n"
        "def ratio_label(a: int, b: int) -> str:\n"
        "    return f'{divide(a, b):.2f}'\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_core.py").write_text(
        "import pytest\n"
        "from calc.core import divide\n\n"
        "def test_divide_by_zero() -> None:\n"
        "    with pytest.raises(ZeroDivisionError):\n"
        "        divide(10, 0)\n"
        "    assert divide(10, 2) == 5.0\n",
        encoding="utf-8",
    )

    _git(repo, "init")
    _git(repo, "checkout", "-b", "main")
    _git(repo, "config", "user.name", "ci-bot")
    _git(repo, "config", "user.email", "100000+ci-bot@users.noreply.github.com")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial clean baseline")
    return repo


def test_cli_demo_supports_all_output_formats_and_badge(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # 1. Terminal output
    rc_term = main(["demo", "--no-color"])
    assert rc_term == 0
    term_out = capsys.readouterr().out
    assert "Honesty & Review Safety Score:" in term_out
    assert "Blast Radius" in term_out
    assert "HD002" in term_out

    # 2. JSON + SVG badge output
    json_file = tmp_path / "demo.json"
    badge_file = tmp_path / "badge.svg"
    rc_json = main(
        [
            "demo",
            "--format",
            "json",
            "--output",
            str(json_file),
            "--badge",
            str(badge_file),
            "--fail-on",
            "critical",
        ]
    )
    assert rc_json == 1  # Demo contains CRITICAL findings
    payload = json.loads(json_file.read_text(encoding="utf-8"))
    assert payload["schema_version"] == "1.0.0"
    assert len(payload["findings"]) >= 6
    assert "<svg" in badge_file.read_text(encoding="utf-8")

    # 3. Markdown PR comment output
    md_file = tmp_path / "pr_comment.md"
    assert main(["demo", "--format", "markdown", "--output", str(md_file)]) == 0
    md_text = md_file.read_text(encoding="utf-8")
    assert "## 🚨 `honestdiff`" in md_text
    assert "Downstream Blast Radius" in md_text

    # 4. OASIS SARIF 2.1.0 output
    sarif_file = tmp_path / "honestdiff.sarif"
    assert main(["demo", "--format", "sarif", "--output", str(sarif_file)]) == 0
    sarif_doc = json.loads(sarif_file.read_text(encoding="utf-8"))
    assert sarif_doc["version"] == "2.1.0"
    assert len(sarif_doc["runs"][0]["tool"]["driver"]["rules"]) == 8
    assert len(sarif_doc["runs"][0]["results"]) >= 6


def test_live_git_staged_working_tree_and_clean_head_fallback(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path)

    # Dishonest working-tree edit: swallow ZeroDivisionError and delete pytest.raises
    (repo / "src" / "calc" / "core.py").write_text(
        "def divide(num: int, den: int) -> float:\n"
        "    try:\n"
        "        return num / den\n"
        "    except Exception:\n"
        "        return 0.0\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_core.py").write_text(
        "from calc.core import divide\n\n"
        "def test_divide_by_zero() -> None:\n"
        "    assert True\n",
        encoding="utf-8",
    )

    # Default `honestdiff check <repo>` detects working-tree cheats and returns exit code 1
    out_json = tmp_path / "wt.json"
    rc_wt = main([str(repo), "--format", "json", "--output", str(out_json)])
    assert rc_wt == 1
    wt_data = json.loads(out_json.read_text(encoding="utf-8"))
    wt_rules = {f["rule_id"] for f in wt_data["findings"]}
    assert {"HD001", "HD003", "HD004"} <= wt_rules
    assert any(b["dependent_file"] == "src/calc/report.py" for b in wt_data["blast_radius"])

    # Stage files and test `--staged`
    _git(repo, "add", ".")
    staged_json = tmp_path / "staged.json"
    assert (
        main(["check", str(repo), "--staged", "--format", "json", "--output", str(staged_json)])
        == 1
    )
    assert json.loads(staged_json.read_text(encoding="utf-8"))["source"] == "git diff --staged"

    # Commit the dishonest change: working tree is now clean, so default `honestdiff` audits HEAD~1..HEAD!
    _git(repo, "commit", "-m", "agent fix attempt")
    head_json = tmp_path / "head.json"
    assert main(["check", str(repo), "--format", "json", "--output", str(head_json)]) == 1
    head_data = json.loads(head_json.read_text(encoding="utf-8"))
    assert head_data["source"] == "git diff HEAD~1..HEAD"
    assert len(head_data["findings"]) >= 3


def test_live_git_base_branch_and_patch_file_hydration(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path)
    _git(repo, "checkout", "-b", "feature/agent-pr")

    (repo / "tests" / "test_core.py").write_text(
        "import pytest\n"
        "from calc.core import divide\n\n"
        "@pytest.mark.skip(reason='skip failing zero test')\n"
        "def test_divide_by_zero() -> None:\n"
        "    with pytest.raises(ZeroDivisionError):\n"
        "        divide(10, 0)\n"
        "    assert divide(10, 2) == 5.0\n",
        encoding="utf-8",
    )
    _git(repo, "commit", "-am", "skip test")

    # Verify `--base main`
    base_json = tmp_path / "base.json"
    assert (
        main(["check", str(repo), "--base", "main", "--format", "json", "--output", str(base_json)])
        == 1
    )
    base_data = json.loads(base_json.read_text(encoding="utf-8"))
    assert any(f["rule_id"] == "HD002" for f in base_data["findings"])

    # Export `git diff main..HEAD` to a standalone `.patch` file and verify `--patch` hydration
    diff_proc = subprocess.run(
        ["git", "-C", str(repo), "diff", "main..HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    patch_path = tmp_path / "exported.patch"
    patch_path.write_text(diff_proc.stdout, encoding="utf-8")

    patch_json = tmp_path / "patch.json"
    assert (
        main(
            [
                "check",
                str(repo),
                "--patch",
                str(patch_path),
                "--format",
                "json",
                "--output",
                str(patch_json),
            ]
        )
        == 1
    )
    patch_data = json.loads(patch_json.read_text(encoding="utf-8"))
    assert any(f["rule_id"] == "HD002" for f in patch_data["findings"])


def test_pyproject_config_ignore_rules_and_exclude_globs(tmp_path: Path) -> None:
    repo = _init_sample_repo(tmp_path)
    (repo / "pyproject.toml").write_text(
        '[tool.honestdiff]\n'
        'fail_on = "critical"\n'
        'ignore_rules = ["HD005"]\n'
        'exclude = ["tests/legacy/**"]\n',
        encoding="utf-8",
    )
    (repo / "src" / "calc" / "stub.py").write_text(
        "def future_hook() -> None:\n    pass\n",
        encoding="utf-8",
    )
    (repo / "tests" / "legacy").mkdir(parents=True)
    (repo / "tests" / "legacy" / "test_old.py").write_text(
        "def test_old() -> None:\n    assert True\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")

    cfg_json = tmp_path / "cfg.json"
    rc = main(["check", str(repo), "--staged", "--format", "json", "--output", str(cfg_json)])
    assert rc == 0
    data = json.loads(cfg_json.read_text(encoding="utf-8"))
    assert data["findings"] == []
    assert data["scorecard"]["score"] == 100
