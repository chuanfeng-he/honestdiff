"""Terminal, GitHub PR Markdown, OASIS SARIF 2.1.0, JSON, and SVG Badge reporters."""

from __future__ import annotations

import html
import json
import os
import sys
from typing import Any

from honestdiff.models import RULE_CATALOG, Category, HonestyReport, Severity


def should_use_color(no_color_flag: bool = False) -> bool:
    """Respect `--no-color`, `NO_COLOR` (https://no-color.org/), `FORCE_COLOR`, and TTY detection."""
    if no_color_flag:
        return False
    if "NO_COLOR" in os.environ:
        return False
    if os.environ.get("TERM", "").lower() == "dumb":
        return False
    if os.environ.get("FORCE_COLOR", "") not in {"", "0"}:
        return True
    return sys.stdout.isatty()


class _Palette:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def _wrap(self, code: str, text: str) -> str:
        if not self.enabled:
            return text
        return f"\033[{code}m{text}\033[0m"

    def bold(self, text: str) -> str:
        return self._wrap("1", text)

    def dim(self, text: str) -> str:
        return self._wrap("2", text)

    def cyan(self, text: str) -> str:
        return self._wrap("36", text)

    def bold_cyan(self, text: str) -> str:
        return self._wrap("1;36", text)

    def green(self, text: str) -> str:
        return self._wrap("32", text)

    def bold_green(self, text: str) -> str:
        return self._wrap("1;32", text)

    def yellow(self, text: str) -> str:
        return self._wrap("33", text)

    def bold_yellow(self, text: str) -> str:
        return self._wrap("1;33", text)

    def red(self, text: str) -> str:
        return self._wrap("31", text)

    def bold_red(self, text: str) -> str:
        return self._wrap("1;31", text)

    def magenta(self, text: str) -> str:
        return self._wrap("35", text)


def _render_bar(score: int, pal: _Palette, width: int = 22) -> str:
    filled = max(0, min(width, int(round((score / 100.0) * width))))
    bar_str = ("█" * filled) + ("░" * (width - filled))
    if score >= 85:
        return pal.green(bar_str)
    if score >= 65:
        return pal.yellow(bar_str)
    return pal.red(bar_str)


def _color_score(score: int, grade: str, pal: _Palette) -> str:
    label = f"{score}/100 ({grade})"
    if score >= 85 and grade in {"A+", "A", "B"}:
        return pal.bold_green(label)
    if score >= 65:
        return pal.bold_yellow(label)
    return pal.bold_red(label)


def _severity_tag(sev: Severity, pal: _Palette) -> str:
    raw = f"[{sev.value.upper()}]".ljust(10)
    if sev == Severity.CRITICAL:
        return pal.bold_red(raw)
    if sev == Severity.HIGH:
        return pal.red(raw)
    if sev == Severity.MEDIUM:
        return pal.yellow(raw)
    return pal.cyan(raw)


