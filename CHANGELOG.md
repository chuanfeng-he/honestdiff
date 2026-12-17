# Changelog

All notable changes to `honestdiff` are documented in this file.
This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-17

### Added

- **Zero-Dependency Unified Diff & Git Snapshot Engine (`honestdiff.diff_parser`)**:
  - Live git diff auditing across working tree, `--staged`, `--base REF`, `--rev RANGE`, and automatic `HEAD~1..HEAD` fallback on clean trees.
  - Standalone `.diff` / `.patch` and stdin (`--patch -`) parsing with pre/post-image workspace hydration and hunk reconstruction.
- **AST Anti-Cheat & Reward-Hacking Rules (`HD001`–`HD008`)**:
  - `HD001` (HIGH): Test assertion count reduction and strict-to-weak predicate dilution.
  - `HD002` (CRITICAL): Injected `@pytest.mark.skip`, `xfail`, `unittest.skip`, `.skip()`, `.only()`, `#[ignore]`, and `t.Skip()`.
  - `HD003` (CRITICAL): Tautological / vacuous assertions (`assert True`, `assert x == x`, `assert len(x) >= 0`, `expect(true).toBe(true)`).
  - `HD004` (HIGH): Broad silent exception swallowing (`except: pass`, `except Exception: return None`) and removed re-raise regressions.
  - `HD005` (HIGH): Hollow production implementations (`pass`, `...`, `raise NotImplementedError`, gutted `return None`, `todo!()`), with automatic exemptions for `@abstractmethod`, `Protocol`, and `if TYPE_CHECKING:`.
  - `HD006` (MEDIUM): Net-new static verification suppressions (`# type: ignore`, `# noqa`, `# pragma: no cover`, `// @ts-ignore`, `eslint-disable`, `#[allow(...)]`) using real comment tokenization.
  - `HD007` (HIGH): Suspected test-oracle hardcoding (`PYTEST_CURRENT_TEST`, `JEST_WORKER_ID`, `"pytest" in sys.modules`, and fixture/benchmark literal branching).
  - `HD008` (MEDIUM): Public function/class signature mutation in production code with zero test files modified in the diff.
- **AST Downstream Blast-Radius Verifier (`honestdiff.blast_radius`)**:
  - Symbol-accurate 1-hop and 2-hop reverse import graph highlighting downstream modules and `[UNTOUCHED TEST]` suites.
- **Reporters, Demo Mode & CI Integrations**:
  - `honestdiff` and `hdiff` CLI entry points plus instant in-memory `honestdiff demo`.
  - Terminal (`NO_COLOR`-aware), GitHub PR Comment Markdown (`--format markdown`), OASIS SARIF v2.1.0 (`--format sarif`), JSON (`--format json`), and shields.io SVG badge (`--badge`) outputs.
  - Reusable composite GitHub Action (`action.yml`) and `pre-commit` hooks (`.pre-commit-hooks.yaml`).
