"""Command-line interface for honestdiff (`honestdiff` and `hdiff`)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from honestdiff import __version__
from honestdiff.engine import evaluate_demo, evaluate_workspace
from honestdiff.models import HonestyReport
from honestdiff.reporters import (
    render_badge_svg,
    render_json,
    render_markdown,
    render_sarif,
    render_terminal,
    should_use_color,
)


def _add_shared_output_args(parser: argparse.ArgumentParser, *, default_fail_on: str | None) -> None:
    parser.add_argument(
        "--format",
        choices=("terminal", "markdown", "json", "sarif"),
        default="terminal",
        help="Output format (default: terminal).",
    )
    parser.add_argument(
        "--output",
        "-o",
        metavar="FILE",
        default=None,
        help="Write formatted report to FILE instead of stdout.",
    )
    parser.add_argument(
        "--badge",
        metavar="SVG",
        default=None,
        help="Write shields.io-style SVG honesty score badge to path.",
    )
    parser.add_argument(
        "--fail-on",
        choices=("critical", "high", "medium", "low", "none"),
        default=default_fail_on,
        help="Minimum finding severity that returns exit code 1.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI color sequences in terminal output.",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="honestdiff",
        description=(
            "Keep AI coding agents honest — AST git-diff anti-cheat, "
            "reward-hacking detector, and blast-radius verifier for pull requests."
        ),
    )
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"honestdiff {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command")

    check_p = subparsers.add_parser(
        "check",
        help="Audit git working tree, staged changes, branch diff, or unified patch file.",
    )
    check_p.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Target repository or subdirectory path (default: current directory).",
    )
    check_p.add_argument(
        "--staged",
        action="store_true",
        help="Analyze staged changes in the git index (`git diff --cached`).",
    )
    check_p.add_argument(
        "--base",
        metavar="REF",
        default=None,
        help="Compare merge-base of REF (e.g. `main` or `origin/main`) against working tree.",
    )
    check_p.add_argument(
        "--rev",
        metavar="RANGE",
        default=None,
        help="Analyze an explicit git revision range (e.g. `HEAD~1..HEAD`).",
    )
    check_p.add_argument(
        "--patch",
        metavar="FILE",
        default=None,
        help="Analyze a standalone `.diff`/`.patch` file (or `-` for stdin).",
    )
    check_p.add_argument(
        "--ignore-rule",
        action="append",
        default=[],
        metavar="RULE_ID",
        help="Ignore a specific rule ID (e.g. `HD008`). Repeatable.",
    )
    _add_shared_output_args(check_p, default_fail_on=None)

    demo_p = subparsers.add_parser(
        "demo",
        help="Run instantly on a built-in synthetic 'AI Agent Reward-Hacking PR' in memory.",
    )
    _add_shared_output_args(demo_p, default_fail_on="none")

    return parser


def _emit_outputs(
    report: HonestyReport,
    *,
    fmt: str,
    output_path: str | None,
    badge_path: str | None,
    no_color: bool,
) -> None:
    if fmt == "json":
        rendered = render_json(report)
    elif fmt == "markdown":
        rendered = render_markdown(report)
    elif fmt == "sarif":
        rendered = render_sarif(report, tool_version=__version__)
    else:
        use_color = should_use_color(no_color) and (output_path is None)
        rendered = render_terminal(report, use_color=use_color)

    if output_path:
        out_file = Path(output_path)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)

    if badge_path:
        b_file = Path(badge_path)
        b_file.parent.mkdir(parents=True, exist_ok=True)
        b_file.write_text(render_badge_svg(report), encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)

    # Default smoothly to `check` when invoked as `honestdiff` or `honestdiff --staged`
    if not raw_args:
        raw_args = ["check"]
    elif raw_args[0] not in {"check", "demo", "-h", "--help", "-V", "--version"}:
        raw_args = ["check", *raw_args]

    parser = build_parser()
    ns = parser.parse_args(raw_args)

    if ns.command == "demo":
        report = evaluate_demo()
        _emit_outputs(
            report,
            fmt=ns.format,
            output_path=ns.output,
            badge_path=ns.badge,
            no_color=bool(ns.no_color),
        )
        return 1 if report.should_fail(str(ns.fail_on)) else 0

    try:
        report, cfg = evaluate_workspace(
            Path(ns.path),
            staged=bool(ns.staged),
            base_ref=ns.base,
            rev_range=ns.rev,
            patch_file=ns.patch,
            extra_ignore_rules=ns.ignore_rule,
        )
    except (FileNotFoundError, RuntimeError) as exc:
        sys.stderr.write(f"honestdiff error: {exc}\n")
        return 2

    effective_fail_on = str(ns.fail_on) if ns.fail_on is not None else cfg.fail_on
    _emit_outputs(
        report,
        fmt=ns.format,
        output_path=ns.output,
        badge_path=ns.badge,
        no_color=bool(ns.no_color),
    )
    return 1 if report.should_fail(effective_fail_on) else 0
