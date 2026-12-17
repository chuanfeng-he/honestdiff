"""Unit tests for the AST workspace reverse-dependency and blast-radius analyzer."""

from __future__ import annotations

import difflib

from honestdiff.diff_parser import DiffBundle, parse_unified_diff
from honestdiff.engine import evaluate_bundle


def test_blast_radius_tracks_1hop_2hop_relative_imports_and_symbol_precision() -> None:
    before_core = (
        "def compute_fee(cents: int) -> int:\n"
        "    return cents // 20\n\n"
        "def format_currency(cents: int) -> str:\n"
        "    return f'${cents / 100:.2f}'\n"
    )
    after_core = (
        "def compute_fee(cents: int) -> int:\n"
        "    return max(50, cents // 20)\n\n"
        "def format_currency(cents: int) -> str:\n"
        "    return f'${cents / 100:.2f}'\n"
    )

    diff_lines = list(
        difflib.unified_diff(
            before_core.splitlines(),
            after_core.splitlines(),
            fromfile="a/src/ledger/fees.py",
            tofile="b/src/ledger/fees.py",
            lineterm="",
        )
    )
    diff_text = "diff --git a/src/ledger/fees.py b/src/ledger/fees.py\n" + "\n".join(diff_lines) + "\n"
    patches = parse_unified_diff(diff_text)
    patches[0].before_source = before_core
    patches[0].after_source = after_core

    virtual_workspace = {
        "src/ledger/__init__.py": "",
        "src/ledger/fees.py": after_core,
        # Relative 1-hop importer of touched `compute_fee`
        "src/ledger/settlement.py": (
            "from .fees import compute_fee\n\n"
            "def settle(cents: int) -> int:\n"
            "    return cents - compute_fee(cents)\n"
        ),
        # Importer of UNTOUCHED `format_currency` -> must NOT be falsely flagged!
        "src/ledger/receipt_printer.py": (
            "from ledger.fees import format_currency\n\n"
            "def render(cents: int) -> str:\n"
            "    return format_currency(cents)\n"
        ),
        # Direct 1-hop untouched test
        "tests/test_fees.py": (
            "from ledger.fees import compute_fee\n\n"
            "def test_fee_floor() -> None:\n"
            "    assert compute_fee(100) == 50\n"
        ),
        # Transitive 2-hop untouched test importing `ledger.settlement`
        "tests/test_settlement_api.py": (
            "from ledger.settlement import settle\n\n"
            "def test_settle() -> None:\n"
            "    assert settle(1000) == 950\n"
        ),
    }

    bundle = DiffBundle(source_label="blast-test", patches=patches)
    report = evaluate_bundle(bundle, virtual_files=virtual_workspace)

    dep_map = {hit.dependent_file: hit for hit in report.blast_radius}
    assert "src/ledger/settlement.py" in dep_map
    assert dep_map["src/ledger/settlement.py"].hop == 1
    assert dep_map["src/ledger/settlement.py"].matched_symbols == ("compute_fee",)

    assert "tests/test_fees.py" in dep_map
    assert dep_map["tests/test_fees.py"].is_test_file is True
    assert dep_map["tests/test_fees.py"].in_diff is False

    assert "tests/test_settlement_api.py" in dep_map
    assert dep_map["tests/test_settlement_api.py"].hop == 2
    assert dep_map["tests/test_settlement_api.py"].imported_from == "src/ledger/settlement.py"

    # Symbol-level AST precision: receipt_printer.py only imports untouched `format_currency`
    assert "src/ledger/receipt_printer.py" not in dep_map
    assert len(report.untouched_downstream_tests) == 2
