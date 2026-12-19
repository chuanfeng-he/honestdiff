"""Zero-dependency configuration loader for honestdiff (`pyproject.toml` / `.honestdiff.toml`)."""

from __future__ import annotations

import fnmatch
import importlib
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class HonestDiffConfig:
    """Resolved workspace configuration for honestdiff."""

    fail_on: str = "high"
    ignore_rules: frozenset[str] = field(default_factory=frozenset)
    exclude: tuple[str, ...] = ()
    require_tests_for_public_api: bool = True

    def is_path_excluded(self, rel_path: str) -> bool:
        norm = rel_path.replace("\\", "/").lstrip("./")
        return any(fnmatch.fnmatch(norm, pattern) for pattern in self.exclude)


def _loads_toml(raw: str) -> dict[str, Any]:
    module_name = "tomllib" if sys.version_info >= (3, 11) else "tomli"
    toml_mod = importlib.import_module(module_name)
    data = toml_mod.loads(raw)
    return data if isinstance(data, dict) else {}


def load_config(workspace_root: Path | None) -> HonestDiffConfig:
    """Load `[tool.honestdiff]` from `pyproject.toml` or standalone `.honestdiff.toml`."""
    if workspace_root is None:
        return HonestDiffConfig()

    section: dict[str, Any] = {}
    dedicated = workspace_root / ".honestdiff.toml"
    pyproject = workspace_root / "pyproject.toml"

    if dedicated.is_file():
        try:
            section = _loads_toml(dedicated.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            section = {}
    elif pyproject.is_file():
        try:
            data = _loads_toml(pyproject.read_text(encoding="utf-8", errors="replace"))
            tool_tbl = data.get("tool")
            if isinstance(tool_tbl, dict) and isinstance(tool_tbl.get("honestdiff"), dict):
                section = tool_tbl["honestdiff"]
        except (OSError, ValueError):
            section = {}

    if not section:
        return HonestDiffConfig()

    fail_on_raw = str(section.get("fail_on", "high")).strip().lower()
    if fail_on_raw not in {"critical", "high", "medium", "low", "none"}:
        fail_on_raw = "high"

    raw_ignore = section.get("ignore_rules", [])
    ignore_set: set[str] = set()
    if isinstance(raw_ignore, list):
        for item in raw_ignore:
            if isinstance(item, str) and item.strip():
                ignore_set.add(item.strip().upper())

    raw_exclude = section.get("exclude", [])
    exclude_list: list[str] = []
    if isinstance(raw_exclude, list):
        for item in raw_exclude:
            if isinstance(item, str) and item.strip():
                exclude_list.append(item.strip())

    req_tests = bool(section.get("require_tests_for_public_api", True))

    return HonestDiffConfig(
        fail_on=fail_on_raw,
        ignore_rules=frozenset(ignore_set),
        exclude=tuple(exclude_list),
        require_tests_for_public_api=req_tests,
    )
