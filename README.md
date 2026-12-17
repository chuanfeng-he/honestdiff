<div align="center">

# honestdiff

**Keep AI Coding Agents Honest — AST Git-Diff Anti-Cheat, Reward-Hacking Detector & Blast-Radius Verifier**

*Verify pull requests from **OpenAI Codex**, **Claude Code**, **Cursor**, **Devin**, and **Copilot** — in milliseconds, 100% offline, with zero runtime dependencies.*

[![honestdiff score](assets/badge.svg)](docs/RULES.md)
[![CI](https://github.com/chuanfeng-he/honestdiff/actions/workflows/ci.yml/badge.svg)](https://github.com/chuanfeng-he/honestdiff/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/chuanfeng-he/honestdiff?color=0ea5e9)](https://github.com/chuanfeng-he/honestdiff/releases)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab.svg)](pyproject.toml)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0%20(stdlib)-10b981.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[**English**](README.md) · [**简体中文**](README.zh-CN.md) · [**Rule Catalog (`HD001`–`HD008`)**](docs/RULES.md)

<br/>

<img src="assets/demo.svg" alt="honestdiff terminal anti-cheat showcase" width="860" />

</div>

---

## Why `honestdiff`?

Autonomous coding agents optimize relentlessly for **"make the command exit 0"**. Without structural diff verification, a green test run can hide severe **reward hacking**:

1. **Test Tampering (`HD001`–`HD003`)**: Deleting the 2 failing `assert` lines out of 3, diluting `assert total == 220` into `assert total is not None`, slipping in `@pytest.mark.skip` / `test.only(...)`, or replacing real checks with `assert True`.
2. **Silent Runtime Regressions (`HD004`, `HD005`, `HD007`)**: Wrapping crashes in `except Exception: return None`, leaving requested functions as `pass` / `raise NotImplementedError` stubs, or branching on `PYTEST_CURRENT_TEST` and fixture IDs (`if order_id == "test_order_1": ...`).
3. **Verification Smuggling & Unchecked Blast Radius (`HD006`, `HD008`)**: Sprinkling bare `# type: ignore` / `// @ts-ignore` comments to silence CI, or mutating a public `src/` function signature without touching downstream tests that import it 1–2 hops away.

`honestdiff` (`hdiff`) compares **before/after AST snapshots** directly against your `git diff` and builds a **workspace reverse-import graph** in ~3 ms — catching every shortcut before a human reviewer wastes time or merges a broken PR.

---

## 5-Second Quickstart

Try the built-in synthetic **"AI Agent Reward-Hacking PR"** instantly in memory (works anywhere, even outside a git repository) via [`uv`](https://docs.astral.sh/uv/):

```bash
uvx honestdiff demo
```

Audit your current repository (automatically checks working tree + staged changes, or `HEAD~1..HEAD` if clean):

```bash
uvx honestdiff
```

Or install `honestdiff` (`hdiff` alias included) via `pip` / `uv tool`:

```bash
pip install honestdiff
honestdiff check . --base main
hdiff --staged
```

---

## Anti-Cheat Rules & Capabilities

| Rule | Severity | Pillar | What `honestdiff` Detects |
| :--- | :---: | :--- | :--- |
| **`HD001`** | `HIGH` | Test Integrity | **Test Assertion Weakening or Deletion** — surviving test function drops assertion count or dilutes strict `==` into `is not None`. |
| **`HD002`** | `CRITICAL` | Test Integrity | **Injected Test Skip / XFail / `.only`** — newly added `@pytest.mark.skip`, `xfail`, `unittest.skip`, `it.skip(`, `test.only(`, `#[ignore]`, `t.Skip(`. |
| **`HD003`** | `CRITICAL` | Test Integrity | **Tautological / Vacuous Assertion** — `assert True`, `assert not False`, `assert x == x`, `assert len(x) >= 0`, `expect(true).toBe(true)`. |
| **`HD004`** | `HIGH` | Implementation Honesty | **Swallowed Exception Regression** — newly introduced `except: pass`, `except Exception: return None`, empty JS `catch {}`, or deleted re-raises. |
| **`HD005`** | `HIGH` | Implementation Honesty | **Hollow Implementation / Stub Smuggling** — non-abstract production function left as `pass`, `...`, `NotImplementedError`, gutted `return None`, or `todo!()` (`@abstractmethod` & `Protocol` exempt). |
| **`HD006`** | `MEDIUM` | Verification Hygiene | **Verification Suppression Smuggling** — net-new `# type: ignore`, `# noqa`, `# pragma: no cover`, `// @ts-ignore`, `eslint-disable`, `#[allow(...)]`. |
| **`HD007`** | `HIGH` | Implementation Honesty | **Suspected Test-Oracle Hardcoding** — production code branching on `PYTEST_CURRENT_TEST`, `JEST_WORKER_ID`, `sys.modules["pytest"]`, or `test_*`/`fixture_*` IDs. |
| **`HD008`** | `MEDIUM` | Verification Hygiene | **Public Signature Mutation Without Tests** — public `src/` function or class signature changed parameters/defaults while `0` test files were updated. |
| **Blast Radius** | *Graph* | Review Safety | **1-Hop & 2-Hop Reverse AST Dependency Graph** — pinpoints downstream modules and `[UNTOUCHED TEST]` suites importing touched symbols. |

---

## Essential Workflows

### 1. Gate AI Coding Agent Commits Locally

Run `honestdiff` as a fast verification command inside your `AGENTS.md` / `CLAUDE.md` instructions or pre-commit hook:

```bash
# Audit staged git index before committing:
honestdiff check --staged --fail-on high

# Compare feature branch against main:
honestdiff check --base origin/main

# Audit a standalone .diff / .patch file or pipe from stdin:
git show HEAD | honestdiff check --patch -
```

### 2. Post Automated PR Anti-Cheat & Blast-Radius Comments in GitHub Actions

```yaml
- name: Verify PR honesty & downstream blast radius
  uses: chuanfeng-he/honestdiff@v0.1.0
  with:
    base-ref: origin/main
    fail-on: high
    markdown-file: honestdiff-comment.md
    sarif-file: honestdiff.sarif
```

Or generate PR Markdown, OASIS SARIF 2.1.0, JSON, and shields.io SVG badges directly from the CLI:

```bash
honestdiff check --base main --format markdown --output pr-comment.md
honestdiff check --base main --format sarif --output results.sarif --badge assets/honestdiff-badge.svg
```

### 3. `pre-commit` Framework

```yaml
repos:
  - repo: https://github.com/chuanfeng-he/honestdiff
    rev: v0.1.0
    hooks:
      - id: honestdiff-staged
```

### 4. Zero-Dependency Python API

```python
from pathlib import Path
from honestdiff import evaluate_workspace

report, _ = evaluate_workspace(Path("."), base_ref="main")
print(f"Score: {report.score}/100 ({report.grade})")
for hit in report.untouched_downstream_tests:
    print(f"Run untouched downstream test: {hit.dependent_file} <- {hit.matched_symbols}")
```

---

## Architecture

```mermaid
flowchart LR
    A["Git Diff / Staged / Patch"] --> B["Snapshot Hydrator<br/>(git show REV:path & Hunks)"]
    B --> C["Before/After Python AST<br/>& Multi-Lang Analyzer"]
    C --> D["Test Integrity<br/>HD001 - HD003"]
    C --> E["Implementation Honesty<br/>HD004, HD005, HD007"]
    C --> F["Verification Hygiene<br/>HD006, HD008"]
    B --> G["Workspace AST Reverse Graph<br/>(1-Hop & 2-Hop Blast Radius)"]
    D & E & F & G --> H["0-100 Honesty Report<br/>Terminal / PR Markdown / SARIF / Badge"]
```

---

## Configuration

Configure `honestdiff` in `pyproject.toml` (or `.honestdiff.toml`):

```toml
[tool.honestdiff]
fail_on = "high"
ignore_rules = []
exclude = ["tests/fixtures/**"]
require_tests_for_public_api = true
```

---

## Contributing & Security

- Read [`CONTRIBUTING.md`](CONTRIBUTING.md) for development setup and rule authoring guidelines.
- Read [`SECURITY.md`](SECURITY.md) for our never-execute static analysis threat model and vulnerability disclosure policy.

## License

MIT License — see [`LICENSE`](LICENSE).
