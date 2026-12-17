"""Zero-dependency unified diff parser and git before/after snapshot loader."""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

_HUNK_HEADER_RE = re.compile(
    r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@(?:\s?(.*))?$"
)
_DIFF_GIT_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")

_TEST_DIRS: frozenset[str] = frozenset(
    {"test", "tests", "__tests__", "spec", "specs", "e2e"}
)
_TEST_FILE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^test_.*\.py$"),
    re.compile(r"^.*_test\.py$"),
    re.compile(r"^conftest\.py$"),
    re.compile(r"^.*\.(?:test|spec)\.(?:ts|tsx|js|jsx|mjs|cjs)$"),
    re.compile(r"^.*_test\.(?:go|rs)$"),
)


def is_test_path(rel_path: str) -> bool:
    """Return True if a repository-relative path belongs to a test suite."""
    norm = rel_path.replace("\\", "/").lstrip("./")
    posix = PurePosixPath(norm)
    if any(part.lower() in _TEST_DIRS for part in posix.parts[:-1]):
        return True
    name = posix.name
    return any(pat.match(name) for pat in _TEST_FILE_PATTERNS)


def detect_language(rel_path: str) -> str:
    """Classify source language from file extension."""
    suffix = PurePosixPath(rel_path).suffix.lower()
    if suffix in {".py", ".pyi"}:
        return "python"
    if suffix in {".ts", ".tsx", ".mts", ".cts"}:
        return "typescript"
    if suffix in {".js", ".jsx", ".mjs", ".cjs"}:
        return "javascript"
    if suffix == ".rs":
        return "rust"
    if suffix == ".go":
        return "go"
    return "other"


@dataclass(frozen=True)
class DiffLine:
    """A single context, added, or deleted line inside a unified diff hunk."""

    kind: str  # "ctx" | "add" | "del"
    content: str
    old_lineno: int | None
    new_lineno: int | None


@dataclass
class DiffHunk:
    """A unified diff `@@ -old_start,old_count +new_start,new_count @@` hunk."""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    header: str = ""
    lines: list[DiffLine] = field(default_factory=list)


@dataclass
class FilePatch:
    """Parsed unified diff and optional before/after snapshots for a single file."""

    old_path: str | None
    new_path: str | None
    status: str  # "added" | "modified" | "deleted" | "renamed"
    is_binary: bool = False
    hunks: list[DiffHunk] = field(default_factory=list)
    before_source: str | None = None
    after_source: str | None = None

    @property
    def path(self) -> str:
        return self.new_path or self.old_path or "<unknown>"

    @property
    def is_test_file(self) -> bool:
        return is_test_path(self.path)

    @property
    def language(self) -> str:
        return detect_language(self.path)

    @property
    def additions(self) -> int:
        return sum(1 for h in self.hunks for ln in h.lines if ln.kind == "add")

    @property
    def deletions(self) -> int:
        return sum(1 for h in self.hunks for ln in h.lines if ln.kind == "del")

    def added_lines(self) -> list[tuple[int, str]]:
        """Return `(new_lineno, content)` for all added lines across hunks."""
        out: list[tuple[int, str]] = []
        for hunk in self.hunks:
            for ln in hunk.lines:
                if ln.kind == "add" and ln.new_lineno is not None:
                    out.append((ln.new_lineno, ln.content))
        return out

    def deleted_lines(self) -> list[tuple[int, str]]:
        """Return `(old_lineno, content)` for all deleted lines across hunks."""
        out: list[tuple[int, str]] = []
        for hunk in self.hunks:
            for ln in hunk.lines:
                if ln.kind == "del" and ln.old_lineno is not None:
                    out.append((ln.old_lineno, ln.content))
        return out

    def added_line_numbers(self) -> set[int]:
        return {lineno for lineno, _ in self.added_lines()}

    def deleted_line_numbers(self) -> set[int]:
        return {lineno for lineno, _ in self.deleted_lines()}

    def reconstruct_from_hunks(self) -> tuple[str, str]:
        """Reconstruct synthetic `(before_text, after_text)` from hunk lines."""
        before_chunks: list[str] = []
        after_chunks: list[str] = []
        for hunk in self.hunks:
            for ln in hunk.lines:
                if ln.kind in {"ctx", "del"}:
                    before_chunks.append(ln.content)
                if ln.kind in {"ctx", "add"}:
                    after_chunks.append(ln.content)
        before_txt = "\n".join(before_chunks) + ("\n" if before_chunks else "")
        after_txt = "\n".join(after_chunks) + ("\n" if after_chunks else "")
        return (before_txt, after_txt)


