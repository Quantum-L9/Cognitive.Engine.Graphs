"""
--- L9_META ---
l9_schema: 1
origin: l9-template
engine: graph
layer: [audit]
tags: [L9_TEMPLATE, auditors, api]
owner: platform
status: active
--- /L9_META ---

API Regression Auditor — detects breaking changes vs main branch.
Prevents: Rule 7 (constructor signature drift), Rule 8 (payload contract drift)
Bug Classes: A) CLASS_REMOVED (CRITICAL), B) METHOD_REMOVED (CRITICAL),
             C) SIGNATURE_CHANGED (HIGH), D) RETURN_TYPE_CHANGED (HIGH)
"""

import ast
import subprocess
from pathlib import Path

from tools.auditors.base import (
    AuditorScope,
    AuditResult,
    AuditTier,
    BaseAuditor,
    register_auditor,
)


def _run_git(args: list[str], cwd: str | None) -> str | None:
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd, timeout=30, check=True)
        return r.stdout
    except (subprocess.TimeoutExpired, FileNotFoundError, subprocess.CalledProcessError):
        return None


def _extract_public_api(source):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    api = {}
    for node in ast.walk(tree):
        extracted = _public_class_api(node)
        if extracted is not None:
            api[extracted[0]] = extracted[1]
    return api


def _public_class_api(node: ast.AST) -> tuple[str, dict] | None:
    if not isinstance(node, ast.ClassDef) or node.name.startswith("_"):
        return None
    methods = {}
    for item in node.body:
        method = _public_method_api(item)
        if method is not None:
            methods[method[0]] = method[1]
    return node.name, {"methods": methods, "line": node.lineno}


def _public_method_api(item: ast.AST) -> tuple[str, dict] | None:
    if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    if item.name.startswith("_") and item.name != "__init__":
        return None
    args = [a.arg for a in item.args.args]
    ret = ast.unparse(item.returns) if item.returns else None
    return item.name, {"args": args, "returns": ret}


@register_auditor
class APIRegressionAuditor(BaseAuditor):
    @property
    def name(self):
        return "api_regression"

    @property
    def domain(self):
        return "universal"

    @property
    def tier(self):
        return AuditTier.REGRESSION

    @property
    def scope(self):
        return AuditorScope(
            include=["engine/**/*.py"],
            exclude=["__pycache__", "tests/"],
            rationale="Public engine API — breaking changes crash downstream callers",
        )

    @property
    def contract_file(self):
        return "docs/contracts/METHOD_SIGNATURES.md"

    @property
    def requires(self):
        return ["git"]

    def scan(self, files, repo_root, index=None, dep_indexes=None):
        result = AuditResult(auditor_name=self.name)
        c = 0
        # Compare against the merge base, not main's tip: a class added on main
        # after this branch was cut is not something this branch removed.
        merge_base = _merge_base(repo_root)
        if merge_base is None:
            return result
        diff = _run_git(["diff", "--name-only", merge_base, "HEAD"], repo_root)
        if diff is None:
            return result
        changed = [f for f in diff.strip().split("\n") if f.endswith(".py") and "/tests/" not in f]
        for rp in changed:
            c = _scan_changed_file(result, repo_root, merge_base, rp, c)
        return result


def _merge_base(repo_root: str) -> str | None:
    for ref in ("main", "origin/main"):
        out = _run_git(["merge-base", ref, "HEAD"], repo_root)
        if out is not None and out.strip():
            return out.strip()
    return None


def _current_api(repo_root: Path, rp: str) -> dict:
    fp = repo_root / rp
    if fp.exists():
        with open(fp) as fh:
            return _extract_public_api(fh.read())
    return {}  # module deleted on this branch: every base public class is removed


def _scan_changed_file(result: AuditResult, repo_root: Path, merge_base: str, rp: str, count: int) -> int:
    cur_api = _current_api(repo_root, rp)
    base = _run_git(["show", f"{merge_base}:{rp}"], repo_root)
    if base is None:
        return count  # file added on this branch: nothing to regress against
    base_api = _extract_public_api(base)
    for cn, bc in base_api.items():
        count = _compare_class(result, rp, cn, bc, cur_api, count=count)
    return count


def _compare_class(result: AuditResult, rp: str, cn: str, bc: dict, cur_api: dict, *, count: int) -> int:
    if cn not in cur_api:
        count += 1
        result.add(
            severity="CRITICAL",
            code=f"AR-{count:03d}",
            rule="A",
            group="api_regression",
            category="CLASS_REMOVED",
            message=f"Public class '{cn}' was removed",
            file=rp,
            line=bc.get("line", 0),
            fix_hint=f"Restore '{cn}' or add deprecation shim",
        )
        return count
    cc = cur_api[cn]
    for mn, bm in bc["methods"].items():
        count = _compare_method(result, rp, cn, mn, bm, cc=cc, count=count)
    return count


def _compare_method(result: AuditResult, rp: str, cn: str, mn: str, bm: dict, *, cc: dict, count: int) -> int:
    if mn not in cc["methods"]:
        count += 1
        result.add(
            severity="CRITICAL",
            code=f"AR-{count:03d}",
            rule="B",
            group="api_regression",
            category="METHOD_REMOVED",
            message=f"Public method '{cn}.{mn}' was removed",
            file=rp,
            line=0,
            fix_hint=f"Restore '{mn}' or add deprecation alias",
        )
        return count
    cm = cc["methods"][mn]
    if bm["args"] != cm["args"]:
        count += 1
        result.add(
            severity="HIGH",
            code=f"AR-{count:03d}",
            rule="C",
            group="api_regression",
            category="SIGNATURE_CHANGED",
            message=f"Signature changed: {cn}.{mn}({', '.join(bm['args'])}) -> ({', '.join(cm['args'])})",
            file=rp,
            line=0,
            fix_hint="Update METHOD_SIGNATURES.md + all callers",
            suggestions=[f"Old: {bm['args']}"],
        )
    if bm["returns"] and cm["returns"] and bm["returns"] != cm["returns"]:
        count += 1
        result.add(
            severity="HIGH",
            code=f"AR-{count:03d}",
            rule="D",
            group="api_regression",
            category="RETURN_TYPE_CHANGED",
            message=f"Return type changed: {cn}.{mn} {bm['returns']} -> {cm['returns']}",
            file=rp,
            line=0,
            fix_hint="Update RETURNVALUES.md + all callers",
        )
    return count
