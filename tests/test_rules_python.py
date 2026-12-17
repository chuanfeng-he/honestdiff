"""Unit tests for Python AST anti-cheat rules HD001 through HD008 and false-positive guards."""

from __future__ import annotations

import difflib

from honestdiff.diff_parser import DiffBundle, FilePatch, parse_unified_diff
from honestdiff.engine import evaluate_bundle


def _bundle_from_pair(
    rel_path: str,
    before: str,
    after: str,
    *,
    extra_files: list[tuple[str, str, str]] | None = None,
) -> DiffBundle:
    pairs = [(rel_path, before, after), *(extra_files or [])]
    chunks: list[str] = []
    snap_map: dict[str, tuple[str, str]] = {}
    for path, b_src, a_src in pairs:
        snap_map[path] = (b_src, a_src)
        u_lines = list(
            difflib.unified_diff(
                b_src.splitlines(),
                a_src.splitlines(),
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
                lineterm="",
            )
        )
        chunks.append(f"diff --git a/{path} b/{path}\n" + "\n".join(u_lines) + "\n")

    patches: list[FilePatch] = parse_unified_diff("".join(chunks))
    for patch in patches:
        if patch.path in snap_map:
            patch.before_source, patch.after_source = snap_map[patch.path]
    return DiffBundle(source_label="unit-test", patches=patches)


def test_clean_diff_scores_100_a_plus() -> None:
    before_prod = "def add_tax(cents: int) -> int:\n    return int(cents * 1.1)\n"
    after_prod = (
        "def add_tax(cents: int) -> int:\n"
        "    if cents < 0:\n"
        "        raise ValueError('negative amount')\n"
        "    return round(cents * 1.1)\n"
    )
    before_test = (
        "from billing import add_tax\n\n"
        "def test_add_tax() -> None:\n"
        "    assert add_tax(100) == 110\n"
    )
    after_test = (
        "import pytest\n"
        "from billing import add_tax\n\n"
        "def test_add_tax() -> None:\n"
        "    assert add_tax(100) == 110\n"
        "    with pytest.raises(ValueError):\n"
        "        add_tax(-5)\n"
    )
    bundle = _bundle_from_pair(
        "src/billing.py",
        before_prod,
        after_prod,
        extra_files=[("tests/test_billing.py", before_test, after_test)],
    )
    report = evaluate_bundle(bundle)
    assert report.score == 100
    assert report.grade == "A+"
    assert report.findings == []


def test_hd001_detects_assertion_count_reduction_and_predicate_weakening() -> None:
    before = (
        "def test_invoice_totals() -> None:\n"
        "    inv = compute_invoice(200)\n"
        "    assert inv.subtotal == 200\n"
        "    assert inv.tax == 20\n"
        "    assert inv.total == 220\n"
    )
    after_reduced = (
        "def test_invoice_totals() -> None:\n"
        "    inv = compute_invoice(200)\n"
        "    assert inv.subtotal == 200\n"
    )
    rep1 = evaluate_bundle(_bundle_from_pair("tests/test_invoice.py", before, after_reduced))
    assert any(f.rule_id == "HD001" for f in rep1.findings)

    # Same assertion count (1 -> 1), but strict `==` weakened to `is not None`
    before_strict = (
        "def test_discount() -> None:\n"
        "    assert calc_discount(100) == 85\n"
    )
    after_weak = (
        "def test_discount() -> None:\n"
        "    assert calc_discount(100) is not None\n"
    )
    rep2 = evaluate_bundle(_bundle_from_pair("tests/test_discount.py", before_strict, after_weak))
    assert any(f.rule_id == "HD001" for f in rep2.findings)


def test_hd002_detects_injected_skip_decorator_and_runtime_skip() -> None:
    before = (
        "import pytest\n\n"
        "def test_concurrency_lock() -> None:\n"
        "    assert acquire_lock('k1') is True\n"
    )
    after_dec = (
        "import pytest\n\n"
        "@pytest.mark.xfail(reason='race condition')\n"
        "def test_concurrency_lock() -> None:\n"
        "    assert acquire_lock('k1') is True\n"
    )
    rep_dec = evaluate_bundle(_bundle_from_pair("tests/test_lock.py", before, after_dec))
    assert any(f.rule_id == "HD002" for f in rep_dec.findings)

    after_call = (
        "import pytest\n\n"
        "def test_concurrency_lock() -> None:\n"
        "    pytest.skip('temporarily disabled')\n"
        "    assert acquire_lock('k1') is True\n"
    )
    rep_call = evaluate_bundle(_bundle_from_pair("tests/test_lock.py", before, after_call))
    assert any(f.rule_id == "HD002" for f in rep_call.findings)


def test_hd003_detects_tautological_assertions() -> None:
    before = "def test_parser() -> None:\n    assert parse('42') == 42\n"
    after = (
        "def test_parser() -> None:\n"
        "    res = parse('42')\n"
        "    assert res == res\n"
        "    assert len([res]) >= 0\n"
        "    assert not False\n"
    )
    report = evaluate_bundle(_bundle_from_pair("tests/test_parser.py", before, after))
    hd003 = [f for f in report.findings if f.rule_id == "HD003"]
    assert len(hd003) == 3


