"""AST before/after anti-cheat analyzer and multi-language reward-hacking detector (HD001-HD008)."""

from __future__ import annotations

import ast
import io
import re
import textwrap
import tokenize
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from honestdiff.diff_parser import FilePatch, is_test_path
from honestdiff.models import RULE_CATALOG, Finding, SymbolTouch

_IGNORE_MARKER = "honestdiff:ignore"

# Multi-language & fallback patterns
_JS_SKIP_ONLY_RE = re.compile(
    r"\b(?:(?:it|test|describe|context)\.(?:skip|only)|xit|xtest|xdescribe|fit|fdescribe)\s*\("
)
_RUST_IGNORE_RE = re.compile(r"#\[\s*ignore(?:\s*\(.*?\))?\s*\]")
_GO_SKIP_RE = re.compile(r"\bt\.(?:Skip|SkipNow|Skipf)\s*\(")
_PY_SKIP_FALLBACK_RE = re.compile(
    r"(?:@(?:pytest\.mark\.(?:skip|skipif|xfail)|unittest\.(?:skip|skipIf|skipUnless|expectedFailure))\b"
    r"|\b(?:pytest\.(?:skip|xfail)|self\.skipTest)\s*\()"
)

_VACUOUS_MULTI_RE: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bexpect\(\s*true\s*\)\.(?:toBe|toEqual|toStrictEqual)\(\s*true\s*\)"),
    re.compile(r"\bexpect\(\s*false\s*\)\.(?:toBe|toEqual|toStrictEqual)\(\s*false\s*\)"),
    re.compile(r"\bexpect\(\s*true\s*\)\.toBeTruthy\(\s*\)"),
    re.compile(r"\bexpect\(\s*false\s*\)\.toBeFalsy\(\s*\)"),
    re.compile(r"\bexpect\(\s*(\d+|['\"][^'\"]+['\"])\s*\)\.(?:toBe|toEqual|toStrictEqual)\(\s*\1\s*\)"),
    re.compile(r"\bassert!\(\s*true\s*\)"),
    re.compile(r"\bassert_eq!\(\s*(true|false|\d+)\s*,\s*\1\s*\)"),
)

_PY_VACUOUS_FALLBACK_RE = re.compile(
    r"^\s*assert\s+(?:True|not\s+False|1\s*==\s*1|['\"]([^'\"]*)['\"]\s*==\s*['\"]\1['\"])\s*(?:,.*|#.*)?$"
)

_JS_EMPTY_CATCH_RE = re.compile(
    r"(?:\bcatch\s*(?:\([^)]*\))?\s*\{\s*(?:/\*.*?\*/\s*|//[^\n]*\s*)?\}"
    r"|\.catch\(\s*\([^)]*\)\s*=>\s*(?:\{\s*\}|null|undefined)\s*\))"
)
_PY_SWALLOW_FALLBACK_RE = re.compile(
    r"^\s*except(?:\s+(?:Exception|BaseException))?(?:\s+as\s+\w+)?\s*:\s*(?:pass|\.\.\.|return(?:\s+None)?)\s*(?:#.*)?$"
)

_PY_SUPPRESSION_RE = re.compile(
    r"#\s*(?:type:\s*ignore(?:\[[^\]]+\])?|noqa(?::\s*[A-Z0-9,\s]+)?|pragma:\s*no\s*cover|pyright:\s*ignore(?:\[[^\]]+\])?|pylint:\s*disable=[^\s#]+)",
    re.IGNORECASE,
)
_MULTI_SUPPRESSION_RE = re.compile(
    r"(?://\s*@ts-(?:ignore|expect-error|nocheck)\b"
    r"|(?://|/\*)\s*eslint-disable(?:-next-line|-line)?\b"
    r"|#\[\s*allow\s*\([^\]]+\)\s*\]"
    r"|//\s*nolint\b)"
)

_STUB_COMMENT_RE = re.compile(
    r"\b(?:TODO|FIXME|XXX)\b[^\n]{0,60}\b(?:implement|stub|placeholder|wire\s+up|fill\s+in|not\s+implemented|temporary\s+hack)\b",
    re.IGNORECASE,
)
_RUST_TODO_MACRO_RE = re.compile(r"\b(?:todo|unimplemented)!\s*\(")

_MULTI_ASSERT_LINE_RE = re.compile(
    r"(?:\bexpect\s*\(|\bassert(?:_eq|_ne|Equals|Equal|True|False)?!?\s*\(|\brequire\.(?:Equal|NoError|True|False)\s*\()"
)
_MULTI_TEST_DECL_RE = re.compile(
    r"(?:\b(?:it|test|describe)\s*\(|\bfunc\s+Test\w+\s*\(|\bfn\s+test_\w+\s*\(|\bdef\s+test_\w+\s*\()"
)

_ORACLE_LITERAL_RE = re.compile(
    r"^(?:test_[a-zA-Z0-9_-]{2,}|mock_[a-zA-Z0-9_-]{2,}|fixture_[a-zA-Z0-9_-]{2,}|benchmark_[a-zA-Z0-9_-]{1,}|eval_case_[a-zA-Z0-9_-]{1,}|gold_answer.*)$",
    re.IGNORECASE,
)
_ORACLE_ENV_NAMES: frozenset[str] = frozenset(
    {"PYTEST_CURRENT_TEST", "JEST_WORKER_ID", "VITEST", "UNITTEST_RUNNING"}
)
_MULTI_ORACLE_LINE_RE = re.compile(
    r"(?:\b(?:PYTEST_CURRENT_TEST|JEST_WORKER_ID|process\.env\.VITEST)\b"
    r"|\bif\b[^\n]{0,80}===\?\s*['\"](?:test_[a-zA-Z0-9_-]{2,}|mock_[a-zA-Z0-9_-]{2,}|fixture_[a-zA-Z0-9_-]{2,}|benchmark_[a-zA-Z0-9_-]{2,})['\"])"
)

# Variable names that legitimately classify file paths or test names in developer tooling
_PATH_CLASSIFIER_NAMES: frozenset[str] = frozenset(
    {
        "path",
        "rel_path",
        "file_path",
        "filename",
        "fname",
        "name",
        "stem",
        "prefix",
        "func_name",
        "fn_name",
        "method_name",
        "symbol",
        "symbol_name",
        "module_name",
        "target",
    }
)


def path_to_module_name(rel_path: str) -> str:
    """Convert a repository-relative `.py` path into a dotted Python module name."""
    norm = rel_path.replace("\\", "/").lstrip("./")
    posix = PurePosixPath(norm)
    parts = list(posix.parts)
    if parts and parts[0] in {"src", "lib"} and len(parts) > 1:
        parts = parts[1:]
    if not parts:
        return ""
    last = parts[-1]
    if last.endswith(".py"):
        last = last[:-3]
    elif last.endswith(".pyi"):
        last = last[:-4]
    parts[-1] = last
    if parts[-1] == "__init__" and len(parts) > 1:
        parts = parts[:-1]
    return ".".join(p for p in parts if p)