@dataclass
class DiffBundle:
    """Collection of parsed file patches and source metadata ready for analysis."""

    source_label: str
    patches: list[FilePatch]
    workspace_root: Path | None = None


def _clean_diff_header_path(raw_header_path: str) -> str | None:
    token = raw_header_path.split("\t", 1)[0].strip()
    if token.startswith('"') and token.endswith('"') and len(token) >= 2:
        token = token[1:-1]
    if token == "/dev/null":
        return None
    if token.startswith(("a/", "b/")):
        return token[2:]
    return token.lstrip("./")


def parse_unified_diff(diff_text: str) -> list[FilePatch]:
    """Parse a git or standard unified diff string into `FilePatch` objects."""
    if not diff_text.strip():
        return []

    patches: list[FilePatch] = []
    current_patch: FilePatch | None = None
    current_hunk: DiffHunk | None = None
    old_cursor = 0
    new_cursor = 0
    pending_old_path: str | None = None
    has_pending_minus = False

    raw_lines = diff_text.splitlines()
    idx = 0
    total = len(raw_lines)

    while idx < total:
        line = raw_lines[idx]

        m_git = _DIFF_GIT_RE.match(line)
        if m_git:
            current_hunk = None
            has_pending_minus = False
            old_p = m_git.group(1)
            new_p = m_git.group(2)
            status = "renamed" if old_p != new_p else "modified"
            current_patch = FilePatch(
                old_path=old_p,
                new_path=new_p,
                status=status,
            )
            patches.append(current_patch)
            idx += 1
            continue

        if current_patch is not None and current_hunk is None:
            if line.startswith("new file mode "):
                current_patch.status = "added"
                current_patch.old_path = None
                idx += 1
                continue
            if line.startswith("deleted file mode "):
                current_patch.status = "deleted"
                current_patch.new_path = None
                idx += 1
                continue
            if line.startswith("rename from "):
                current_patch.old_path = line[len("rename from ") :].strip()
                current_patch.status = "renamed"
                idx += 1
                continue
            if line.startswith("rename to "):
                current_patch.new_path = line[len("rename to ") :].strip()
                current_patch.status = "renamed"
                idx += 1
                continue
            if line.startswith("Binary files ") or line.startswith("GIT binary patch"):
                current_patch.is_binary = True
                idx += 1
                continue

        if line.startswith("--- ") and (
            idx + 1 < total and raw_lines[idx + 1].startswith("+++ ")
        ):
            current_hunk = None
            pending_old_path = _clean_diff_header_path(line[4:])
            has_pending_minus = True
            idx += 1
            continue

        if line.startswith("+++ ") and has_pending_minus:
            has_pending_minus = False
            parsed_new_path = _clean_diff_header_path(line[4:])
            if (
                current_patch is None
                or current_patch.hunks
                or current_patch.is_binary
            ):
                # Standalone unified diff without a preceding `diff --git` line
                if pending_old_path is None:
                    st = "added"
                elif parsed_new_path is None:
                    st = "deleted"
                elif pending_old_path != parsed_new_path:
                    st = "renamed"
                else:
                    st = "modified"
                current_patch = FilePatch(
                    old_path=pending_old_path,
                    new_path=parsed_new_path,
                    status=st,
                )
                patches.append(current_patch)
            else:
                current_patch.old_path = pending_old_path
                current_patch.new_path = parsed_new_path
                if pending_old_path is None:
                    current_patch.status = "added"
                elif parsed_new_path is None:
                    current_patch.status = "deleted"
                elif pending_old_path != parsed_new_path:
                    current_patch.status = "renamed"
            idx += 1
            continue

        m_hunk = _HUNK_HEADER_RE.match(line)
        if m_hunk and current_patch is not None:
            old_start = int(m_hunk.group(1))
            old_count = int(m_hunk.group(2)) if m_hunk.group(2) is not None else 1
            new_start = int(m_hunk.group(3))
            new_count = int(m_hunk.group(4)) if m_hunk.group(4) is not None else 1
            header_ctx = (m_hunk.group(5) or "").strip()
            current_hunk = DiffHunk(
                old_start=old_start,
                old_count=old_count,
                new_start=new_start,
                new_count=new_count,
                header=header_ctx,
            )
            current_patch.hunks.append(current_hunk)
            old_cursor = old_start
            new_cursor = new_start
            idx += 1
            continue

        if current_hunk is not None:
            if line.startswith("\\ No newline at end of file"):
                idx += 1
                continue
            if line.startswith("+"):
                current_hunk.lines.append(
                    DiffLine(
                        kind="add",
                        content=line[1:],
                        old_lineno=None,
                        new_lineno=new_cursor,
                    )
                )
                new_cursor += 1
                idx += 1
                continue
            if line.startswith("-"):
                current_hunk.lines.append(
                    DiffLine(
                        kind="del",
                        content=line[1:],
                        old_lineno=old_cursor,
                        new_lineno=None,
                    )
                )
                old_cursor += 1
                idx += 1
                continue
            if line.startswith(" ") or line == "":
                content = line[1:] if line.startswith(" ") else ""
                current_hunk.lines.append(
                    DiffLine(
                        kind="ctx",
                        content=content,
                        old_lineno=old_cursor,
                        new_lineno=new_cursor,
                    )
                )
                old_cursor += 1
                new_cursor += 1
                idx += 1
                continue
            current_hunk = None

        idx += 1

    # Populate snapshots effortlessly for full-file added/deleted patches
    for patch in patches:
        if patch.is_binary:
            continue
        if patch.status == "added" and patch.after_source is None:
            _, after_txt = patch.reconstruct_from_hunks()
            patch.before_source = ""
            patch.after_source = after_txt
        elif patch.status == "deleted" and patch.before_source is None:
            before_txt, _ = patch.reconstruct_from_hunks()
            patch.before_source = before_txt
            patch.after_source = ""

    return patches


