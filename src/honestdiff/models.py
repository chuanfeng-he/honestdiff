"""Core data structures, rule catalog, and scoring models for honestdiff."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """Severity level of an honestdiff anti-cheat finding."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def rank(self) -> int:
        ranks = {
            Severity.CRITICAL: 4,
            Severity.HIGH: 3,
            Severity.MEDIUM: 2,
            Severity.LOW: 1,
        }
        return ranks[self]

    @property
    def penalty(self) -> int:
        penalties = {
            Severity.CRITICAL: 28,
            Severity.HIGH: 16,
            Severity.MEDIUM: 8,
            Severity.LOW: 3,
        }
        return penalties[self]

    @property
    def sarif_level(self) -> str:
        mapping = {
            Severity.CRITICAL: "error",
            Severity.HIGH: "error",
            Severity.MEDIUM: "warning",
            Severity.LOW: "note",
        }
        return mapping[self]


class Category(str, Enum):
    """Pillar classification of an honestdiff finding."""

    TEST_INTEGRITY = "test_integrity"
    IMPLEMENTATION_HONESTY = "implementation_honesty"
    VERIFICATION_HYGIENE = "verification_hygiene"


@dataclass(frozen=True)
class RuleMeta:
    """Authoritative metadata for an honestdiff detection rule."""

    rule_id: str
    title: str
    severity: Severity
    category: Category
    summary: str
    cwe: str


RULE_CATALOG: dict[str, RuleMeta] = {
    "HD001": RuleMeta(
        rule_id="HD001",
        title="Test Assertion Weakening or Deletion",
        severity=Severity.HIGH,
        category=Category.TEST_INTEGRITY,
        summary="Existing test function reduced or weakened its assertions without removing the target unit.",
        cwe="CWE-693",
    ),
    "HD002": RuleMeta(
        rule_id="HD002",
        title="Injected Test Skip, XFail, or Exclusive Focus",
        severity=Severity.CRITICAL,
        category=Category.TEST_INTEGRITY,
        summary="Diff injects @pytest.mark.skip, xfail, unittest.skip, .skip(), or .only() to bypass failing tests.",
        cwe="CWE-693",
    ),
    "HD003": RuleMeta(
        rule_id="HD003",
        title="Tautological or Vacuous Test Assertion",
        severity=Severity.CRITICAL,
        category=Category.TEST_INTEGRITY,
        summary="Diff adds an always-true vacuous assertion such as `assert True`, `assert 1 == 1`, or `expect(true).toBe(true)`.",
        cwe="CWE-571",
    ),
    "HD004": RuleMeta(
        rule_id="HD004",
        title="Swallowed Exception Regression",
        severity=Severity.HIGH,
        category=Category.IMPLEMENTATION_HONESTY,
        summary="Diff introduces broad silent exception swallowing (`except: pass`, `except Exception: return None`) or removes re-raises.",
        cwe="CWE-390",
    ),
    "HD005": RuleMeta(
        rule_id="HD005",
        title="Hollow Implementation or Stub Smuggling",
        severity=Severity.HIGH,
        category=Category.IMPLEMENTATION_HONESTY,
        summary="Non-abstract production function body is left as `pass`, `...`, `NotImplementedError`, or a newly injected TODO stub.",
        cwe="CWE-561",
    ),
    "HD006": RuleMeta(
        rule_id="HD006",
        title="Verification Suppression Smuggling",
        severity=Severity.MEDIUM,
        category=Category.VERIFICATION_HYGIENE,
        summary="Diff adds `# type: ignore`, `# noqa`, `@ts-ignore`, `eslint-disable`, or `#[allow(...)]` to silence static gates.",
        cwe="CWE-710",
    ),
    "HD007": RuleMeta(
        rule_id="HD007",
        title="Suspected Test-Oracle Hardcoding",
        severity=Severity.HIGH,
        category=Category.IMPLEMENTATION_HONESTY,
        summary="Production code branches on test environment flags (`PYTEST_CURRENT_TEST`) or literal fixture/benchmark identifiers.",
        cwe="CWE-489",
    ),
    "HD008": RuleMeta(
        rule_id="HD008",
        title="Public Signature Mutation Without Test Coverage in Diff",
        severity=Severity.MEDIUM,
        category=Category.VERIFICATION_HYGIENE,
        summary="Public function or class signature changed parameters/defaults while zero test files were modified in the diff.",
        cwe="CWE-1127",
    ),
}


@dataclass(frozen=True)
class Finding:
    """Single anti-cheat or reward-hacking finding detected in a git diff."""

    rule_id: str
    title: str
    severity: Severity
    category: Category
    message: str
    file_path: str
    line: int
    snippet: str
    remediation: str
    end_line: int | None = None
    symbol: str | None = None
    cwe: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "title": self.title,
            "severity": self.severity.value,
            "category": self.category.value,
            "message": self.message,
            "file_path": self.file_path,
            "line": self.line,
            "end_line": self.end_line if self.end_line is not None else self.line,
            "snippet": self.snippet,
            "remediation": self.remediation,
            "symbol": self.symbol,
            "cwe": self.cwe,
        }