def render_terminal(report: HonestyReport, *, use_color: bool = True) -> str:
    """Render a crisp zero-dependency ANSI/Unicode terminal dashboard."""
    pal = _Palette(use_color)
    lines: list[str] = []

    lines.append(
        pal.bold_cyan("╭──────────────────────────────────────────────────────────────────────────╮")
    )
    lines.append(
        f"{pal.bold_cyan('│')}  {pal.bold('honestdiff')} · AST Git-Diff Anti-Cheat & Blast-Radius Verifier            {pal.bold_cyan('│')}"
    )
    lines.append(
        pal.bold_cyan("╰──────────────────────────────────────────────────────────────────────────╯")
    )

    st = report.stats
    lines.append(
        f"  {pal.dim('Target:')}   {pal.bold(report.source_label)} {pal.dim(f'({report.elapsed_ms:.1f} ms)')}"
    )
    lines.append(
        f"  {pal.dim('Footprint:')} {st.files_changed} file(s) "
        f"({st.prod_files_changed} prod, {st.test_files_changed} test) · "
        f"{pal.green(f'+{st.additions}')} / {pal.red(f'-{st.deletions}')} lines · "
        f"{st.symbols_touched} symbol(s) touched"
    )
    lines.append("")
    lines.append(
        f"  {pal.bold('Honesty & Review Safety Score:')} {_color_score(report.score, report.grade, pal)}"
    )

    pillar_labels = (
        (Category.TEST_INTEGRITY.value, "Test Integrity"),
        (Category.IMPLEMENTATION_HONESTY.value, "Implementation Honesty"),
        (Category.VERIFICATION_HYGIENE.value, "Verification Hygiene"),
    )
    for key, label in pillar_labels:
        val = report.subscores.get(key, 100)
        lines.append(
            f"    {label.ljust(24)} {_render_bar(val, pal)} {str(val).rjust(3)}/100"
        )

    lines.append("")
    if report.blast_radius:
        untouched_cnt = len(report.untouched_downstream_tests)
        extra_warn = (
            f" · {pal.bold_yellow(f'{untouched_cnt} untouched downstream test file(s)')}"
            if untouched_cnt
            else ""
        )
        lines.append(
            f"  {pal.bold('Blast Radius')} ({len(report.blast_radius)} downstream dependent(s)){extra_warn}:"
        )
        for idx, hit in enumerate(report.blast_radius):
            branch = "└─" if idx == len(report.blast_radius) - 1 else "├─"
            if hit.is_test_file and not hit.in_diff:
                badge = pal.bold_yellow("[UNTOUCHED TEST]")
            elif hit.is_test_file:
                badge = pal.green("[TEST IN DIFF]  ")
            elif hit.in_diff:
                badge = pal.cyan("[MODULE IN DIFF]")
            else:
                badge = pal.magenta("[DOWNSTREAM MOD]")
            syms = ", ".join(hit.matched_symbols)
            hop_note = f" ({hit.hop}-hop via {hit.imported_from})" if hit.hop > 1 else f" (imports {hit.imported_from})"
            lines.append(
                f"    {pal.dim(branch)} {badge} {pal.bold(hit.dependent_file)} "
                f"{pal.dim('←')} [{syms}]{pal.dim(hop_note)}"
            )
        lines.append("")

    if not report.findings:
        lines.append(
            f"  {pal.bold_green('✓ Clean diff')} — zero anti-cheat, reward-hacking, or silent-regression findings."
        )
        return "\n".join(lines) + "\n"

    lines.append(f"  {pal.bold(f'Findings ({len(report.findings)}):')}")
    for finding in report.findings:
        cwe_suffix = f" {pal.dim(f'({finding.cwe})')}" if finding.cwe else ""
        lines.append(
            f"  {_severity_tag(finding.severity, pal)} {pal.bold(f'{finding.rule_id} · {finding.title}')}{cwe_suffix}"
        )
        lines.append(
            f"             {pal.cyan(f'{finding.file_path}:{finding.line}')} — {finding.message}"
        )
        if finding.snippet:
            lines.append(f"             {pal.dim('>')} {finding.snippet}")
        lines.append(f"             {pal.green('Fix:')} {finding.remediation}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_markdown(report: HonestyReport) -> str:
    """Render a GitHub Pull Request comment Markdown report."""
    status_icon = "✅" if not report.findings else ("🚨" if report.score < 70 else "⚠️")
    st = report.stats

    md: list[str] = [
        f"## {status_icon} `honestdiff` — PR Anti-Cheat & Blast-Radius Verification",
        "",
        f"**Honesty & Review Safety Score:** **`{report.score}/100 ({report.grade})`** · "
        f"Target: `{report.source_label}` · "
        f"Footprint: `{st.files_changed}` file(s) (`+{st.additions}` / `-{st.deletions}` lines, `{st.symbols_touched}` symbols touched)",
        "",
        "| Pillar | Score | Status |",
        "| :--- | :---: | :--- |",
    ]

    pillars = (
        (Category.TEST_INTEGRITY.value, "Test Integrity (`HD001`–`HD003`)"),
        (Category.IMPLEMENTATION_HONESTY.value, "Implementation Honesty (`HD004`, `HD005`, `HD007`)"),
        (Category.VERIFICATION_HYGIENE.value, "Verification Hygiene (`HD006`, `HD008`)"),
    )
    for key, title in pillars:
        sc = report.subscores.get(key, 100)
        pill_state = "Pass" if sc == 100 else ("Review Required" if sc >= 70 else "Action Required")
        md.append(f"| {title} | `{sc}/100` | {pill_state} |")

    md.append("")

    if report.blast_radius:
        md.append(f"### 💥 Downstream Blast Radius (`{len(report.blast_radius)}` dependent files)")
        md.append("")
        md.append("| Dependent File | Role | Touched in PR? | Matched Symbols | Imported From |")
        md.append("| :--- | :---: | :---: | :--- | :--- |")
        for hit in report.blast_radius:
            role = "Test Suite" if hit.is_test_file else "Module"
            pr_status = "Yes" if hit.in_diff else ("**No (Run/Verify!)**" if hit.is_test_file else "No")
            syms = ", ".join(f"`{s}`" for s in hit.matched_symbols)
            hop_str = f"`{hit.imported_from}`" + (" *(2-hop)*" if hit.hop > 1 else "")
            md.append(f"| `{hit.dependent_file}` | {role} | {pr_status} | {syms} | {hop_str} |")
        md.append("")

    if not report.findings:
        md.append("> **Clean PR Diff:** Zero test-weakening, skip-injection, vacuous assertions, or silent exception regressions detected.")
        md.append("")
        return "\n".join(md)

    md.append(f"### 🔍 Anti-Cheat Findings (`{len(report.findings)}`)")
    md.append("")
    for f in report.findings:
        sev_upper = f.severity.value.upper()
        cwe_note = f" · `{f.cwe}`" if f.cwe else ""
        md.append(f"- **[{sev_upper}] `{f.rule_id}` — {f.title}** (`{f.file_path}:{f.line}`{cwe_note})")
        md.append(f"  - **Why:** {f.message}")
        if f.snippet:
            safe_snip = f.snippet.replace("`", "'")
            md.append(f"  - **Snippet:** `{safe_snip}`")
        md.append(f"  - **Fix:** {f.remediation}")
    md.append("")
    return "\n".join(md)


def render_json(report: HonestyReport) -> str:
    """Serialize `HonestyReport` to deterministic pretty-printed JSON."""
    return json.dumps(report.to_dict(), indent=2) + "\n"


def render_sarif(report: HonestyReport, *, tool_version: str = "0.1.0") -> str:
    """Render an OASIS SARIF v2.1.0 report for GitHub Code Scanning integration."""
    rules_payload: list[dict[str, Any]] = []
    for rule_id in sorted(RULE_CATALOG.keys()):
        meta = RULE_CATALOG[rule_id]
        rules_payload.append(
            {
                "id": meta.rule_id,
                "name": meta.title.replace(" ", ""),
                "shortDescription": {"text": meta.title},
                "fullDescription": {"text": meta.summary},
                "defaultConfiguration": {"level": meta.severity.sarif_level},
                "properties": {
                    "tags": ["quality", "ai-agent-anti-cheat", meta.category.value, meta.cwe],
                    "precision": "high",
                },
            }
        )

    results_payload: list[dict[str, Any]] = []
    for f in report.findings:
        results_payload.append(
            {
                "ruleId": f.rule_id,
                "level": f.severity.sarif_level,
                "message": {"text": f"{f.message} Remediation: {f.remediation}"},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {
                                "uri": f.file_path,
                                "uriBaseId": "%SRCROOT%",
                            },
                            "region": {
                                "startLine": max(1, f.line),
                                "endLine": max(1, f.end_line if f.end_line is not None else f.line),
                                "snippet": {"text": f.snippet},
                            },
                        }
                    }
                ],
            }
        )

    sarif_doc: dict[str, Any] = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "honestdiff",
                        "version": tool_version,
                        "informationUri": "https://github.com/chuanfeng-he/honestdiff",
                        "rules": rules_payload,
                    }
                },
                "results": results_payload,
            }
        ],
    }
    return json.dumps(sarif_doc, indent=2) + "\n"