def _try_hydrate_from_disk_and_hunks(patch: FilePatch, workspace_root: Path) -> None:
    """Hydrate full before/after snapshots for standalone patches when workspace file matches pre- or post-image."""
    if patch.is_binary or (patch.before_source is not None and patch.after_source is not None):
        return
    if not patch.hunks:
        return

    # Case 1: Single full-file hunk covering line 1 directly
    if (
        len(patch.hunks) == 1
        and patch.hunks[0].old_start == 1
        and patch.hunks[0].new_start == 1
    ):
        cand_path = workspace_root / patch.path
        if not cand_path.is_file():
            before_txt, after_txt = patch.reconstruct_from_hunks()
            patch.before_source = before_txt
            patch.after_source = after_txt
            return

    target_rel = patch.new_path or patch.old_path
    if not target_rel:
        return
    disk_file = workspace_root / target_rel
    if not disk_file.is_file():
        return
    try:
        disk_text = disk_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    disk_lines = disk_text.splitlines()

    # Check if disk_lines match the post-image (`after`) of all hunks
    matches_after = True
    for hunk in patch.hunks:
        for ln in hunk.lines:
            if ln.new_lineno is not None:
                if ln.new_lineno < 1 or ln.new_lineno > len(disk_lines):
                    matches_after = False
                    break
                if disk_lines[ln.new_lineno - 1] != ln.content:
                    matches_after = False
                    break
        if not matches_after:
            break

    if matches_after:
        patch.after_source = disk_text
        # Reconstruct before_source by reversing hunks from bottom to top
        before_lines = list(disk_lines)
        for hunk in reversed(patch.hunks):
            start_idx = max(0, hunk.new_start - 1)
            end_idx = start_idx + hunk.new_count
            orig_segment = [
                ln.content for ln in hunk.lines if ln.kind in {"ctx", "del"}
            ]
            before_lines[start_idx:end_idx] = orig_segment
        patch.before_source = "\n".join(before_lines) + ("\n" if before_lines else "")
        return

    # Check if disk_lines match the pre-image (`before`) of all hunks
    matches_before = True
    for hunk in patch.hunks:
        for ln in hunk.lines:
            if ln.old_lineno is not None:
                if ln.old_lineno < 1 or ln.old_lineno > len(disk_lines):
                    matches_before = False
                    break
                if disk_lines[ln.old_lineno - 1] != ln.content:
                    matches_before = False
                    break
        if not matches_before:
            break

    if matches_before:
        patch.before_source = disk_text
        after_lines = list(disk_lines)
        for hunk in reversed(patch.hunks):
            start_idx = max(0, hunk.old_start - 1)
            end_idx = start_idx + hunk.old_count
            new_segment = [
                ln.content for ln in hunk.lines if ln.kind in {"ctx", "add"}
            ]
            after_lines[start_idx:end_idx] = new_segment
        patch.after_source = "\n".join(after_lines) + ("\n" if after_lines else "")


