"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [tools, sync, extensions, domain-pack]
owner: engine-team
status: active
--- /L9_META ---

tools/propose_pack_extension.py — turn an admin ``extensions_report`` into a
reviewable domain pack proposal (L10, FROZEN two-writer addendum A2, D20/D22).

Enriched extension capture stores keys the pack does not declare as
``xenr_<name>``; they reach no gate, score or traversal until a reviewed pack
declares ``<name>``, after which promotion (D22) copies each captured value
into the declared property where it is null. This tool reads the report and
prints, as YAML, the property declarations a reviewer would add, per node
label and per line edge. It never edits a pack, never declares an ``xenr_``
name, and prints no captured value (the report holds none).

Usage::

    python tools/propose_pack_extension.py --report extensions_report.json

``--report`` takes the admin response (``{"captures": [...]}``) or the bare
list, from a file under ``--root`` (default: the working directory; the
shared CLI path policy, ``tools/path_policy.py``) or ``-`` for stdin. Exit
codes: 0 proposal printed (possibly empty); 2 unreadable, out-of-root or
malformed report.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.path_policy import PathPolicyError, resolve_existing_file_under_root, resolve_root

# D21: the names capture accepts; anything else in a report is not a capture.
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_SCALARS = frozenset({"string", "int", "float", "bool"})


class ReportError(ValueError):
    """The report is not an ``extensions_report`` capture list."""


def _declaration(name: str, types: list[str]) -> tuple[dict[str, Any], str | None]:
    """The pack declaration for one key, and why a reviewer must decide its type (else None)."""
    if len(types) == 1 and types[0] in _SCALARS:
        return {"name": name, "type": types[0]}, None
    if len(types) == 1 and types[0].startswith("list<") and types[0][5:-1] in _SCALARS:
        return {"name": name, "type": "list", "items": {"type": types[0][5:-1]}}, None
    reason = f"value types {types or ['unknown']} do not name one declared type"
    return {"name": name, "type": "string"}, reason


def _captures(report: Any) -> list[dict[str, Any]]:
    entries = report.get("captures") if isinstance(report, dict) else report
    if not isinstance(entries, list):
        msg = "expected an extensions_report response or its 'captures' list"
        raise ReportError(msg)
    for index, entry in enumerate(entries):
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("kind"), str)
            or entry["kind"] not in {"node", "line"}
        ):
            msg = f"captures[{index}]: expected a map with kind 'node' or 'line'"
            raise ReportError(msg)
        if not isinstance(entry.get("key"), str) or not _NAME.fullmatch(entry["key"]):
            msg = f"captures[{index}]: key is not a captured extension name"
            raise ReportError(msg)
        _check_shape(index, entry)
    return entries


def _check_shape(index: int, entry: dict[str, Any]) -> None:
    """Every field the proposal reads has the report's shape, or the report is refused (exit 2)."""
    grouping = ("label",) if entry["kind"] == "node" else ("label", "field", "edge")
    for name in grouping:
        if not isinstance(entry.get(name), str) or not entry[name]:
            msg = f"captures[{index}]: {name} must be a non-empty string"
            raise ReportError(msg)
    types = entry.get("types", [])
    if not isinstance(types, list) or not all(isinstance(item, str) for item in types):
        msg = f"captures[{index}]: types must be a list of type names"
        raise ReportError(msg)
    count = entry.get("count", 0)
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        msg = f"captures[{index}]: count must be a non-negative integer"
        raise ReportError(msg)


def propose(report: Any) -> dict[str, Any]:
    """The proposal: declarations to add, keys already declared (promotion pending), and review notes."""
    nodes: dict[str, list[dict[str, Any]]] = {}
    lines: dict[str, dict[str, Any]] = {}
    pending: list[str] = []
    review: list[str] = []
    for entry in sorted(_captures(report), key=lambda item: (item["kind"], item.get("label", ""), item["key"])):
        name = entry["key"]
        where = (
            f"{entry.get('label')}.{name}"
            if entry["kind"] == "node"
            else f"{entry.get('label')}.{entry.get('field')}[] -> {entry.get('edge')}.{name}"
        )
        if entry.get("declared"):
            pending.append(f"{where}: declared; the next sync of each carrier promotes it (D22)")
            continue
        declaration, reason = _declaration(name, list(entry.get("types") or []))
        if reason is not None:
            review.append(f"{where}: {reason}")
        declaration["count"] = int(entry.get("count") or 0)
        if entry["kind"] == "node":
            nodes.setdefault(str(entry.get("label")), []).append(declaration)
        else:
            block = lines.setdefault(
                f"{entry.get('label')}.{entry.get('field')}",
                {"edge": entry.get("edge"), "properties": []},
            )
            block["properties"].append(declaration)
    if lines:
        review.append(
            "a line key is declared three times: on the childsync item map, on the edge, "
            "and in the childsync edgeproperties"
        )
    return {
        "proposal": "reviewed domain pack additions (each entry's count is the entities carrying it; remove it)",
        "nodes": nodes,
        "lines": lines,
        "promotion_pending": pending,
        "review": review,
    }


def _read(source: str, root: str) -> Any:
    """The report JSON from stdin, or from a regular file that resolves under ``root``."""
    if source == "-":
        return json.loads(sys.stdin.read())
    path = resolve_existing_file_under_root(source, resolve_root(root), option="--report")
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1] if __doc__ else None)
    parser.add_argument("--report", required=True, help="extensions_report JSON file under --root, or - for stdin")
    parser.add_argument("--root", default=".", help="directory the report must resolve under (default: .)")
    args = parser.parse_args(argv)
    try:
        proposal = propose(_read(args.report, args.root))
    except (OSError, json.JSONDecodeError, ReportError, PathPolicyError) as exc:
        print(f"propose_pack_extension: {exc}", file=sys.stderr)
        return 2
    sys.stdout.write(yaml.safe_dump(proposal, sort_keys=False, allow_unicode=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
