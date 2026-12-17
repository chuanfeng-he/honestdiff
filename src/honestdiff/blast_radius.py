"""Workspace AST reverse-dependency and downstream test blast-radius analyzer."""

from __future__ import annotations

import ast
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from honestdiff.ast_anti_cheat import path_to_module_name
from honestdiff.diff_parser import FilePatch, is_test_path
from honestdiff.models import BlastRadiusHit, SymbolTouch

_IGNORED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".venv",
        "venv",
        "env",
        "ENV",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".nox",
        "node_modules",
        "build",
        "dist",
    }
)


@dataclass
class _ParsedWorkspaceModule:
    rel_path: str
    module_names: tuple[str, ...]
    package_parts: tuple[str, ...]
    is_test: bool
    raw_imports: list[tuple[int, str | None, list[str]]] = field(default_factory=list)
    referenced_attrs: set[str] = field(default_factory=set)


def _compute_module_aliases(rel_path: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return `(candidate_module_names, current_package_parts)` for a `.py` file."""
    norm = rel_path.replace("\\", "/").lstrip("./")
    posix = PurePosixPath(norm)
    raw_parts = list(posix.parts)
    if not raw_parts:
        return ((), ())

    def parts_to_mod_and_pkg(parts: list[str]) -> tuple[str, tuple[str, ...]]:
        working = list(parts)
        stem = working[-1]
        if stem.endswith(".py"):
            stem = stem[:-3]
        elif stem.endswith(".pyi"):
            stem = stem[:-4]
        working[-1] = stem
        if stem == "__init__":
            pkg = tuple(working[:-1])
            return (".".join(pkg), pkg)
        pkg = tuple(working[:-1])
        return (".".join(working), pkg)

    primary = path_to_module_name(norm)
    raw_mod, raw_pkg = parts_to_mod_and_pkg(raw_parts)

    if raw_parts[0] in {"src", "lib"} and len(raw_parts) > 1:
        stripped_mod, stripped_pkg = parts_to_mod_and_pkg(raw_parts[1:])
        aliases = tuple(dict.fromkeys(m for m in (stripped_mod, raw_mod, primary) if m))
        return (aliases, stripped_pkg)

    aliases = tuple(dict.fromkeys(m for m in (primary, raw_mod) if m))
    return (aliases, raw_pkg)


def _resolve_relative_import(
    pkg_parts: Sequence[str],
    level: int,
    module: str | None,
) -> str:
    if level <= 0:
        return module or ""
    up = level - 1
    base = list(pkg_parts[: len(pkg_parts) - up]) if up <= len(pkg_parts) else []
    if module:
        base.extend(module.split("."))
    return ".".join(p for p in base if p)


def _parse_module_imports(rel_path: str, source: str) -> _ParsedWorkspaceModule | None:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None

    aliases, pkg_parts = _compute_module_aliases(rel_path)
    mod_record = _ParsedWorkspaceModule(
        rel_path=rel_path,
        module_names=aliases,
        package_parts=pkg_parts,
        is_test=is_test_path(rel_path),
    )

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod_record.raw_imports.append((0, alias.name, ["<module>"]))
        elif isinstance(node, ast.ImportFrom):
            imported_names = [alias.name for alias in node.names]
            mod_record.raw_imports.append((node.level, node.module, imported_names))
        elif isinstance(node, ast.Attribute):
            mod_record.referenced_attrs.add(node.attr)
        elif isinstance(node, ast.Name):
            mod_record.referenced_attrs.add(node.id)

    return mod_record


def _collect_workspace_sources(
    workspace_root: Path | None,
    virtual_files: Mapping[str, str] | None,
) -> dict[str, str]:
    if virtual_files is not None:
        return {
            k.replace("\\", "/").lstrip("./"): v
            for k, v in virtual_files.items()
            if k.endswith(".py")
        }

    if workspace_root is None or not workspace_root.is_dir():
        return {}

    sources: dict[str, str] = {}
    root_resolved = workspace_root.resolve()
    for dirpath, dirnames, filenames in os.walk(root_resolved):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in _IGNORED_DIRS and not d.endswith(".egg-info")
        )
        for fname in sorted(filenames):
            if not fname.endswith(".py"):
                continue
            abs_file = Path(dirpath) / fname
            try:
                rel = abs_file.relative_to(root_resolved).as_posix()
                if abs_file.stat().st_size > 1_000_000:
                    continue
                sources[rel] = abs_file.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
    return sources


def analyze_blast_radius(
    patches: Sequence[FilePatch],
    symbols_touched: Sequence[SymbolTouch],
    *,
    workspace_root: Path | None = None,
    virtual_files: Mapping[str, str] | None = None,
) -> list[BlastRadiusHit]:
    """Build workspace reverse-import AST graph and report downstream modules & tests impacted by the diff."""
    py_patches = [p for p in patches if p.language == "python" and not p.is_binary]
    if not py_patches:
        return []

    sources = _collect_workspace_sources(workspace_root, virtual_files)
    # Overlay post-diff `after_source` for modified/added patches so uncommitted edits are reflected accurately
    for patch in py_patches:
        norm_p = patch.path.replace("\\", "/").lstrip("./")
        if patch.status == "deleted":
            sources.pop(norm_p, None)
        elif patch.after_source is not None:
            sources[norm_p] = patch.after_source

    if not sources:
        return []

    parsed_modules: dict[str, _ParsedWorkspaceModule] = {}
    module_name_to_path: dict[str, str] = {}

    for rel_path, src in sorted(sources.items()):
        parsed = _parse_module_imports(rel_path, src)
        if parsed is None:
            continue
        parsed_modules[rel_path] = parsed
        for m_alias in parsed.module_names:
            module_name_to_path.setdefault(m_alias, rel_path)

    all_diff_paths = {
        p.path.replace("\\", "/").lstrip("./") for p in patches if not p.is_binary
    }

    # Map touched file path -> touched top-level exported symbols
    touched_symbols_by_file: dict[str, set[str]] = {}
    for patch in py_patches:
        norm_p = patch.path.replace("\\", "/").lstrip("./")
        touched_symbols_by_file.setdefault(norm_p, set())
        # Register module aliases even for deleted or newly added files
        aliases, _ = _compute_module_aliases(norm_p)
        for m_alias in aliases:
            module_name_to_path.setdefault(m_alias, norm_p)

    for touch in symbols_touched:
        norm_p = touch.file_path.replace("\\", "/").lstrip("./")
        top_sym = touch.symbol_name.split(".", 1)[0]
        touched_symbols_by_file.setdefault(norm_p, set()).add(top_sym)

    # Resolve normalized edges: importer_path -> target_path -> set of imported symbol names
    resolved_edges: dict[str, dict[str, set[str]]] = {}
    for rel_path, mod in parsed_modules.items():
        edges_for_mod: dict[str, set[str]] = {}
        for level, raw_target, names in mod.raw_imports:
            target_dotted = (
                _resolve_relative_import(mod.package_parts, level, raw_target)
                if level > 0
                else (raw_target or "")
            )

            # Check `from pkg import submod` where `pkg.submod` is a workspace module
            for sym_name in names:
                submod_cand = (
                    f"{target_dotted}.{sym_name}" if target_dotted else sym_name
                )
                if submod_cand in module_name_to_path:
                    t_path = module_name_to_path[submod_cand]
                    if t_path != rel_path:
                        edges_for_mod.setdefault(t_path, set()).add("<module>")
                elif target_dotted in module_name_to_path:
                    t_path = module_name_to_path[target_dotted]
                    if t_path != rel_path:
                        edges_for_mod.setdefault(t_path, set()).add(sym_name)

        if edges_for_mod:
            resolved_edges[rel_path] = edges_for_mod

    hits: list[BlastRadiusHit] = []
    hop1_impacted_files: set[str] = set()
    recorded_dependents: set[str] = set()

    # Pass 1: Direct (1-hop) dependents of touched Python modules
    for dep_path, dep_targets in sorted(resolved_edges.items()):
        dep_mod = parsed_modules[dep_path]
        for touched_file, touched_syms in sorted(touched_symbols_by_file.items()):
            if dep_path == touched_file or touched_file not in dep_targets:
                continue
            imported_syms = dep_targets[touched_file]

            matched: list[str] = []
            if not touched_syms:
                # Module-level change (constants, top-level statements, or file deletion)
                matched = sorted(imported_syms)
            else:
                direct_overlap = sorted(touched_syms & imported_syms)
                if direct_overlap:
                    matched = direct_overlap
                elif "*" in imported_syms or "<module>" in imported_syms:
                    attr_overlap = sorted(touched_syms & dep_mod.referenced_attrs)
                    matched = attr_overlap if attr_overlap else ["<module>"]

            if matched:
                recorded_dependents.add(dep_path)
                if not dep_mod.is_test:
                    hop1_impacted_files.add(dep_path)
                hits.append(
                    BlastRadiusHit(
                        dependent_file=dep_path,
                        is_test_file=dep_mod.is_test,
                        imported_from=touched_file,
                        matched_symbols=tuple(matched),
                        in_diff=(dep_path in all_diff_paths),
                        hop=1,
                    )
                )
                break

    # Pass 2: Transitive (2-hop) dependents importing 1-hop impacted non-test modules
    if hop1_impacted_files:
        for dep_path, dep_targets in sorted(resolved_edges.items()):
            if dep_path in recorded_dependents or dep_path in touched_symbols_by_file:
                continue
            dep_mod = parsed_modules[dep_path]
            for mid_file in sorted(hop1_impacted_files):
                if mid_file in dep_targets:
                    hop2_syms = sorted(dep_targets[mid_file])
                    recorded_dependents.add(dep_path)
                    hits.append(
                        BlastRadiusHit(
                            dependent_file=dep_path,
                            is_test_file=dep_mod.is_test,
                            imported_from=mid_file,
                            matched_symbols=tuple(hop2_syms[:4]),
                            in_diff=(dep_path in all_diff_paths),
                            hop=2,
                        )
                    )
                    break

    hits.sort(
        key=lambda h: (
            h.hop,
            0 if (h.is_test_file and not h.in_diff) else (1 if h.is_test_file else 2),
            h.dependent_file,
        )
    )
    return hits
