"""honestdiff — AST git-diff anti-cheat, reward-hacking detector, and blast-radius verifier."""

from __future__ import annotations

from honestdiff.engine import (
    evaluate_bundle,
    evaluate_demo,
    evaluate_patch_text,
    evaluate_workspace,
)
from honestdiff.models import (
    RULE_CATALOG,
    BlastRadiusHit,
    Category,
    DiffStats,
    Finding,
    HonestyReport,
    Severity,
    SymbolTouch,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "BlastRadiusHit",
    "Category",
    "DiffStats",
    "Finding",
    "HonestyReport",
    "RULE_CATALOG",
    "Severity",
    "SymbolTouch",
    "evaluate_bundle",
    "evaluate_demo",
    "evaluate_patch_text",
    "evaluate_workspace",
]
