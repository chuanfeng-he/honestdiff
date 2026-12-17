# Contributing to `honestdiff`

Thank you for helping keep AI-generated pull requests honest, reviewable, and verifiable!

## Development Setup

Clone the repository and install in editable mode with development extras (`Python >=3.10`):

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

## Quality Gates

Every pull request must pass all four checks with zero warnings or errors:

1. **Ruff Lint**:
   ```bash
   ruff check src tests
   ```
2. **Strict Static Typing**:
   ```bash
   mypy --strict --python-version 3.10 src tests
   ```
3. **Unit, Git Integration & Self-Dogfood Suite**:
   ```bash
   pytest -v
   ```
4. **CLI Smoke & Self-Audit**:
   ```bash
   honestdiff demo --no-color
   honestdiff check . --fail-on low --no-color
   ```

## Authoring New Anti-Cheat Rules

1. Register rule metadata (`RuleMeta`, severity, category, CWE) in `src/honestdiff/models.py` (`RULE_CATALOG`).
2. Prefer before/after AST structural comparison in `src/honestdiff/ast_anti_cheat.py` over naive line regexes whenever Python snapshots are available, paired with clean hunk-level fallbacks for standalone patches and JS/TS/Rust/Go diffs.
3. Add positive detection tests **and** false-positive immunity tests (e.g., `@abc.abstractmethod`, `typing.Protocol`, string literals) in `tests/`.
4. Document the rule, bad diff example, and honest fix in `docs/RULES.md`.
