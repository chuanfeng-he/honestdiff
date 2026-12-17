# AGENTS.md — honestdiff

Canonical engineering instructions for AI coding agents (OpenAI Codex, Claude Code, Cursor, GitHub Copilot, Gemini).

## Project Overview

`honestdiff` (`hdiff`) is a zero-dependency Python (`>=3.10`) AST git-diff anti-cheat engine, reward-hacking detector, and downstream blast-radius verifier for pull requests:

1. **Unified Diff & Git Snapshot Loader (`src/honestdiff/diff_parser.py`)**: Parses live git diffs (`--staged`, `--base`, `--rev`, working-tree, `HEAD~1..HEAD` fallback) and standalone `.diff`/`.patch` files, reconstructing before/after source snapshots.
2. **AST Anti-Cheat & Reward-Hacking Analyzer (`src/honestdiff/ast_anti_cheat.py`)**: Compares Python before/after ASTs and multi-language (TS/JS/Rust/Go) hunks across rules `HD001`–`HD008` (weakened assertions, injected test skips/focus, tautological assertions, swallowed exceptions, hollow stubs, linter/type suppressions, test-oracle hardcoding, and untested public signature mutations).
3. **AST Reverse-Import Blast-Radius Verifier (`src/honestdiff/blast_radius.py`)**: Builds a 1-hop and 2-hop workspace reverse-dependency graph to highlight downstream modules and untouched test files impacted by touched symbols.
4. **Multi-Format Reporters & CLI (`src/honestdiff/reporters.py`, `src/honestdiff/engine.py`, `src/honestdiff/cli.py`)**: Emits `NO_COLOR`-aware terminal dashboards, GitHub PR Markdown comments, OASIS SARIF v2.1.0, JSON, and SVG badges.

## Verified Directory Layout

- `src/honestdiff/` — Core library, diff parser, AST anti-cheat rules, blast-radius graph, reporters, demo data, and CLI.
- `tests/` — Deterministic `pytest` unit, multi-language, git integration, and self-dogfooding test suite.
- `docs/RULES.md` — Complete `HD001`–`HD008` rule catalog, rationale, CWE mappings, and remediation patterns.
- `assets/` — SVG honesty score badge (`assets/badge.svg`) and terminal showcase graphic (`assets/demo.svg`).

## Verification Commands

```bash
pytest -v
ruff check src tests
mypy --strict --python-version 3.10 -p honestdiff
honestdiff demo --no-color
```

## Mandatory Guardrails

- **Zero Runtime Dependencies on Python 3.11+**: Keep core runtime strictly on the Python standard library (`tomli` backport allowed only for Python `<3.11`).
- **100% Offline & Deterministic**: Never introduce network calls, telemetry, or external LLM calls inside `src/honestdiff/`.
- **No Anti-Cheat Self-Violations**: Never weaken existing tests, inject `@pytest.mark.skip`, swallow broad `Exception` silently, or add `# type: ignore` / `# noqa` in `src/honestdiff/`.
- **Strict Privacy Hygiene**: Never embed developer workstation paths, local OS account names, hostnames, private IPs, or personal emails in code, tests, fixtures, SVGs, or docs.