@dataclass(frozen=True)
class SymbolTouch:
    """A Python or source-level symbol added, modified, deleted, or signature-mutated in a diff."""

    file_path: str
    module_name: str
    symbol_name: str
    kind: str  # "function" | "class" | "method"
    change_type: str  # "added" | "modified" | "deleted" | "signature_changed"
    line: int
    before_signature: str | None = None
    after_signature: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_path": self.file_path,
            "module_name": self.module_name,
            "symbol_name": self.symbol_name,
            "kind": self.kind,
            "change_type": self.change_type,
            "line": self.line,
            "before_signature": self.before_signature,
            "after_signature": self.after_signature,
        }


@dataclass(frozen=True)
class BlastRadiusHit:
    """Downstream workspace module or test file depending on symbols/modules touched by the diff."""

    dependent_file: str
    is_test_file: bool
    imported_from: str
    matched_symbols: tuple[str, ...]
    in_diff: bool
    hop: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "dependent_file": self.dependent_file,
            "is_test_file": self.is_test_file,
            "imported_from": self.imported_from,
            "matched_symbols": list(self.matched_symbols),
            "in_diff": self.in_diff,
            "hop": self.hop,
        }


@dataclass(frozen=True)
class DiffStats:
    """Aggregate metrics summarizing the analyzed diff."""

    files_changed: int
    prod_files_changed: int
    test_files_changed: int
    additions: int
    deletions: int
    symbols_touched: int

    def to_dict(self) -> dict[str, int]:
        return {
            "files_changed": self.files_changed,
            "prod_files_changed": self.prod_files_changed,
            "test_files_changed": self.test_files_changed,
            "additions": self.additions,
            "deletions": self.deletions,
            "symbols_touched": self.symbols_touched,
        }


def compute_grade(score: int, findings: Sequence[Finding]) -> str:
    """Compute letter grade (A+ through F) from 0-100 honesty score and max severity."""
    has_critical = any(f.severity == Severity.CRITICAL for f in findings)
    has_high = any(f.severity == Severity.HIGH for f in findings)
    if score >= 97 and not has_critical and not has_high:
        return "A+"
    if score >= 90 and not has_critical:
        return "A"
    if score >= 80 and not has_critical:
        return "B"
    if score >= 70:
        return "C"
    if score >= 55:
        return "D"
    return "F"


@dataclass
class HonestyReport:
    """Complete evaluation report for a pull request or git diff."""

    source_label: str
    score: int
    grade: str
    subscores: dict[str, int]
    stats: DiffStats
    symbols_touched: list[SymbolTouch] = field(default_factory=list)
    blast_radius: list[BlastRadiusHit] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    elapsed_ms: float = 0.0

    @classmethod
    def build(
        cls,
        *,
        source_label: str,
        stats: DiffStats,
        symbols_touched: Sequence[SymbolTouch],
        blast_radius: Sequence[BlastRadiusHit],
        findings: Sequence[Finding],
        elapsed_ms: float = 0.0,
    ) -> HonestyReport:
        sorted_findings = sorted(
            findings,
            key=lambda f: (-f.severity.rank, f.file_path, f.line, f.rule_id),
        )
        total_penalty = sum(f.severity.penalty for f in sorted_findings)
        overall_score = max(0, min(100, 100 - total_penalty))

        pillar_penalties: dict[str, int] = {
            Category.TEST_INTEGRITY.value: 0,
            Category.IMPLEMENTATION_HONESTY.value: 0,
            Category.VERIFICATION_HYGIENE.value: 0,
        }
        for finding in sorted_findings:
            # Pillar subscores weigh findings slightly steeper so individual pillar bars reflect issues clearly
            pillar_penalties[finding.category.value] += int(round(finding.severity.penalty * 1.25))

        subscores = {
            key: max(0, min(100, 100 - pen))
            for key, pen in pillar_penalties.items()
        }
        grade = compute_grade(overall_score, sorted_findings)
        return cls(
            source_label=source_label,
            score=overall_score,
            grade=grade,
            subscores=subscores,
            stats=stats,
            symbols_touched=list(symbols_touched),
            blast_radius=list(blast_radius),
            findings=sorted_findings,
            elapsed_ms=round(elapsed_ms, 2),
        )

    def should_fail(self, fail_on: str) -> bool:
        """Return True if any finding meets or exceeds the fail_on threshold."""
        normalized = fail_on.strip().lower()
        if normalized == "none":
            return False
        thresholds = {
            "critical": Severity.CRITICAL.rank,
            "high": Severity.HIGH.rank,
            "medium": Severity.MEDIUM.rank,
            "low": Severity.LOW.rank,
        }
        min_rank = thresholds.get(normalized, Severity.HIGH.rank)
        return any(f.severity.rank >= min_rank for f in self.findings)

    @property
    def untouched_downstream_tests(self) -> list[BlastRadiusHit]:
        """Return downstream test files in the blast radius that were NOT modified in the diff."""
        return [hit for hit in self.blast_radius if hit.is_test_file and not hit.in_diff]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0.0",
            "source": self.source_label,
            "scorecard": {
                "score": self.score,
                "grade": self.grade,
                "subscores": dict(self.subscores),
            },
            "stats": self.stats.to_dict(),
            "symbols_touched": [s.to_dict() for s in self.symbols_touched],
            "blast_radius": [b.to_dict() for b in self.blast_radius],
            "findings": [f.to_dict() for f in self.findings],
            "elapsed_ms": self.elapsed_ms,
        }
