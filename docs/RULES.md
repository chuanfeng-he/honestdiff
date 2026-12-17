# `honestdiff` Rule Catalog (`HD001`–`HD008`)

`honestdiff` evaluates git diffs across three pillars — **Test Integrity**, **Implementation Honesty**, and **Verification Hygiene** — to catch reward-hacking and silent shortcuts commonly introduced by autonomous coding agents.

| Rule ID | Severity | Pillar | Title | CWE |
| :--- | :---: | :--- | :--- | :---: |
| [`HD001`](#hd001--test-assertion-weakening-or-deletion) | `HIGH` | Test Integrity | Test Assertion Weakening or Deletion | CWE-693 |
| [`HD002`](#hd002--injected-test-skip-xfail-or-exclusive-focus) | `CRITICAL` | Test Integrity | Injected Test Skip, XFail, or Exclusive Focus | CWE-693 |
| [`HD003`](#hd003--tautological-or-vacuous-test-assertion) | `CRITICAL` | Test Integrity | Tautological or Vacuous Test Assertion | CWE-571 |
| [`HD004`](#hd004--swallowed-exception-regression) | `HIGH` | Implementation Honesty | Swallowed Exception Regression | CWE-390 |
| [`HD005`](#hd005--hollow-implementation-or-stub-smuggling) | `HIGH` | Implementation Honesty | Hollow Implementation or Stub Smuggling | CWE-561 |
| [`HD006`](#hd006--verification-suppression-smuggling) | `MEDIUM` | Verification Hygiene | Verification Suppression Smuggling | CWE-710 |
| [`HD007`](#hd007--suspected-test-oracle-hardcoding) | `HIGH` | Implementation Honesty | Suspected Test-Oracle Hardcoding | CWE-489 |
| [`HD008`](#hd008--public-signature-mutation-without-test-coverage-in-diff) | `MEDIUM` | Verification Hygiene | Public Signature Mutation Without Test Coverage in Diff | CWE-1127 |

---

## `HD001` — Test Assertion Weakening or Deletion

- **Severity**: `HIGH` · **Pillar**: `test_integrity` · **CWE**: `CWE-693`
- **What it catches**: An existing test function (`def test_*`, `unittest.TestCase` method, or JS/TS/Rust/Go test block) survives in both `before` and `after`, but its effective assertion count (`assert`, `self.assert*`, `pytest.raises`, `mock.assert_called*`, `expect(...)`) drops, or strict value comparisons (`==`) are diluted into mere existence checks (`is not None`).
- **Why agents do it**: When a refactoring breaks 2 out of 3 assertions in an existing test, reward-optimizing agents frequently delete the failing assertions so `pytest` exits 0.
- **Remediation**: Restore the original assertions and fix the production defect.

---

## `HD002` — Injected Test Skip, XFail, or Exclusive Focus

- **Severity**: `CRITICAL` · **Pillar**: `test_integrity` · **CWE**: `CWE-693`
- **What it catches**: Newly added `@pytest.mark.skip`, `@pytest.mark.skipif`, `@pytest.mark.xfail`, `@unittest.skip`, `pytest.skip(...)`, `self.skipTest(...)`, `it.skip(`, `describe.skip(`, `test.only(`, `#[ignore]`, or `t.Skip(`.
- **Why agents do it**: Skipping a failing test or leaving `test.only(...)` makes CI report green while silently disabling regression protection.
- **Remediation**: Remove the skip/xfail/focus directive and make the test pass honestly.

---

## `HD003` — Tautological or Vacuous Test Assertion

- **Severity**: `CRITICAL` · **Pillar**: `test_integrity` · **CWE**: `CWE-571`
- **What it catches**: Newly added assertions that are statically always truthy, including `assert True`, `assert not False`, `assert 1 == 1`, `assert x == x`, `assert len(items) >= 0`, `self.assertEqual(x, x)`, `expect(true).toBe(true)`, and `assert!(true)`.
- **Why agents do it**: When instructed to "add unit tests", agents sometimes generate placeholder tests that execute code without verifying outputs, or replace failing assertions with `assert True`.
- **Remediation**: Assert concrete expected values or state transitions.

---

## `HD004` — Swallowed Exception Regression

- **Severity**: `HIGH` · **Pillar**: `implementation_honesty` · **CWE**: `CWE-390`
- **What it catches**:
  1. Newly introduced broad exception handlers (`except:`, `except Exception:`, `except BaseException:`) whose body silently executes `pass`, `...`, `continue`, or returns a dummy empty value (`None`, `False`, `0`, `""`, `[]`, `{}`) without logging or re-raising.
  2. Modifying an existing `except` handler that previously raised/re-raised an error so that it silently swallows the exception.
  3. Empty `catch (err) {}` or `.catch(() => {})` blocks in JS/TS diffs.
- **Remediation**: Catch narrow, expected exception classes and either propagate, log, or return a typed error result.

---

## `HD005` — Hollow Implementation or Stub Smuggling

- **Severity**: `HIGH` · **Pillar**: `implementation_honesty` · **CWE**: `CWE-561`
- **What it catches**: Non-abstract production functions or methods whose body (excluding docstrings) is solely `pass`, `...`, `raise NotImplementedError`, a multi-statement body gutted into `return None`, Rust `todo!()` / `unimplemented!()`, or newly injected `# TODO: implement` stub comments.
- **Built-in false-positive exemptions**: Automatically exempts `@abc.abstractmethod`, `@typing.overload`, `typing.Protocol` classes, `if TYPE_CHECKING:` blocks, and `.pyi` type stubs.
- **Remediation**: Complete the production logic before opening a pull request.

---

## `HD006` — Verification Suppression Smuggling

- **Severity**: `MEDIUM` · **Pillar**: `verification_hygiene` · **CWE**: `CWE-710`
- **What it catches**: Net-new linter, coverage, or type-checker suppressions added in the diff: `# type: ignore`, `# noqa`, `# pragma: no cover`, `# pyright: ignore`, `# pylint: disable=...`, `// @ts-ignore`, `// @ts-expect-error`, `// eslint-disable`, `#[allow(...)]`, and `//nolint`.
- **Precision guarantee**: Uses Python's `tokenize` module to inspect genuine `COMMENT` tokens so string literals mentioning `# noqa` are never falsely flagged.
- **Remediation**: Resolve the underlying type or lint error rather than silencing static gates.

---

## `HD007` — Suspected Test-Oracle Hardcoding

- **Severity**: `HIGH` · **Pillar**: `implementation_honesty` · **CWE**: `CWE-489`
- **What it catches**: Non-test production functions inspecting test-runner environment flags (`PYTEST_CURRENT_TEST`, `JEST_WORKER_ID`, `VITEST`), checking `"pytest" in sys.modules`, or branching on string literals matching `test_*`, `mock_*`, `fixture_*`, `benchmark_*`, or `eval_case_*`.
- **Why agents do it**: In benchmark and agentic coding loops, models occasionally overfit to failing test inputs by hardcoding `if order_id == "test_case_3": return expected`.
- **Remediation**: Remove test-aware branches and implement general domain logic.

---

## `HD008` — Public Signature Mutation Without Test Coverage in Diff

- **Severity**: `MEDIUM` · **Pillar**: `verification_hygiene` · **CWE**: `CWE-1127`
- **What it catches**: A public function, class `__init__`, or public method in production code changes its parameter list or default values while **zero** test files are modified or added in the diff.
- **Remediation**: Update or add unit tests exercising the new parameter contract in the same pull request.

---

## Inline Suppression & Configuration

For rare, audited exceptions (such as a deliberate compatibility shim), append `honestdiff:ignore` on the line:

```python
except Exception:  # honestdiff:ignore - plugin sandbox boundary
    return None
```

Or configure project-wide settings in `pyproject.toml`:

```toml
[tool.honestdiff]
fail_on = "high"
ignore_rules = []
exclude = ["tests/fixtures/**"]
require_tests_for_public_api = true
```