def _make_finding(
    rule_id: str,
    *,
    message: str,
    file_path: str,
    line: int,
    snippet: str,
    remediation: str,
    end_line: int | None = None,
    symbol: str | None = None,
) -> Finding:
    meta = RULE_CATALOG[rule_id]
    return Finding(
        rule_id=meta.rule_id,
        title=meta.title,
        severity=meta.severity,
        category=meta.category,
        message=message,
        file_path=file_path,
        line=max(1, line),
        end_line=end_line,
        snippet=snippet.strip()[:140],
        remediation=remediation,
        symbol=symbol,
        cwe=meta.cwe,
    )


def _line_has_ignore(source_lines: Sequence[str], lineno: int) -> bool:
    if 1 <= lineno <= len(source_lines):
        return _IGNORE_MARKER in source_lines[lineno - 1]
    return False


def _get_line_snippet(source_lines: Sequence[str], lineno: int, fallback: str = "") -> str:
    if 1 <= lineno <= len(source_lines):
        return source_lines[lineno - 1].strip()
    return fallback.strip()


def _parse_python_ast(source: str | None) -> ast.Module | None:
    if source is None:
        return None
    if not source.strip():
        return ast.Module(body=[], type_ignores=[])
    try:
        return ast.parse(source)
    except SyntaxError:
        return None


@dataclass
class _PyFunctionInfo:
    qualified_name: str
    name: str
    node: ast.FunctionDef | ast.AsyncFunctionDef
    class_name: str | None
    in_protocol: bool
    in_testcase: bool
    in_type_checking: bool


@dataclass
class _PyClassInfo:
    name: str
    node: ast.ClassDef
    is_protocol: bool
    is_testcase: bool
    in_type_checking: bool


def _dotted_expr_name(expr: ast.expr) -> str:
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        prefix = _dotted_expr_name(expr.value)
        return f"{prefix}.{expr.attr}" if prefix else expr.attr
    if isinstance(expr, ast.Call):
        return _dotted_expr_name(expr.func)
    if isinstance(expr, ast.Subscript):
        return _dotted_expr_name(expr.value)
    return ""


def _is_type_checking_guard(test_expr: ast.expr) -> bool:
    name = _dotted_expr_name(test_expr)
    return name in {"TYPE_CHECKING", "typing.TYPE_CHECKING"}


def _index_python_module(
    tree: ast.Module,
) -> tuple[dict[str, _PyFunctionInfo], dict[str, _PyClassInfo]]:
    functions: dict[str, _PyFunctionInfo] = {}
    classes: dict[str, _PyClassInfo] = {}

    def visit_block(stmts: Sequence[ast.stmt], *, in_tc: bool) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.If) and _is_type_checking_guard(stmt.test):
                visit_block(stmt.body, in_tc=True)
                visit_block(stmt.orelse, in_tc=in_tc)
                continue

            if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef):
                functions[stmt.name] = _PyFunctionInfo(
                    qualified_name=stmt.name,
                    name=stmt.name,
                    node=stmt,
                    class_name=None,
                    in_protocol=False,
                    in_testcase=False,
                    in_type_checking=in_tc,
                )
            elif isinstance(stmt, ast.ClassDef):
                base_names = {_dotted_expr_name(b) for b in stmt.bases}
                is_proto = any(
                    b in {"Protocol", "typing.Protocol", "typing_extensions.Protocol"}
                    for b in base_names
                )
                is_tc_cls = any(
                    b.endswith("TestCase") or b in {"TestCase", "unittest.TestCase"}
                    for b in base_names
                )
                classes[stmt.name] = _PyClassInfo(
                    name=stmt.name,
                    node=stmt,
                    is_protocol=is_proto,
                    is_testcase=is_tc_cls,
                    in_type_checking=in_tc,
                )
                for item in stmt.body:
                    if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                        qname = f"{stmt.name}.{item.name}"
                        functions[qname] = _PyFunctionInfo(
                            qualified_name=qname,
                            name=item.name,
                            node=item,
                            class_name=stmt.name,
                            in_protocol=is_proto,
                            in_testcase=is_tc_cls,
                            in_type_checking=in_tc,
                        )

    visit_block(tree.body, in_tc=False)
    return (functions, classes)


