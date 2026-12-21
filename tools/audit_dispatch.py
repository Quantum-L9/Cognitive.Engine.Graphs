#!/usr/bin/env python3
"""
--- L9_META ---
l9_schema: 1
origin: l9-template
engine: graph
layer: [audit]
tags: [L9_TEMPLATE, audit, dispatch]
owner: platform
status: active
--- /L9_META ---

L9 Unified Audit Dispatch v2 — tiered execution, progressive output, PR comments.

Usage:
  python tools/audit_dispatch.py                          # All static auditors
  python tools/audit_dispatch.py --tier static            # Static tier only
  python tools/audit_dispatch.py --tier regression        # Needs git history
  python tools/audit_dispatch.py --domain odoo            # Odoo auditors only
  python tools/audit_dispatch.py --auditor api_regression # Single auditor
  python tools/audit_dispatch.py --strict                 # Exit 1 on blocking
  python tools/audit_dispatch.py --json                   # JSON output
  python tools/audit_dispatch.py --summary                # Top N per severity
  python tools/audit_dispatch.py --pr-comment             # Generate PR comment markdown
  python tools/audit_dispatch.py --list                   # Show registered auditors
"""

import argparse
import importlib
import json as json_mod
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(REPO_ROOT))

from tools.auditors.base import (
    AuditResult,
    AuditTier,
    get_all_auditors,
    get_auditor,
    get_auditors_for_domain,
    get_auditors_for_tier,
)

# Auto-discover auditor modules. Import failures are kept so --strict can fail
# on them instead of silently auditing with a partial registry.
AUDITORS_DIR = REPO_ROOT / "tools" / "auditors"
IMPORT_ERRORS: dict[str, str] = {}
for py_file in AUDITORS_DIR.glob("*.py"):
    if py_file.name.startswith("_") or py_file.name == "base.py":
        continue
    try:
        importlib.import_module(f"tools.auditors.{py_file.stem}")
    except ImportError as e:
        IMPORT_ERRORS[py_file.stem] = str(e)
        print(f"WARN: Could not load auditor {py_file.stem}: {e}", file=sys.stderr)


def _check_requirements(auditor) -> bool:
    return all(_requirement_met(req) for req in auditor.requires)


def _requirement_met(req: str) -> bool:
    if req == "git":
        if not shutil.which("git"):
            return False
        r = subprocess.run(["git", "rev-parse", "--git-dir"], capture_output=True, cwd=REPO_ROOT, check=False)
        return r.returncode == 0
    if req == "postgres":
        try:
            import psycopg2  # noqa: F401
        except ImportError:
            return False
        return True
    return not (req == "pytest-cov" and not (REPO_ROOT / "coverage.json").exists())


def run_auditor(auditor, repo_root, dep_indexes=None):
    files = auditor.scope.resolve(repo_root)
    if not files:
        return AuditResult(auditor_name=auditor.name)
    index = auditor.prepare(files, repo_root)
    return auditor.scan(files, repo_root, index=index, dep_indexes=dep_indexes)


def _format_findings_by_severity(all_f: list, summary: bool) -> None:
    """Print findings grouped by severity level."""
    by_sev = {"BLOCKER": [], "CRITICAL": [], "HIGH": [], "MEDIUM": [], "INFO": []}
    for f in all_f:
        by_sev.get(f.severity, by_sev["INFO"]).append(f)

    mx = 5 if summary else 999
    for sev in ["BLOCKER", "CRITICAL", "HIGH", "MEDIUM", "INFO"]:
        fs = by_sev[sev]
        if not fs:
            continue
        print(f"\n{'=' * 60}\n{sev}: {len(fs)} findings\n{'=' * 60}")
        for f in fs[:mx]:
            _print_one_finding(f)
        if len(fs) > mx:
            print(f"  ... and {len(fs) - mx} more\n")

    tb = sum(len(by_sev[s]) for s in ("BLOCKER", "CRITICAL"))
    print(f"\nTOTAL: {len(all_f)} findings ({tb} BLOCKER/CRITICAL, {len(by_sev['HIGH'])} HIGH)")


def _print_one_finding(finding: object) -> None:
    print(f"  [{finding.code}] {finding.message}")
    print(f"         {finding.file}:{finding.line}")
    if finding.fix_hint:
        print(f"         Fix: {finding.fix_hint}")
    if finding.suggestions:
        print(f"         Try: {', '.join(finding.suggestions)}")
    print()


def print_results(results, summary=False, as_json=False, pr_comment=False):
    all_f = []
    for r in results:
        all_f.extend(r.findings)

    if as_json:
        out = [
            {
                "auditor": f.group,
                "severity": f.severity,
                "code": f.code,
                "rule": str(f.rule),
                "category": f.category,
                "message": f.message,
                "file": f.file,
                "line": f.line,
                "fix_hint": f.fix_hint,
                "safe_rewrite": f.safe_rewrite,
                "suggestions": f.suggestions,
            }
            for f in all_f
        ]
        print(json_mod.dumps(out, indent=2))
        return

    if pr_comment:
        _pr_comment(results, all_f)
        return

    if not all_f:
        print("All auditors passed. Zero findings.")
        for r in results:
            print(f"  [{r.auditor_name}] clean")
        return

    _format_findings_by_severity(all_f, summary)


