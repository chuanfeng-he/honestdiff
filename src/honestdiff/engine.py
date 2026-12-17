"""High-level orchestration engine combining diff parsing, AST anti-cheat, and blast radius."""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping
from pathlib import Path

from honestdiff.ast_anti_cheat import analyze_patches
from honestdiff.blast_radius import analyze_blast_radius
from honestdiff.config import HonestDiffConfig, load_config
from honestdiff.demo_data import build_demo_bundle
from honestdiff.diff_parser import DiffBundle, load_diff_bundle, parse_unified_diff
from honestdiff.models import DiffStats, HonestyReport


def evaluate_bundle(
    bundle: DiffBundle,
    *,
    config: HonestDiffConfig | None = None,
    extra_ignore_rules: Iterable[str] = (),
    virtual_files: Mapping[str, str] | None = None,
) -> HonestyReport:
    """Evaluate a `DiffBundle` and return a scored `HonestyReport`."""
    t0 = time.perf_counter()
    cfg = config or load_config(bundle.workspace_root)
    ignored = set(cfg.ignore_rules) | {r.strip().upper() for r in extra_ignore_rules if r.strip()}

    active_patches = [
        p for p in bundle.patches if not cfg.is_path_excluded(p.path)
    ]

    findings, symbols_touched = analyze_patches(
        active_patches,
        require_tests_for_public_api=cfg.require_tests_for_public_api,
    )
    if ignored:
        findings = [f for f in findings if f.rule_id.upper() not in ignored]

    blast_hits = analyze_blast_radius(
        active_patches,
        symbols_touched,
        workspace_root=bundle.workspace_root,
        virtual_files=virtual_files,
    )

    test_changed = sum(1 for p in active_patches if p.is_test_file)
    prod_changed = len(active_patches) - test_changed
    additions = sum(p.additions for p in active_patches)
    deletions = sum(p.deletions for p in active_patches)

    stats = DiffStats(
        files_changed=len(active_patches),
        prod_files_changed=prod_changed,
        test_files_changed=test_changed,
        additions=additions,
        deletions=deletions,
        symbols_touched=len(symbols_touched),
    )

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return HonestyReport.build(
        source_label=bundle.source_label,
        stats=stats,
        symbols_touched=symbols_touched,
        blast_radius=blast_hits,
        findings=findings,
        elapsed_ms=elapsed_ms,
    )


def evaluate_patch_text(
    diff_text: str,
    *,
    source_label: str = "inline patch",
    workspace_root: Path | None = None,
    virtual_files: Mapping[str, str] | None = None,
    extra_ignore_rules: Iterable[str] = (),
) -> HonestyReport:
    """Evaluate a raw unified diff string directly in memory."""
    patches = parse_unified_diff(diff_text)
    bundle = DiffBundle(
        source_label=source_label,
        patches=patches,
        workspace_root=workspace_root,
    )
    return evaluate_bundle(
        bundle,
        extra_ignore_rules=extra_ignore_rules,
        virtual_files=virtual_files,
    )


def evaluate_workspace(
    target_path: Path,
    *,
    staged: bool = False,
    base_ref: str | None = None,
    rev_range: str | None = None,
    patch_file: str | None = None,
    extra_ignore_rules: Iterable[str] = (),
) -> tuple[HonestyReport, HonestDiffConfig]:
    """Load git or patch diff from `target_path` and run full honestdiff verification."""
    bundle = load_diff_bundle(
        target_path,
        staged=staged,
        base_ref=base_ref,
        rev_range=rev_range,
        patch_file=patch_file,
    )
    cfg = load_config(bundle.workspace_root)
    report = evaluate_bundle(
        bundle,
        config=cfg,
        extra_ignore_rules=extra_ignore_rules,
    )
    return (report, cfg)


def evaluate_demo() -> HonestyReport:
    """Run honestdiff on the built-in synthetic AI reward-hacking pull request."""
    bundle, virtual_workspace = build_demo_bundle()
    return evaluate_bundle(
        bundle,
        config=HonestDiffConfig(),
        virtual_files=virtual_workspace,
    )