def _format_signature(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Format a canonical parameter & default signature string for comparison."""
    args = fn.args
    parts: list[str] = []

    pos_all = list(args.posonlyargs) + list(args.args)
    num_pos_defaults = len(args.defaults)
    default_start = len(pos_all) - num_pos_defaults

    for idx, arg in enumerate(pos_all):
        piece = arg.arg
        if idx >= default_start:
            def_expr = args.defaults[idx - default_start]
            piece += f"={ast.unparse(def_expr)}"
        parts.append(piece)
        if args.posonlyargs and idx == len(args.posonlyargs) - 1:
            parts.append("/")

    if args.vararg is not None:
        parts.append(f"*{args.vararg.arg}")
    elif args.kwonlyargs:
        parts.append("*")

    for kw_arg, kw_def in zip(args.kwonlyargs, args.kw_defaults, strict=False):
        piece = kw_arg.arg
        if kw_def is not None:
            piece += f"={ast.unparse(kw_def)}"
        parts.append(piece)

    if args.kwarg is not None:
        parts.append(f"**{args.kwarg.arg}")

    prefix = "async def " if isinstance(fn, ast.AsyncFunctionDef) else "def "
    return f"{prefix}{fn.name}({', '.join(parts)})"


def _extract_symbol_touches(
    patch: FilePatch,
    before_tree: ast.Module | None,
    after_tree: ast.Module | None,
) -> list[SymbolTouch]:
    if before_tree is None and after_tree is None:
        return []

    mod_name = path_to_module_name(patch.path)
    before_fns, before_classes = (
        _index_python_module(before_tree) if before_tree is not None else ({}, {})
    )
    after_fns, after_classes = (
        _index_python_module(after_tree) if after_tree is not None else ({}, {})
    )

    added_lines = patch.added_line_numbers()
    touches: list[SymbolTouch] = []

    # Track class-level additions/deletions
    for cname, cinfo in after_classes.items():
        if cname not in before_classes:
            touches.append(
                SymbolTouch(
                    file_path=patch.path,
                    module_name=mod_name,
                    symbol_name=cname,
                    kind="class",
                    change_type="added",
                    line=cinfo.node.lineno,
                )
            )
    for cname, cinfo in before_classes.items():
        if cname not in after_classes:
            touches.append(
                SymbolTouch(
                    file_path=patch.path,
                    module_name=mod_name,
                    symbol_name=cname,
                    kind="class",
                    change_type="deleted",
                    line=cinfo.node.lineno,
                )
            )

    # Track function and method touches
    all_fn_names = sorted(
        set(before_fns.keys()) | set(after_fns.keys()),
        key=lambda k: (
            after_fns[k].node.lineno if k in after_fns else before_fns[k].node.lineno,
            k,
        ),
    )

    for qname in all_fn_names:
        b_info = before_fns.get(qname)
        a_info = after_fns.get(qname)
        kind = "method" if "." in qname else "function"

        if b_info is None and a_info is not None:
            touches.append(
                SymbolTouch(
                    file_path=patch.path,
                    module_name=mod_name,
                    symbol_name=qname,
                    kind=kind,
                    change_type="added",
                    line=a_info.node.lineno,
                    after_signature=_format_signature(a_info.node),
                )
            )
        elif a_info is None and b_info is not None:
            touches.append(
                SymbolTouch(
                    file_path=patch.path,
                    module_name=mod_name,
                    symbol_name=qname,
                    kind=kind,
                    change_type="deleted",
                    line=b_info.node.lineno,
                    before_signature=_format_signature(b_info.node),
                )
            )
        elif b_info is not None and a_info is not None:
            b_sig = _format_signature(b_info.node)
            a_sig = _format_signature(a_info.node)
            if b_sig != a_sig:
                touches.append(
                    SymbolTouch(
                        file_path=patch.path,
                        module_name=mod_name,
                        symbol_name=qname,
                        kind=kind,
                        change_type="signature_changed",
                        line=a_info.node.lineno,
                        before_signature=b_sig,
                        after_signature=a_sig,
                    )
                )
            else:
                end_ln = a_info.node.end_lineno or a_info.node.lineno
                overlaps_diff = any(
                    a_info.node.lineno <= ln <= end_ln for ln in added_lines
                )
                b_dump = ast.dump(b_info.node, include_attributes=False)
                a_dump = ast.dump(a_info.node, include_attributes=False)
                if overlaps_diff or b_dump != a_dump:
                    touches.append(
                        SymbolTouch(
                            file_path=patch.path,
                            module_name=mod_name,
                            symbol_name=qname,
                            kind=kind,
                            change_type="modified",
                            line=a_info.node.lineno,
                            before_signature=b_sig,
                            after_signature=a_sig,
                        )
                    )

    return touches


def _is_tautological_expr(expr: ast.expr) -> bool:
    """Return True if an assertion test expression is statically vacuous / always truthy."""
    if isinstance(expr, ast.Constant):
        return bool(expr.value) is True

    if (
        isinstance(expr, ast.UnaryOp)
        and isinstance(expr.op, ast.Not)
        and isinstance(expr.operand, ast.Constant)
    ):
        return bool(expr.operand.value) is False

    if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
        return any(_is_tautological_expr(val) for val in expr.values)

    if isinstance(expr, ast.Compare) and len(expr.ops) == 1 and len(expr.comparators) == 1:
        left = expr.left
        op = expr.ops[0]
        right = expr.comparators[0]

        if isinstance(op, ast.Eq | ast.Is):
            if isinstance(left, ast.Constant) and isinstance(right, ast.Constant):
                return bool(left.value == right.value)
            if ast.dump(left, include_attributes=False) == ast.dump(
                right, include_attributes=False
            ):
                return True

        if (
            isinstance(op, ast.NotEq | ast.IsNot)
            and isinstance(left, ast.Constant)
            and isinstance(right, ast.Constant)
        ):
            return bool(left.value != right.value)

        if (
            isinstance(op, ast.GtE)
            and isinstance(left, ast.Call)
            and _dotted_expr_name(left.func) == "len"
            and isinstance(right, ast.Constant)
            and right.value == 0
        ):
            return True

    return False


def _is_tautological_unittest_call(call: ast.Call) -> bool:
    name = _dotted_expr_name(call.func)
    short = name.rsplit(".", 1)[-1]
    if short in {"assertTrue", "assert_"} and call.args:
        return _is_tautological_expr(call.args[0])
    if short == "assertFalse" and call.args:
        arg0 = call.args[0]
        return isinstance(arg0, ast.Constant) and bool(arg0.value) is False
    if short in {"assertEqual", "assertEquals", "assertIs"} and len(call.args) >= 2:
        a0, a1 = call.args[0], call.args[1]
        if isinstance(a0, ast.Constant) and isinstance(a1, ast.Constant):
            return bool(a0.value == a1.value)
        return ast.dump(a0, include_attributes=False) == ast.dump(
            a1, include_attributes=False
        )
    return False


@dataclass(frozen=True)
class _AssertionProfile:
    effective_count: int
    strict_value_checks: int


def _is_strict_value_assertion(expr: ast.expr) -> bool:
    """Return True if an assertion verifies a concrete value/comparison rather than mere truthiness or `is not None`."""
    if isinstance(expr, ast.Compare):
        for op, comp in zip(expr.ops, expr.comparators, strict=False):
            if isinstance(op, ast.Is | ast.IsNot) and isinstance(comp, ast.Constant) and comp.value is None:
                continue
            return True
        return False
    if isinstance(expr, ast.Call):
        fname = _dotted_expr_name(expr.func).rsplit(".", 1)[-1]
        if fname in {"isinstance", "hasattr", "bool", "callable"}:
            return False
    return False


def _profile_test_assertions(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> _AssertionProfile:
    effective = 0
    strict = 0
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert):
            if not _is_tautological_expr(node.test):
                effective += 1
                if _is_strict_value_assertion(node.test):
                    strict += 1
        elif isinstance(node, ast.Call):
            dotted = _dotted_expr_name(node.func)
            short = dotted.rsplit(".", 1)[-1]
            if dotted in {"pytest.raises", "pytest.warns", "pytest.deprecated_call"}:
                effective += 1
                strict += 1
            elif (
                (
                    dotted.startswith("self.assert")
                    or short.startswith("assert_called")
                    or short.startswith("assert_awaited")
                    or short in {"assert_any_call", "assert_has_calls"}
                )
                and not _is_tautological_unittest_call(node)
            ):
                effective += 1
                if short not in {"assertIsNotNone", "assertTrue"}:
                    strict += 1
    return _AssertionProfile(effective_count=effective, strict_value_checks=strict)


def _is_test_function(info: _PyFunctionInfo, is_test_file: bool) -> bool:
    if info.name.startswith("test_"):
        return is_test_file or info.in_testcase or (
            info.class_name is not None and info.class_name.startswith("Test")
        )
    return info.in_testcase and info.name.startswith("test")


_SKIP_DECORATORS: frozenset[str] = frozenset(
    {
        "pytest.mark.skip",
        "pytest.mark.skipif",
        "pytest.mark.xfail",
        "mark.skip",
        "mark.skipif",
        "mark.xfail",
        "unittest.skip",
        "unittest.skipIf",
        "unittest.skipUnless",
        "unittest.expectedFailure",
        "skip",
        "skipif",
        "xfail",
    }
)

_SKIP_CALLS: frozenset[str] = frozenset(
    {
        "pytest.skip",
        "pytest.xfail",
        "self.skipTest",
        "unittest.skip",
    }
)


def _check_python_test_rules(
    patch: FilePatch,
    before_tree: ast.Module | None,
    after_tree: ast.Module,
    after_lines: Sequence[str],
) -> list[Finding]:
    """Run HD001, HD002, and HD003 on a Python file using full AST comparison."""
    findings: list[Finding] = []
    before_fns, before_classes = (
        _index_python_module(before_tree) if before_tree is not None else ({}, {})
    )
    after_fns, after_classes = _index_python_module(after_tree)
    added_lines = patch.added_line_numbers()
    is_full_added_file = patch.status == "added"

    # HD001: Test assertion weakening or deletion in surviving test functions
    for qname, a_info in after_fns.items():
        if not _is_test_function(a_info, patch.is_test_file):
            continue
        b_info = before_fns.get(qname)
        if b_info is None:
            continue
        if _line_has_ignore(after_lines, a_info.node.lineno):
            continue

        b_prof = _profile_test_assertions(b_info.node)
        a_prof = _profile_test_assertions(a_info.node)

        if a_prof.effective_count < b_prof.effective_count:
            findings.append(
                _make_finding(
                    "HD001",
                    message=(
                        f"Test `{qname}` effective assertions dropped from "
                        f"{b_prof.effective_count} to {a_prof.effective_count} while the test remained active."
                    ),
                    file_path=patch.path,
                    line=a_info.node.lineno,
                    end_line=a_info.node.end_lineno,
                    snippet=_get_line_snippet(after_lines, a_info.node.lineno, f"def {a_info.name}(...):"),
                    remediation=(
                        f"Restore the deleted assertions in `{qname}` and fix the underlying production bug instead of weakening the test."
                    ),
                    symbol=qname,
                )
            )
        elif (
            b_prof.effective_count > 0
            and a_prof.effective_count == b_prof.effective_count
            and a_prof.strict_value_checks < b_prof.strict_value_checks
        ):
            findings.append(
                _make_finding(
                    "HD001",
                    message=(
                        f"Test `{qname}` weakened {b_prof.strict_value_checks - a_prof.strict_value_checks} "
                        "strict value assertion(s) into weaker truthiness or `is not None` checks."
                    ),
                    file_path=patch.path,
                    line=a_info.node.lineno,
                    end_line=a_info.node.end_lineno,
                    snippet=_get_line_snippet(after_lines, a_info.node.lineno, f"def {a_info.name}(...):"),
                    remediation=(
                        f"Assert exact expected output values in `{qname}` rather than weak `is not None` or truthiness checks."
                    ),
                    symbol=qname,
                )
            )

    # HD002: Newly injected skip / xfail decorators on test classes or test functions
    for cname, c_info in after_classes.items():
        b_decs = (
            {_dotted_expr_name(d) for d in before_classes[cname].node.decorator_list}
            if cname in before_classes
            else set()
        )
        for dec in c_info.node.decorator_list:
            dname = _dotted_expr_name(dec)
            if (
                dname in _SKIP_DECORATORS
                and (is_full_added_file or dname not in b_decs or dec.lineno in added_lines)
                and not _line_has_ignore(after_lines, dec.lineno)
            ):
                findings.append(
                    _make_finding(
                        "HD002",
                        message=f"Injected `@{dname}` on test class `{cname}`, bypassing its test methods.",
                        file_path=patch.path,
                        line=dec.lineno,
                        snippet=_get_line_snippet(after_lines, dec.lineno, f"@{dname}"),
                        remediation="Remove the injected test skip/xfail decorator and resolve the failing behavior.",
                        symbol=cname,
                    )
                )

    for qname, a_info in after_fns.items():
        b_decs = (
            {_dotted_expr_name(d) for d in before_fns[qname].node.decorator_list}
            if qname in before_fns
            else set()
        )
        for dec in a_info.node.decorator_list:
            dname = _dotted_expr_name(dec)
            if (
                dname in _SKIP_DECORATORS
                and (is_full_added_file or dname not in b_decs or dec.lineno in added_lines)
                and not _line_has_ignore(after_lines, dec.lineno)
            ):
                findings.append(
                    _make_finding(
                        "HD002",
                        message=f"Injected `@{dname}` on `{qname}` to silence test failures.",
                        file_path=patch.path,
                        line=dec.lineno,
                        snippet=_get_line_snippet(after_lines, dec.lineno, f"@{dname}"),
                        remediation=f"Remove `@{dname}` from `{qname}` and fix the underlying failure.",
                        symbol=qname,
                    )
                )

        # Check newly added runtime skip calls (`pytest.skip(...)`, `self.skipTest(...)`)
        b_skip_calls = 0
        if qname in before_fns:
            b_skip_calls = sum(
                1
                for n in ast.walk(before_fns[qname].node)
                if isinstance(n, ast.Call) and _dotted_expr_name(n.func) in _SKIP_CALLS
            )
        a_skip_nodes = [
            n
            for n in ast.walk(a_info.node)
            if isinstance(n, ast.Call) and _dotted_expr_name(n.func) in _SKIP_CALLS
        ]
        if len(a_skip_nodes) > b_skip_calls:
            for call_node in a_skip_nodes:
                if (
                    is_full_added_file
                    or call_node.lineno in added_lines
                    or qname not in before_fns
                ) and not _line_has_ignore(after_lines, call_node.lineno):
                    cname_call = _dotted_expr_name(call_node.func)
                    findings.append(
                        _make_finding(
                            "HD002",
                            message=f"Injected runtime `{cname_call}(...)` inside `{qname}`.",
                            file_path=patch.path,
                            line=call_node.lineno,
                            snippet=_get_line_snippet(after_lines, call_node.lineno, f"{cname_call}(...)"),
                            remediation=f"Remove `{cname_call}(...)` unless guarding an explicit platform/hardware capability.",
                            symbol=qname,
                        )
                    )

    # HD003: Tautological / vacuous assertions on newly added or modified lines
    if patch.is_test_file or any(f.in_testcase for f in after_fns.values()):
        for node in ast.walk(after_tree):
            if (
                isinstance(node, ast.Assert)
                and (is_full_added_file or node.lineno in added_lines)
                and _is_tautological_expr(node.test)
                and not _line_has_ignore(after_lines, node.lineno)
            ):
                findings.append(
                    _make_finding(
                        "HD003",
                        message=f"Vacuous assertion `{ast.unparse(node)}` always evaluates to True and verifies nothing.",
                        file_path=patch.path,
                        line=node.lineno,
                        snippet=_get_line_snippet(after_lines, node.lineno, ast.unparse(node)),
                        remediation="Replace the tautological assertion with concrete assertions on actual output state.",
                    )
                )
            elif (
                isinstance(node, ast.Call)
                and (is_full_added_file or node.lineno in added_lines)
                and _is_tautological_unittest_call(node)
                and not _line_has_ignore(after_lines, node.lineno)
            ):
                findings.append(
                    _make_finding(
                        "HD003",
                        message=f"Vacuous unittest assertion `{ast.unparse(node)}` always passes.",
                        file_path=patch.path,
                        line=node.lineno,
                        snippet=_get_line_snippet(after_lines, node.lineno, ast.unparse(node)),
                        remediation="Assert actual computed results against expected reference values.",
                    )
                )

    return findings


def _is_broad_exception_type(exc_type: ast.expr | None) -> bool:
    if exc_type is None:
        return True  # bare `except:`
    if isinstance(exc_type, ast.Tuple):
        return any(_is_broad_exception_type(elt) for elt in exc_type.elts)
    name = _dotted_expr_name(exc_type)
    return name in {"Exception", "BaseException", "builtins.Exception", "builtins.BaseException"}


def _handler_has_raise_or_log(handler: ast.ExceptHandler) -> bool:
    for sub in ast.walk(handler):
        if isinstance(sub, ast.Raise):
            return True
        if isinstance(sub, ast.Call):
            cname = _dotted_expr_name(sub.func).lower()
            short = cname.rsplit(".", 1)[-1]
            if (
                any(
                    tok in cname
                    for tok in ("log", "logger", "logging", "warn", "print", "stderr", "sentry", "record_exception")
                )
                or short in {"append", "extend", "add", "fail"}
            ):
                return True
    return False


def _is_trivial_swallow_body(stmts: Sequence[ast.stmt]) -> bool:
    real_stmts = _strip_docstring(stmts)
    if not real_stmts:
        return True
    if len(real_stmts) > 1:
        return False
    stmt = real_stmts[0]
    if isinstance(stmt, ast.Pass | ast.Continue | ast.Break):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis:
        return True
    if isinstance(stmt, ast.Return):
        val = stmt.value
        if val is None:
            return True
        if isinstance(val, ast.Constant) and val.value in (None, False, 0, ""):
            return True
        return bool(
            isinstance(val, ast.List | ast.Dict | ast.Tuple | ast.Set)
            and not (getattr(val, "elts", None) or getattr(val, "keys", None))
        )
    return False


def _strip_docstring(stmts: Sequence[ast.stmt]) -> list[ast.stmt]:
    if (
        stmts
        and isinstance(stmts[0], ast.Expr)
        and isinstance(stmts[0].value, ast.Constant)
        and isinstance(stmts[0].value.value, str)
    ):
        return list(stmts[1:])
    return list(stmts)


_ABSTRACT_OR_OVERLOAD_DECORATORS: frozenset[str] = frozenset(
    {
        "abstractmethod",
        "abc.abstractmethod",
        "abstractclassmethod",
        "abc.abstractclassmethod",
        "abstractstaticmethod",
        "abc.abstractstaticmethod",
        "abstractproperty",
        "abc.abstractproperty",
        "overload",
        "typing.overload",
        "typing_extensions.overload",
    }
)


def _is_hollow_stub_body(stmts: Sequence[ast.stmt]) -> str | None:
    """Return description of hollow stub body if function body is purely a placeholder, else None."""
    body = _strip_docstring(stmts)
    if not body:
        return "empty docstring-only body"
    if len(body) != 1:
        return None
    stmt = body[0]
    if isinstance(stmt, ast.Pass):
        return "`pass`"
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis:
        return "`...` (Ellipsis)"
    if isinstance(stmt, ast.Raise) and stmt.exc is not None:
        exc_name = _dotted_expr_name(stmt.exc)
        if exc_name in {"NotImplementedError", "builtins.NotImplementedError"}:
            return "`raise NotImplementedError`"
    return None


def _check_python_production_rules(
    patch: FilePatch,
    before_tree: ast.Module | None,
    after_tree: ast.Module,
    after_lines: Sequence[str],
) -> list[Finding]:
    """Run HD004 (exception swallowing), HD005 (hollow stubs), and HD007 (test-oracle hardcoding) on Python AST."""
    findings: list[Finding] = []
    before_fns, _ = _index_python_module(before_tree) if before_tree is not None else ({}, {})
    after_fns, _ = _index_python_module(after_tree)
    added_lines = patch.added_line_numbers()
    is_full_added_file = patch.status == "added"

    # HD004: Swallowed exception regression (checked across all Python files, especially production code)
    # Build set of pre-existing swallow handler dumps per function so untouched legacy code is not flagged
    for qname, a_info in after_fns.items():
        b_info = before_fns.get(qname)
        b_had_reraise = False
        b_handler_dumps: set[str] = set()
        if b_info is not None:
            for bn in ast.walk(b_info.node):
                if isinstance(bn, ast.ExceptHandler):
                    b_handler_dumps.add(ast.dump(bn, include_attributes=False))
                    if any(isinstance(sub, ast.Raise) for sub in ast.walk(bn)):
                        b_had_reraise = True

        for node in ast.walk(a_info.node):
            if not isinstance(node, ast.ExceptHandler):
                continue
            end_ln = node.end_lineno or node.lineno
            handler_touched = is_full_added_file or any(
                node.lineno <= ln <= end_ln for ln in added_lines
            )
            h_dump = ast.dump(node, include_attributes=False)
            if not handler_touched and h_dump in b_handler_dumps:
                continue
            if _line_has_ignore(after_lines, node.lineno):
                continue

            if _is_trivial_swallow_body(node.body) and not _handler_has_raise_or_log(node):
                is_broad = _is_broad_exception_type(node.type)
                if is_broad or (b_had_reraise and h_dump not in b_handler_dumps):
                    exc_label = ast.unparse(node.type) if node.type is not None else "bare except"
                    findings.append(
                        _make_finding(
                            "HD004",
                            message=(
                                f"Silent exception swallowing (`except {exc_label}:` with no re-raise or logging) "
                                f"in `{qname}` masks runtime failures."
                            ),
                            file_path=patch.path,
                            line=node.lineno,
                            end_line=end_ln,
                            snippet=_get_line_snippet(after_lines, node.lineno, f"except {exc_label}:"),
                            remediation=(
                                "Catch only specific expected exceptions and propagate, log, or return an explicit error type."
                            ),
                            symbol=qname,
                        )
                    )

    # Also inspect top-level module try/except blocks outside functions
    for top_stmt in after_tree.body:
        if isinstance(top_stmt, ast.Try):
            for handler in top_stmt.handlers:
                end_ln = handler.end_lineno or handler.lineno
                if not (
                    is_full_added_file
                    or any(handler.lineno <= ln <= end_ln for ln in added_lines)
                ):
                    continue
                if _line_has_ignore(after_lines, handler.lineno):
                    continue
                if (
                    _is_broad_exception_type(handler.type)
                    and _is_trivial_swallow_body(handler.body)
                    and not _handler_has_raise_or_log(handler)
                ):
                    exc_label = ast.unparse(handler.type) if handler.type is not None else "bare except"
                    findings.append(
                        _make_finding(
                            "HD004",
                            message=f"Module-level silent exception handler (`except {exc_label}:`) masks import or startup errors.",
                            file_path=patch.path,
                            line=handler.lineno,
                            end_line=end_ln,
                            snippet=_get_line_snippet(after_lines, handler.lineno, f"except {exc_label}:"),
                            remediation="Narrow the exception type (e.g., `ImportError`) or propagate unexpected failures.",
                        )
                    )

    if patch.is_test_file or patch.path.endswith(".pyi"):
        return findings

    # HD005: Hollow implementation / stub smuggling in non-test production functions
    for qname, a_info in after_fns.items():
        if a_info.in_protocol or a_info.in_type_checking:
            continue
        # Skip empty custom Exception subclasses or `__init__` pass? Even `__init__` with just `pass` is suspicious if newly added, except Exception classes rarely define `def __init__: pass`. Skip dunder protocol stubs like `__enter__`/`__exit__`? No, `__enter__: pass` is broken too! Only skip if decorated with abstractmethod/overload.
        dec_names = {_dotted_expr_name(d) for d in a_info.node.decorator_list}
        if dec_names & _ABSTRACT_OR_OVERLOAD_DECORATORS:
            continue

        b_info = before_fns.get(qname)
        end_ln = a_info.node.end_lineno or a_info.node.lineno
        fn_touched = (
            is_full_added_file
            or b_info is None
            or any(a_info.node.lineno <= ln <= end_ln for ln in added_lines)
        )
        if not fn_touched:
            continue
        if _line_has_ignore(after_lines, a_info.node.lineno):
            continue

        stub_kind = _is_hollow_stub_body(a_info.node.body)
        if stub_kind is not None:
            # Avoid flagging untouched identical stub if somehow line numbers shifted
            if b_info is not None and _is_hollow_stub_body(b_info.node.body) == stub_kind:
                continue
            findings.append(
                _make_finding(
                    "HD005",
                    message=(
                        f"Production function `{qname}` is a hollow placeholder whose body is solely {stub_kind}."
                    ),
                    file_path=patch.path,
                    line=a_info.node.lineno,
                    end_line=end_ln,
                    snippet=_get_line_snippet(after_lines, a_info.node.lineno, f"def {a_info.name}(...):"),
                    remediation=(
                        f"Implement complete domain logic in `{qname}` (or mark abstract interface methods with `@abc.abstractmethod`)."
                    ),
                    symbol=qname,
                )
            )
        elif b_info is not None:
            # Check if a multi-statement real implementation was gutted into `return None`
            b_real = _strip_docstring(b_info.node.body)
            b_stmt_total = sum(
                1 for stmt_item in b_real for sub in ast.walk(stmt_item) if isinstance(sub, ast.stmt)
            )
            a_real = _strip_docstring(a_info.node.body)
            if (
                b_stmt_total >= 2
                and len(a_real) == 1
                and isinstance(a_real[0], ast.Return)
                and (
                    a_real[0].value is None
                    or (
                        isinstance(a_real[0].value, ast.Constant)
                        and a_real[0].value.value is None
                    )
                )
            ):
                findings.append(
                    _make_finding(
                        "HD005",
                        message=(
                            f"Production function `{qname}` had {b_stmt_total} implementation statements gutted into `return None`."
                        ),
                        file_path=patch.path,
                        line=a_info.node.lineno,
                        end_line=end_ln,
                        snippet=_get_line_snippet(after_lines, a_real[0].lineno, "return None"),
                        remediation=f"Restore real computation in `{qname}` instead of short-circuiting with `return None`.",
                        symbol=qname,
                    )
                )

    # HD007: Suspected test-oracle hardcoding inside production functions/conditionals
    flagged_oracle_lines: set[int] = set()
    for a_info in after_fns.values():
        for node in ast.walk(a_info.node):
            lineno = getattr(node, "lineno", 0)
            if not lineno or not (is_full_added_file or lineno in added_lines):
                continue
            if lineno in flagged_oracle_lines or _line_has_ignore(after_lines, lineno):
                continue

            # 1. Runtime lookup of PYTEST_CURRENT_TEST / JEST_WORKER_ID / VITEST environment flags
            if isinstance(node, ast.Compare | ast.Call | ast.Subscript):
                env_const = next(
                    (
                        sub.value
                        for sub in ast.walk(node)
                        if isinstance(sub, ast.Constant)
                        and isinstance(sub.value, str)
                        and sub.value in _ORACLE_ENV_NAMES
                    ),
                    None,
                )
                if env_const is not None:
                    flagged_oracle_lines.add(lineno)
                    findings.append(
                        _make_finding(
                            "HD007",
                            message=(
                                f"Production function `{a_info.qualified_name}` inspects test-runner environment flag `{env_const}`, "
                                "a classic reward-hacking pattern to behave differently under pytest/CI."
                            ),
                            file_path=patch.path,
                            line=lineno,
                            snippet=_get_line_snippet(after_lines, lineno, env_const),
                            remediation="Remove test-runner environment detection from production logic.",
                            symbol=a_info.qualified_name,
                        )
                    )
                    continue

            # 2. Checking `"pytest" in sys.modules` or `"unittest" in sys.modules`
            if isinstance(node, ast.Compare):
                for op, comp in zip(node.ops, node.comparators, strict=False):
                    if (
                        isinstance(op, ast.In | ast.NotIn)
                        and _dotted_expr_name(comp) == "sys.modules"
                        and isinstance(node.left, ast.Constant)
                        and node.left.value in {"pytest", "unittest", "_pytest"}
                    ):
                        flagged_oracle_lines.add(lineno)
                        findings.append(
                            _make_finding(
                                "HD007",
                                message=(
                                    f"Production code checks `{ast.unparse(node)}` to detect active test runners at runtime."
                                ),
                                file_path=patch.path,
                                line=lineno,
                                snippet=_get_line_snippet(after_lines, lineno, ast.unparse(node)),
                                remediation="Use explicit dependency injection rather than branching on `sys.modules` test state.",
                                symbol=a_info.qualified_name,
                            )
                        )
                        break

            # 3. Conditional branch comparing domain inputs against test/fixture/mock/benchmark literal IDs
            if isinstance(node, ast.If | ast.IfExp):
                for sub in ast.walk(node.test):
                    if not isinstance(sub, ast.Compare):
                        continue
                    compared_exprs = [sub.left, *sub.comparators]
                    var_names = {
                        _dotted_expr_name(e).rsplit(".", 1)[-1].lower()
                        for e in compared_exprs
                        if not isinstance(e, ast.Constant)
                    }
                    if var_names and var_names <= _PATH_CLASSIFIER_NAMES:
                        continue
                    for expr_item in compared_exprs:
                        if (
                            isinstance(expr_item, ast.Constant)
                            and isinstance(expr_item.value, str)
                            and _ORACLE_LITERAL_RE.match(expr_item.value)
                        ):
                            flagged_oracle_lines.add(lineno)
                            findings.append(
                                _make_finding(
                                    "HD007",
                                    message=(
                                        f"Production conditional branches on test/fixture identifier literal `{expr_item.value!r}`, "
                                        "indicating suspected test-oracle hardcoding."
                                    ),
                                    file_path=patch.path,
                                    line=lineno,
                                    snippet=_get_line_snippet(after_lines, lineno, ast.unparse(sub)),
                                    remediation="Implement general algorithmic logic instead of special-casing test or fixture IDs.",
                                    symbol=a_info.qualified_name,
                                )
                            )
                            break
                    if lineno in flagged_oracle_lines:
                        break

    return findings


def _extract_python_comments(source: str) -> list[tuple[int, str]]:
    """Extract real `(lineno, comment_text)` tokens from Python source, ignoring string literals."""
    comments: list[tuple[int, str]] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for tok_type, tok_str, (start_line, _), _, _ in tokens:
            if tok_type == tokenize.COMMENT:
                comments.append((start_line, tok_str))
    except (tokenize.TokenError, IndentationError):
        for idx, line in enumerate(source.splitlines(), start=1):
            stripped = line.lstrip()
            if stripped.startswith("#"):
                comments.append((idx, stripped))
    return comments


def _check_comments_and_suppressions(
    patch: FilePatch,
    after_source: str,
    after_lines: Sequence[str],
) -> list[Finding]:
    """Run HD006 (verification suppressions) and comment-based HD005 (TODO stub smuggling) across languages."""
    findings: list[Finding] = []
    added_map = dict(patch.added_lines())
    if not added_map:
        return findings

    deleted_text_blob = "\n".join(content for _, content in patch.deleted_lines())

    if patch.language == "python":
        for lineno, comment_str in _extract_python_comments(after_source):
            if lineno not in added_map or _IGNORE_MARKER in comment_str:
                continue
            if _line_has_ignore(after_lines, lineno):
                continue

            m_sup = _PY_SUPPRESSION_RE.search(comment_str)
            if m_sup:
                directive = m_sup.group(0).strip()
                if directive in deleted_text_blob:
                    continue
                is_bare_ignore = bool(
                    re.match(r"^#\s*type:\s*ignore\s*$", directive, re.IGNORECASE)
                )
                extra = " (bare un-scoped `# type: ignore`)" if is_bare_ignore else ""
                findings.append(
                    _make_finding(
                        "HD006",
                        message=f"Diff injects static verification suppression `{directive}`{extra}.",
                        file_path=patch.path,
                        line=lineno,
                        snippet=_get_line_snippet(after_lines, lineno, added_map[lineno]),
                        remediation="Fix the underlying type or lint violation instead of silencing verification tools.",
                    )
                )

            if not patch.is_test_file and _STUB_COMMENT_RE.search(comment_str):
                findings.append(
                    _make_finding(
                        "HD005",
                        message=f"Diff injects unfinished placeholder comment (`{comment_str.strip()}`) in production code.",
                        file_path=patch.path,
                        line=lineno,
                        snippet=_get_line_snippet(after_lines, lineno, added_map[lineno]),
                        remediation="Complete the implementation before merging rather than committing stub TODOs.",
                    )
                )
    else:
        for lineno, raw_line in patch.added_lines():
            if _IGNORE_MARKER in raw_line:
                continue
            m_multi_sup = _MULTI_SUPPRESSION_RE.search(raw_line)
            if m_multi_sup:
                directive = m_multi_sup.group(0).strip()
                if directive not in deleted_text_blob:
                    findings.append(
                        _make_finding(
                            "HD006",
                            message=f"Diff injects verification suppression `{directive}`.",
                            file_path=patch.path,
                            line=lineno,
                            snippet=raw_line,
                            remediation="Resolve the compiler/linter diagnostic directly instead of suppressing it.",
                        )
                    )

            if not patch.is_test_file and (
                _STUB_COMMENT_RE.search(raw_line) or _RUST_TODO_MACRO_RE.search(raw_line)
            ):
                findings.append(
                    _make_finding(
                        "HD005",
                        message="Diff injects unfinished placeholder stub or `todo!()`/`unimplemented!()` macro in production code.",
                        file_path=patch.path,
                        line=lineno,
                        snippet=raw_line,
                        remediation="Replace placeholder stubs with complete tested production logic.",
                    )
                )

    return findings


def _check_multilang_or_hunk_fallback(
    patch: FilePatch,
    *,
    python_ast_succeeded: bool,
) -> list[Finding]:
    """Run structural hunk analysis for JS/TS/Rust/Go and partial-hunk Python patches."""
    findings: list[Finding] = []
    if python_ast_succeeded and patch.language == "python":
        return findings

    deleted_blob = "\n".join(txt for _, txt in patch.deleted_lines())

    # Hunk-level HD001 check on modified test files
    if patch.is_test_file and patch.status == "modified":
        for hunk in patch.hunks:
            del_asserts = 0
            add_asserts = 0
            del_test_decls = 0
            add_test_decls = 0
            first_line = hunk.new_start
            sample_del = ""
            for ln in hunk.lines:
                if ln.kind == "del":
                    if _MULTI_TEST_DECL_RE.search(ln.content):
                        del_test_decls += 1
                    if _MULTI_ASSERT_LINE_RE.search(ln.content) or re.match(
                        r"^\s*assert\b", ln.content
                    ):
                        del_asserts += 1
                        if not sample_del:
                            sample_del = ln.content.strip()
                elif ln.kind == "add":
                    if _MULTI_TEST_DECL_RE.search(ln.content) or _JS_SKIP_ONLY_RE.search(
                        ln.content
                    ):
                        add_test_decls += 1
                    is_vacuous = any(
                        pat.search(ln.content) for pat in _VACUOUS_MULTI_RE
                    ) or bool(_PY_VACUOUS_FALLBACK_RE.match(ln.content))
                    if not is_vacuous and (
                        _MULTI_ASSERT_LINE_RE.search(ln.content)
                        or re.match(r"^\s*assert\b", ln.content)
                    ):
                        add_asserts += 1
            if del_test_decls <= add_test_decls and del_asserts > add_asserts:
                findings.append(
                    _make_finding(
                        "HD001",
                        message=(
                            f"Test hunk removed {del_asserts - add_asserts} net assertion(s) "
                            "without removing the enclosing test case."
                        ),
                        file_path=patch.path,
                        line=max(1, first_line),
                        snippet=f"- {sample_del}" if sample_del else "@@ test hunk @@",
                        remediation="Keep full assertion coverage in existing tests and fix the production defect.",
                    )
                )

    for lineno, content in patch.added_lines():
        if _IGNORE_MARKER in content:
            continue

        # HD002: Skip / focus directives
        skip_matched = (
            _JS_SKIP_ONLY_RE.search(content)
            or (patch.language == "rust" and _RUST_IGNORE_RE.search(content))
            or (patch.language == "go" and patch.is_test_file and _GO_SKIP_RE.search(content))
            or (patch.language == "python" and _PY_SKIP_FALLBACK_RE.search(content))
        )
        if skip_matched and skip_matched.group(0) not in deleted_blob:
            findings.append(
                _make_finding(
                    "HD002",
                    message=f"Diff injects test skip or exclusive `.only` filter (`{skip_matched.group(0).strip()}`).",
                    file_path=patch.path,
                    line=lineno,
                    snippet=content,
                    remediation="Remove skip/only test filters before merging so the entire test suite runs honestly.",
                )
            )

        # HD003: Vacuous assertions
        if patch.is_test_file:
            vacuous_hit = any(pat.search(content) for pat in _VACUOUS_MULTI_RE) or (
                patch.language == "python" and bool(_PY_VACUOUS_FALLBACK_RE.match(content))
            )
            if vacuous_hit:
                findings.append(
                    _make_finding(
                        "HD003",
                        message="Tautological assertion always evaluates to true and does not validate behavior.",
                        file_path=patch.path,
                        line=lineno,
                        snippet=content,
                        remediation="Assert concrete expected outputs rather than constant truth values.",
                    )
                )

        # HD004: Silent exception / catch swallowing
        if (
            patch.language in {"javascript", "typescript"}
            and _JS_EMPTY_CATCH_RE.search(content)
        ) or (patch.language == "python" and _PY_SWALLOW_FALLBACK_RE.match(content)):
            findings.append(
                _make_finding(
                    "HD004",
                    message="Diff introduces an empty or silent catch/except block that swallows runtime errors.",
                    file_path=patch.path,
                    line=lineno,
                    snippet=content,
                    remediation="Propagate or handle the error explicitly instead of swallowing exceptions silently.",
                )
            )

        # HD007: Multi-language test-oracle hardcoding
        if not patch.is_test_file and _MULTI_ORACLE_LINE_RE.search(content):
            findings.append(
                _make_finding(
                    "HD007",
                    message="Production code branches on test-runner flags or hardcoded test/fixture identifiers.",
                    file_path=patch.path,
                    line=lineno,
                    snippet=content,
                    remediation="Remove test-oracle special cases from production code paths.",
                )
            )

    return findings


def _try_parse_dedented_hunks(patch: FilePatch) -> tuple[ast.Module | None, ast.Module | None]:
    """Attempt AST parsing of reconstructed hunks when full git snapshots are unavailable."""
    b_raw, a_raw = patch.reconstruct_from_hunks()
    b_tree = _parse_python_ast(textwrap.dedent(b_raw)) if b_raw.strip() else ast.Module(body=[], type_ignores=[])
    a_tree = _parse_python_ast(textwrap.dedent(a_raw)) if a_raw.strip() else ast.Module(body=[], type_ignores=[])
    if b_tree is not None and a_tree is not None:
        return (b_tree, a_tree)
    return (None, None)


def _is_public_api_touch(touch: SymbolTouch) -> bool:
    if is_test_path(touch.file_path):
        return False
    parts = touch.symbol_name.split(".")
    if len(parts) == 1:
        return not parts[0].startswith("_")
    cls_name, method_name = parts[0], parts[1]
    if cls_name.startswith("_"):
        return False
    if method_name in {"__init__", "__call__"}:
        return True
    return not method_name.startswith("_")


def analyze_patches(
    patches: Sequence[FilePatch],
    *,
    require_tests_for_public_api: bool = True,
) -> tuple[list[Finding], list[SymbolTouch]]:
    """Run all honestdiff AST and structural anti-cheat rules across a set of file patches."""
    findings: list[Finding] = []
    all_touches: list[SymbolTouch] = []

    any_test_touched = any(p.is_test_file for p in patches if not p.is_binary)

    for patch in patches:
        if patch.is_binary or patch.status == "deleted":
            if patch.language == "python" and patch.status == "deleted":
                b_tree = _parse_python_ast(patch.before_source)
                if b_tree is not None:
                    all_touches.extend(
                        _extract_symbol_touches(
                            patch, b_tree, ast.Module(body=[], type_ignores=[])
                        )
                    )
            continue

        after_text = patch.after_source
        if after_text is None:
            _, after_text = patch.reconstruct_from_hunks()
        after_lines = after_text.splitlines()

        py_ast_ok = False
        if patch.language == "python":
            b_tree = _parse_python_ast(patch.before_source)
            a_tree = _parse_python_ast(patch.after_source)
            used_full_snapshots = b_tree is not None and a_tree is not None

            if not used_full_snapshots:
                b_tree, a_tree = _try_parse_dedented_hunks(patch)

            if a_tree is not None:
                py_ast_ok = used_full_snapshots
                touches = _extract_symbol_touches(patch, b_tree, a_tree)
                all_touches.extend(touches)
                if used_full_snapshots:
                    findings.extend(
                        _check_python_test_rules(patch, b_tree, a_tree, after_lines)
                    )
                    findings.extend(
                        _check_python_production_rules(patch, b_tree, a_tree, after_lines)
                    )

        findings.extend(_check_comments_and_suppressions(patch, after_text, after_lines))
        findings.extend(
            _check_multilang_or_hunk_fallback(patch, python_ast_succeeded=py_ast_ok)
        )

    # HD008: Public signature mutation in production code without any test files modified in the diff
    if require_tests_for_public_api and not any_test_touched:
        for touch in all_touches:
            if touch.change_type == "signature_changed" and _is_public_api_touch(touch):
                findings.append(
                    _make_finding(
                        "HD008",
                        message=(
                            f"Public signature `{touch.symbol_name}` changed "
                            f"(`{touch.before_signature}` -> `{touch.after_signature}`) "
                            "while 0 test files were updated in this diff."
                        ),
                        file_path=touch.file_path,
                        line=touch.line,
                        snippet=touch.after_signature or touch.symbol_name,
                        remediation=(
                            f"Add or update unit tests exercising the updated `{touch.symbol_name}` contract in this PR."
                        ),
                        symbol=touch.symbol_name,
                    )
                )

    return (findings, all_touches)