def _pr_comment(results, all_f):
    if not all_f:
        print("## \u2705 Audit Passed\n\nAll auditors passed with zero findings.")
        return
    crit = [f for f in all_f if f.severity in ("BLOCKER", "CRITICAL")]
    high = [f for f in all_f if f.severity == "HIGH"]
    print("## \u274c Audit Failed\n")
    if crit:
        print(f"**{len(crit)} CRITICAL issues:**\n")
        for f in crit[:5]:
            print(f"- **[{f.code}]** {f.message}")
            print(f"  `{f.file}:{f.line}`")
            if f.fix_hint:
                print(f"  \U0001f4a1 {f.fix_hint}")
    if high:
        print(f"\n**{len(high)} HIGH issues:**\n")
        for f in high[:5]:
            print(f"- **[{f.code}]** {f.message}  `{f.file}:{f.line}`")

    _print_remediation_index(results)
    print(f"\n---\n*{len(all_f)} total from {len([r for r in results if r.findings])} auditors*")


def _print_remediation_index(results) -> None:
    """List the fix runbook for each auditor that produced findings."""
    docs = {}
    for auditor in get_all_auditors():
        docs[auditor.name] = auditor.remediation_doc
    offenders = sorted({r.auditor_name for r in results if r.findings and r.auditor_name in docs})
    if not offenders:
        return
    print("\n**How to fix:**\n")
    for name in offenders:
        print(f"- `{name}` → [`{docs[name]}`]({docs[name]})")


def _resolve_auditors(args):
    """Select auditors based on CLI args."""
    if args.auditor:
        return [get_auditor(args.auditor)]
    if args.tier:
        return get_auditors_for_tier(AuditTier(args.tier))
    if args.domain:
        return get_auditors_for_domain(args.domain)
    return get_all_auditors()


def _save_report(results, repo_root: Path) -> None:
    """Persist findings to audit_report.json."""
    rp = repo_root / "audit_report.json"
    af = []
    for r in results:
        af.extend(
            [
                {
                    "auditor": f.group,
                    "severity": f.severity,
                    "code": f.code,
                    "message": f.message,
                    "file": f.file,
                    "line": f.line,
                }
                for f in r.findings
            ]
        )
    with rp.open("w") as fh:
        json_mod.dump(af, fh, indent=2)


def main():
    p = argparse.ArgumentParser(description="L9 Unified Audit Dispatch v2")
    p.add_argument("--strict", action="store_true")
    p.add_argument("--domain", type=str, default=None)
    p.add_argument("--tier", type=str, default=None)
    p.add_argument("--auditor", type=str, default=None)
    p.add_argument("--json", action="store_true")
    p.add_argument("--summary", action="store_true")
    p.add_argument("--pr-comment", action="store_true")
    p.add_argument("--list", action="store_true")
    args = p.parse_args()

    if args.list:
        _print_auditor_list()
        sys.exit(0)

    auditors = _resolve_auditors(args)

    runnable, skipped = [], []
    for a in auditors:
        (runnable if _check_requirements(a) else skipped).append(a)
    if skipped and not args.json:
        for a in skipped:
            print(f"SKIP: [{a.name}] requirements not met: {a.requires}", file=sys.stderr)

    if not runnable:
        print("No runnable auditors. Use --list to see all.")
        if args.strict:
            print("\nFAIL: --strict and no auditor could run.", file=sys.stderr)
            sys.exit(2)
        sys.exit(0)

    results, indexes = [], {}
    for auditor in runnable:
        dep_idx = {d: indexes[d] for d in auditor.dependencies if d in indexes}
        r = run_auditor(auditor, REPO_ROOT, dep_indexes=dep_idx or None)
        results.append(r)

    print_results(results, summary=args.summary, as_json=args.json, pr_comment=args.pr_comment)

    if args.strict or args.pr_comment:
        _save_report(results, REPO_ROOT)

    _strict_exit(args.strict, results)


def _print_auditor_list() -> None:
    auditors = get_all_auditors()
    print(f"Registered auditors ({len(auditors)}):\n")
    print(f"  {'NAME':<25s} {'DOMAIN':<12s} {'TIER':<12s} CONTRACT")
    print(f"  {'-' * 25} {'-' * 12} {'-' * 12} {'-' * 40}")
    for a in sorted(auditors, key=lambda x: (x.tier.value, x.domain, x.name)):
        rq = f" [requires: {', '.join(a.requires)}]" if a.requires else ""
        print(f"  {a.name:<25s} {a.domain:<12s} {a.tier.value:<12s} {a.contract_file}{rq}")
        print(f"  {'':<25s} {'':<12s} {'':<12s} fix: {a.remediation_doc}")


def _strict_exit(strict: bool, results: list) -> None:
    if strict and IMPORT_ERRORS:
        names = ", ".join(sorted(IMPORT_ERRORS))
        print(f"\nFAIL: --strict and auditor module(s) failed to import: {names}", file=sys.stderr)
        sys.exit(2)
    if strict and any(r.has_blocking for r in results):
        print("\nFAIL: Blocking findings detected.", file=sys.stderr)
        sys.exit(1)
    if strict:
        print("\nPASS: No blocking findings.")
        sys.exit(0)


if __name__ == "__main__":
    main()
