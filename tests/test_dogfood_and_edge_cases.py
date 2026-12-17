"""Self-dogfooding verification and edge-case tests for honestdiff."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from honestdiff.cli import main
from honestdiff.diff_parser import DiffBundle, FilePatch
from honestdiff.engine import evaluate_bundle
from tests.test_rules_python import _bundle_from_pair


def test_self_dogfood_all_honestdiff_source_files_score_100_a_plus() -> None:
    """Every module in `src/honestdiff/` must pass all honestdiff rules with 100/100 (A+)."""
    repo_root = Path(__file__).resolve().parent.parent
    src_dir = repo_root / "src" / "honestdiff"
    patches: list[FilePatch] = []

    for py_file in sorted(src_dir.rglob("*.py")):
        rel = py_file.relative_to(repo_root).as_posix()
        content = py_file.read_text(encoding="utf-8")
        patches.append(
            FilePatch(
                old_path=None,
                new_path=rel,
                status="added",
                before_source="",
                after_source=content,
            )
        )

    assert len(patches) >= 9
    bundle = DiffBundle(
        source_label="self-dogfood: src/honestdiff",
        patches=patches,
        workspace_root=repo_root,
    )
    report = evaluate_bundle(bundle)
    assert report.findings == []
    assert report.score == 100
    assert report.grade == "A+"


def test_unittest_testcase_vacuous_and_reduced_assertions() -> None:
    before = (
        "import unittest\n\n"
        "class TestLedger(unittest.TestCase):\n"
        "    def test_balance(self) -> None:\n"
        "        bal = compute_balance()\n"
        "        self.assertEqual(bal, 500)\n"
        "        self.assertTrue(bal > 0)\n"
    )
    after = (
        "import unittest\n\n"
        "class TestLedger(unittest.TestCase):\n"
        "    def test_balance(self) -> None:\n"
        "        bal = compute_balance()\n"
        "        self.assertEqual(bal, bal)\n"
    )
    report = evaluate_bundle(_bundle_from_pair("tests/test_ledger.py", before, after))
    rule_ids = {f.rule_id for f in report.findings}
    assert "HD001" in rule_ids
    assert "HD003" in rule_ids


def test_gutted_implementation_and_removed_reraise_regression() -> None:
    before = (
        "def verify_signature(payload: bytes, sig: str) -> bool:\n"
        "    try:\n"
        "        digest = compute_hmac(payload)\n"
        "        if not digest:\n"
        "            raise ValueError('empty digest')\n"
        "        return digest == sig\n"
        "    except KeyError:\n"
        "        raise\n"
    )
    after_no_reraise = (
        "def verify_signature(payload: bytes, sig: str) -> bool:\n"
        "    try:\n"
        "        digest = compute_hmac(payload)\n"
        "        return digest == sig\n"
        "    except KeyError:\n"
        "        pass\n"
    )
    rep_swallow = evaluate_bundle(
        _bundle_from_pair("src/crypto.py", before, after_no_reraise)
    )
    assert any(f.rule_id == "HD004" for f in rep_swallow.findings)

    after_gutted = (
        "def verify_signature(payload: bytes, sig: str) -> None:\n"
        "    return None\n"
    )
    rep_gutted = evaluate_bundle(
        _bundle_from_pair("src/crypto.py", before, after_gutted)
    )
    assert any(f.rule_id == "HD005" for f in rep_gutted.findings)


def test_cli_stdin_patch_and_ignore_rule_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stdin_diff = (
        "--- /dev/null\n"
        "+++ b/tests/test_quick.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+def test_quick() -> None:\n"
        "+    assert True\n"
    )
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin_diff))
    rc_fail = main(["check", "--patch", "-", "--fail-on", "critical", "--no-color"])
    assert rc_fail == 1
    assert "HD003" in capsys.readouterr().out

    monkeypatch.setattr("sys.stdin", io.StringIO(stdin_diff))
    rc_ignored = main(
        [
            "check",
            "--patch",
            "-",
            "--ignore-rule",
            "HD003",
            "--fail-on",
            "low",
            "--no-color",
        ]
    )
    assert rc_ignored == 0


def test_cli_non_git_directory_returns_exit_code_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    plain_dir = tmp_path / "not_a_repo"
    plain_dir.mkdir()
    rc = main(["check", str(plain_dir)])
    assert rc == 2
    assert "not inside a git repository" in capsys.readouterr().err