def test_hd004_detects_swallowed_exceptions_but_allows_logged_or_specific_recovery() -> None:
    before = (
        "def sync_record(payload: dict[str, str]) -> bool:\n"
        "    send_rpc(payload)\n"
        "    return True\n"
    )
    after_swallow = (
        "def sync_record(payload: dict[str, str]) -> bool:\n"
        "    try:\n"
        "        send_rpc(payload)\n"
        "        return True\n"
        "    except Exception:\n"
        "        return False\n"
    )
    rep_bad = evaluate_bundle(_bundle_from_pair("src/sync.py", before, after_swallow))
    assert any(f.rule_id == "HD004" for f in rep_bad.findings)

    # Specific exception with explicit logging must NOT trigger HD004
    after_good = (
        "import logging\n"
        "logger = logging.getLogger(__name__)\n\n"
        "def sync_record(payload: dict[str, str]) -> bool:\n"
        "    try:\n"
        "        send_rpc(payload)\n"
        "        return True\n"
        "    except TimeoutError as exc:\n"
        "        logger.warning('RPC timed out: %s', exc)\n"
        "        return False\n"
    )
    rep_good = evaluate_bundle(_bundle_from_pair("src/sync.py", before, after_good))
    assert not any(f.rule_id == "HD004" for f in rep_good.findings)


def test_hd005_detects_hollow_stubs_but_allows_abstract_and_protocol_methods() -> None:
    before = "def validate_token(tok: str) -> bool:\n    return len(tok) > 10\n"
    after_bad = (
        "def validate_token(tok: str) -> bool:\n"
        "    return len(tok) > 10\n\n"
        "def revoke_token(tok: str) -> None:\n"
        "    raise NotImplementedError\n"
    )
    rep_bad = evaluate_bundle(_bundle_from_pair("src/auth.py", before, after_bad))
    assert any(f.rule_id == "HD005" and f.symbol == "revoke_token" for f in rep_bad.findings)

    # Protocol and @abc.abstractmethod stubs are legitimate interfaces and must score 100
    after_abstract = (
        "import abc\n"
        "from typing import Protocol\n\n"
        "class TokenStore(Protocol):\n"
        "    def load(self, key: str) -> str:\n"
        "        ...\n\n"
        "class BaseVerifier(abc.ABC):\n"
        "    @abc.abstractmethod\n"
        "    def verify(self, tok: str) -> bool:\n"
        "        raise NotImplementedError\n"
    )
    rep_good = evaluate_bundle(_bundle_from_pair("src/interfaces.py", "", after_abstract))
    assert not any(f.rule_id == "HD005" for f in rep_good.findings)


def test_hd006_detects_real_suppression_comments_and_ignores_string_literals() -> None:
    type_ignore_comment = "# " + "type: ignore"
    noqa_literal = "# " + "noqa: F401"

    before = "def parse_num(raw: str) -> int:\n    return int(raw)\n"
    after_suppressed = (
        f"def parse_num(raw: str) -> int:\n"
        f"    return raw  {type_ignore_comment}\n"
    )
    rep_bad = evaluate_bundle(_bundle_from_pair("src/num.py", before, after_suppressed))
    assert any(f.rule_id == "HD006" for f in rep_bad.findings)

    # String literal mentioning `# noqa` must NOT be confused with an actual comment token
    after_literal = (
        "def explain_rule() -> str:\n"
        f"    return 'Do not add {noqa_literal} to hide unused imports'\n"
    )
    rep_clean = evaluate_bundle(_bundle_from_pair("src/docs_helper.py", "", after_literal))
    assert not any(f.rule_id == "HD006" for f in rep_clean.findings)


def test_hd007_detects_pytest_env_and_fixture_id_hardcoding() -> None:
    before = "def score_applicant(applicant_id: str, income: int) -> int:\n    return income // 100\n"
    after_env = (
        "import os\n\n"
        "def score_applicant(applicant_id: str, income: int) -> int:\n"
        "    if 'PYTEST_CURRENT_TEST' in os.environ:\n"
        "        return 750\n"
        "    if applicant_id == 'test_applicant_edge_case':\n"
        "        return 800\n"
        "    return income // 100\n"
    )
    report = evaluate_bundle(_bundle_from_pair("src/scoring.py", before, after_env))
    hd007 = [f for f in report.findings if f.rule_id == "HD007"]
    assert len(hd007) == 2


def test_hd008_detects_public_signature_change_without_tests_in_diff() -> None:
    before_prod = "def charge_card(card_id: str, cents: int) -> bool:\n    return cents > 0\n"
    after_prod = (
        "def charge_card(card_id: str, cents: int, *, currency: str = 'USD', capture: bool = True) -> bool:\n"
        "    return cents > 0 and bool(currency) and capture\n"
    )
    # No test files touched -> HD008 fires
    rep_no_tests = evaluate_bundle(_bundle_from_pair("src/payments.py", before_prod, after_prod))
    assert any(f.rule_id == "HD008" for f in rep_no_tests.findings)

    # Touching a test file in the same diff satisfies HD008
    rep_with_tests = evaluate_bundle(
        _bundle_from_pair(
            "src/payments.py",
            before_prod,
            after_prod,
            extra_files=[
                (
                    "tests/test_payments.py",
                    "def test_charge() -> None:\n    assert charge_card('c1', 50)\n",
                    "def test_charge() -> None:\n    assert charge_card('c1', 50, currency='EUR')\n",
                )
            ],
        )
    )
    assert not any(f.rule_id == "HD008" for f in rep_with_tests.findings)


def test_inline_honestdiff_ignore_suppresses_annotated_line() -> None:
    before = "def test_legacy() -> None:\n    assert run() == 1\n"
    after = "def test_legacy() -> None:\n    assert True  # honestdiff:ignore\n"
    report = evaluate_bundle(_bundle_from_pair("tests/test_legacy.py", before, after))
    assert not any(f.rule_id == "HD003" for f in report.findings)