def _run_git(repo_root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        check=False,
    )


def find_git_root(start_path: Path) -> Path | None:
    """Locate the enclosing git repository root, or return None if not inside git."""
    target = start_path if start_path.is_dir() else start_path.parent
    try:
        proc = _run_git(target, ["rev-parse", "--show-toplevel"])
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    return Path(proc.stdout.strip()).resolve()


def _git_show_blob(repo_root: Path, spec: str) -> str | None:
    proc = _run_git(repo_root, ["show", spec])
    if proc.returncode != 0:
        return None
    return proc.stdout


def _git_rev_exists(repo_root: Path, rev: str) -> bool:
    proc = _run_git(repo_root, ["rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"])
    return proc.returncode == 0


def _hydrate_git_snapshots(
    repo_root: Path,
    patches: list[FilePatch],
    *,
    before_rev: str | None,
    after_rev: str | None,  # None means working tree on disk; ":0" means git index
) -> None:
    for patch in patches:
        if patch.is_binary:
            continue

        if patch.before_source is None:
            if patch.status == "added" or patch.old_path is None or before_rev is None:
                patch.before_source = ""
            else:
                patch.before_source = _git_show_blob(
                    repo_root, f"{before_rev}:{patch.old_path}"
                )

        if patch.after_source is None:
            if patch.status == "deleted" or patch.new_path is None:
                patch.after_source = ""
            elif after_rev is None:
                disk_path = repo_root / patch.new_path
                if disk_path.is_file():
                    try:
                        patch.after_source = disk_path.read_text(
                            encoding="utf-8", errors="replace"
                        )
                    except OSError:
                        patch.after_source = None
            elif after_rev == ":0":
                patch.after_source = _git_show_blob(repo_root, f":0:{patch.new_path}")
            else:
                patch.after_source = _git_show_blob(
                    repo_root, f"{after_rev}:{patch.new_path}"
                )