def render_badge_svg(report: HonestyReport) -> str:
    """Render a standalone shields.io-compatible SVG honesty score badge."""
    value_text = f"{report.score}/100 {report.grade}"
    if report.score >= 90 and report.grade in {"A+", "A"}:
        color = "#10b981"
    elif report.score >= 75:
        color = "#0ea5e9"
    elif report.score >= 55:
        color = "#f59e0b"
    else:
        color = "#ef4444"

    left_w = 78
    right_w = max(76, len(value_text) * 7 + 16)
    total_w = left_w + right_w
    left_cx = left_w / 2.0
    right_cx = left_w + (right_w / 2.0)
    escaped_val = html.escape(value_text)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="20" role="img" aria-label="honestdiff: {escaped_val}">
  <title>honestdiff: {escaped_val}</title>
  <linearGradient id="s" x2="0" y2="100%">
    <stop offset="0" stop-color="#bbb" stop-opacity=".1"/>
    <stop offset="1" stop-opacity=".1"/>
  </linearGradient>
  <clipPath id="r">
    <rect width="{total_w}" height="20" rx="3" fill="#fff"/>
  </clipPath>
  <g clip-path="url(#r)">
    <rect width="{left_w}" height="20" fill="#1e293b"/>
    <rect x="{left_w}" width="{right_w}" height="20" fill="{color}"/>
    <rect width="{total_w}" height="20" fill="url(#s)"/>
  </g>
  <g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" text-rendering="geometricPrecision" font-size="11">
    <text aria-hidden="true" x="{left_cx:.1f}" y="15" fill="#010101" fill-opacity=".3">honestdiff</text>
    <text x="{left_cx:.1f}" y="14" fill="#fff">honestdiff</text>
    <text aria-hidden="true" x="{right_cx:.1f}" y="15" fill="#010101" fill-opacity=".3" font-weight="bold">{escaped_val}</text>
    <text x="{right_cx:.1f}" y="14" fill="#fff" font-weight="bold">{escaped_val}</text>
  </g>
</svg>
"""
