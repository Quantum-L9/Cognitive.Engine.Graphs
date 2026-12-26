#!/usr/bin/env python3
"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [domain-pack, native-publication, l9-deploy]
owner: engine-team
status: active
--- /L9_META ---

Put a published native pack into the deployment contract.

``tools/publish_domain_pack.py`` writes a reviewed pack, its receipt and the current pointer into
an offline store. Nobody has a shell on the production host, so those exact bytes reach it as
declared files of ``.l9/deployment.yaml`` (l9-deploy ADR 0017). This tool rewrites only the block
between the two markers there. It approves nothing and contacts nothing.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.config.loader import DomainCurrent, load_native_revision, read_native_file, read_native_record

PACK_ROOT = "/srv/l9/config/cognitive-engine-graphs/domains"
BEGIN = "          # >>> domain pack (written by tools/declare_domain_pack.py)\n"
END = "          # <<< domain pack\n"


def render(store: Path, tenant_id: str) -> str:
    """The contract lines for the store's current revision, which must be admitted and receipted."""
    digest = read_native_record(store / tenant_id / "current.json", DomainCurrent).root["sha256"]
    load_native_revision(store, tenant_id, digest)
    revision = f"{tenant_id}/revisions/{digest}"
    lines = [
        f'          - {{path: {PACK_ROOT}/{name}, owner: 999, group: 999, mode: "0755"}}'
        for name in (tenant_id, f"{tenant_id}/revisions", revision)
    ]
    lines.append("        files: &pack_files")
    # The pointer comes last, so it never names a revision that is not there yet.
    for name in (f"{revision}/spec.yaml", f"{revision}/receipt.json", f"{tenant_id}/current.json"):
        data = read_native_file(store / name)
        lines += [
            f"          - path: {PACK_ROOT}/{name}",
            "            owner: 999",
            "            group: 999",
            '            mode: "0444"',
            f"            sha256: {hashlib.sha256(data).hexdigest()}",
            f"            content_base64: {base64.b64encode(data).decode()}",
        ]
    return "\n".join(lines) + "\n"


def declare(contract: str, block: str) -> str:
    """``contract`` with the marked block replaced; refused unless both markers occur exactly once."""
    if contract.count(BEGIN) != 1 or contract.count(END) != 1:
        msg = "the contract must hold the domain pack markers exactly once"
        raise ValueError(msg)
    head, rest = contract.split(BEGIN)
    return head + BEGIN + block + END + rest.split(END)[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Put a published native pack into the deployment contract")
    parser.add_argument("--root", type=Path, required=True, help="store written by tools/publish_domain_pack.py")
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--contract", type=Path, default=Path(".l9/deployment.yaml"))
    args = parser.parse_args(argv)
    args.contract.write_text(declare(args.contract.read_text(), render(args.root, args.tenant_id)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