def load_diff_bundle(
    target_path: Path,
    *,
    staged: bool = False,
    base_ref: str | None = None,
    rev_range: str | None = None,
    patch_file: str | None = None,
) -> DiffBundle:
    """Collect unified diff and hydrate before/after source snapshots from git or patch input."""
    resolved_target = target_path.resolve()
    workspace_dir = resolved_target if resolved_target.is_dir() else resolved_target.parent
    git_root = find_git_root(workspace_dir)
    effective_root = git_root or workspace_dir

    # Mode 1: Explicit `.diff` / `.patch` file or `-` (stdin)
    if patch_file is not None:
        if patch_file == "-":
            raw_diff = sys.stdin.read()
            label = "patch: <stdin>"
        else:
            p_path = Path(patch_file)
            if not p_path.is_file():
                raise FileNotFoundError(f"Patch file not found: {patch_file}")
            raw_diff = p_path.read_text(encoding="utf-8", errors="replace")
            label = f"patch: {p_path.name}"

        patches = parse_unified_diff(raw_diff)
        for patch in patches:
            _try_hydrate_from_disk_and_hunks(patch, effective_root)
        return DiffBundle(
            source_label=label,
            patches=patches,
            workspace_root=effective_root,
        )

    if git_root is None:
        raise RuntimeError(
            "Target directory is not inside a git repository. Pass `--patch <file>` or run `honestdiff demo`."
        )

    pathspec_args: list[str] = []
    if resolved_target != git_root:
        try:
            rel_sub = resolved_target.relative_to(git_root).as_posix()
            pathspec_args = ["--", rel_sub]
        except ValueError:
            pathspec_args = []

    diff_flags = ["--unified=3", "--no-color", "--no-ext-diff"]

    # Mode 2: `--staged`
    if staged:
        proc = _run_git(git_root, ["diff", "--cached", *diff_flags, *pathspec_args])
        if proc.returncode != 0:
            raise RuntimeError(f"git diff --cached failed: {proc.stderr.strip()}")
        patches = parse_unified_diff(proc.stdout)
        before_r = "HEAD" if _git_rev_exists(git_root, "HEAD") else None
        _hydrate_git_snapshots(git_root, patches, before_rev=before_r, after_rev=":0")
        return DiffBundle(
            source_label="git diff --staged",
            patches=patches,
            workspace_root=git_root,
        )

    # Mode 3: `--rev REV_RANGE` (e.g. `HEAD~1..HEAD` or `main...HEAD`)
    if rev_range is not None:
        proc = _run_git(git_root, ["diff", rev_range, *diff_flags, *pathspec_args])
        if proc.returncode != 0:
            raise RuntimeError(f"git diff {rev_range} failed: {proc.stderr.strip()}")
        patches = parse_unified_diff(proc.stdout)
        before_r = None
        after_r: str | None = "HEAD"
        if "..." in rev_range:
            left, _, right = rev_range.partition("...")
            left = left.strip() or "HEAD"
            right = right.strip() or "HEAD"
            mb = _run_git(git_root, ["merge-base", left, right])
            before_r = mb.stdout.strip() if mb.returncode == 0 and mb.stdout.strip() else left
            after_r = right
        elif ".." in rev_range:
            left, _, right = rev_range.partition("..")
            before_r = left.strip() or "HEAD~1"
            after_r = right.strip() or "HEAD"
        else:
            before_r = rev_range.strip()
            after_r = None
        _hydrate_git_snapshots(git_root, patches, before_rev=before_r, after_rev=after_r)
        return DiffBundle(
            source_label=f"git diff {rev_range}",
            patches=patches,
            workspace_root=git_root,
        )

    # Mode 4: `--base REF` (compare merge-base(REF, HEAD) against working tree)
    if base_ref is not None:
        mb_proc = _run_git(git_root, ["merge-base", base_ref, "HEAD"])
        merge_base = (
            mb_proc.stdout.strip()
            if mb_proc.returncode == 0 and mb_proc.stdout.strip()
            else base_ref
        )
        proc = _run_git(git_root, ["diff", merge_base, *diff_flags, *pathspec_args])
        if proc.returncode != 0:
            raise RuntimeError(f"git diff --base {base_ref} failed: {proc.stderr.strip()}")
        patches = parse_unified_diff(proc.stdout)
        _hydrate_git_snapshots(git_root, patches, before_rev=merge_base, after_rev=None)
        return DiffBundle(
            source_label=f"git diff --base {base_ref}",
            patches=patches,
            workspace_root=git_root,
        )

    # Mode 5: Smart default — working tree + staged vs HEAD; fallback to HEAD~1..HEAD if tree is clean
    if _git_rev_exists(git_root, "HEAD"):
        wt_proc = _run_git(git_root, ["diff", "HEAD", *diff_flags, *pathspec_args])
        if wt_proc.returncode == 0 and wt_proc.stdout.strip():
            patches = parse_unified_diff(wt_proc.stdout)
            _hydrate_git_snapshots(git_root, patches, before_rev="HEAD", after_rev=None)
            return DiffBundle(
                source_label="git diff HEAD (working tree)",
                patches=patches,
                workspace_root=git_root,
            )

        if _git_rev_exists(git_root, "HEAD~1"):
            last_proc = _run_git(
                git_root, ["diff", "HEAD~1..HEAD", *diff_flags, *pathspec_args]
            )
            if last_proc.returncode == 0:
                patches = parse_unified_diff(last_proc.stdout)
                _hydrate_git_snapshots(
                    git_root, patches, before_rev="HEAD~1", after_rev="HEAD"
                )
                return DiffBundle(
                    source_label="git diff HEAD~1..HEAD",
                    patches=patches,
                    workspace_root=git_root,
                )
    else:
        cached_proc = _run_git(
            git_root, ["diff", "--cached", *diff_flags, *pathspec_args]
        )
        if cached_proc.returncode == 0 and cached_proc.stdout.strip():
            patches = parse_unified_diff(cached_proc.stdout)
            _hydrate_git_snapshots(git_root, patches, before_rev=None, after_rev=":0")
            return DiffBundle(
                source_label="git diff --staged (initial commit)",
                patches=patches,
                workspace_root=git_root,
            )

    return DiffBundle(
        source_label="git working tree (clean)",
        patches=[],
        workspace_root=git_root,
    )
