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
declared files of ``.l9/deployment.yaml`` (l9-deploy ADR 0017). Production and staging each have a
pack folder of their own (ADR 0033), so a pack is declared for one target at a time and can be
qualified in staging first. This tool rewrites only the named tenant's lines between that target's two
markers; other tenants and the other target stay byte for byte. It approves nothing and contacts nothing.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.config.loader import DomainCurrent, load_native_revision, read_native_file, read_native_record
from tools.path_policy import PathPolicyError, resolve_existing_file_under_root, resolve_root

PACK_ROOTS = {
    "production": "/srv/l9/config/cognitive-engine-graphs/domains",
    "staging": "/srv/l9/config/cognitive-engine-graphs-staging/domains",
}
FILES = "        files:\n"
FILE_ITEM = "          - path: "


def markers(target: str) -> tuple[str, str]:
    """The lines around ``target``'s packs in the contract."""
    name = "domain pack" if target == "production" else f"{target} domain pack"
    return f"          # >>> {name} (written by tools/declare_domain_pack.py)\n", f"          # <<< {name}\n"


def render(store: Path, tenant_id: str, target: str) -> tuple[list[str], list[str]]:
    """``(directories, files)`` of the store's current revision, which must be admitted and receipted."""
    root = PACK_ROOTS[target]
    digest = read_native_record(store / tenant_id / "current.json", DomainCurrent).root["sha256"]
    load_native_revision(store, tenant_id, digest)
    revision = f"{tenant_id}/revisions/{digest}"
    directories = [
        f'          - {{path: {root}/{name}, owner: 999, group: 999, mode: "0755"}}\n'
        for name in (tenant_id, f"{tenant_id}/revisions", revision)
    ]
    files = []
    # The pointer comes last, so it never names a revision that is not there yet.
    for name in (f"{revision}/spec.yaml", f"{revision}/receipt.json", f"{tenant_id}/current.json"):
        data = read_native_file(store / name)
        files.append(
            f"{FILE_ITEM}{root}/{name}\n"
            "            owner: 999\n"
            "            group: 999\n"
            '            mode: "0444"\n'
            f"            sha256: {hashlib.sha256(data).hexdigest()}\n"
            f"            content_base64: {base64.b64encode(data).decode()}\n"
        )
    return directories, files


def declare(contract: str, tenant_id: str, pack: tuple[list[str], list[str]], target: str) -> str:
    """``contract`` with one tenant's pack added or replaced for ``target``; every other line is kept.

    Refused unless both markers occur exactly once and the block between them is one this tool wrote.
    """
    begin, end = markers(target)
    if contract.count(begin) != 1 or contract.count(end) != 1:
        msg = f"the contract must hold {target}'s domain pack markers exactly once"
        raise ValueError(msg)
    head, rest = contract.split(begin)
    block, tail = rest.split(end)
    if block.count(FILES) != 1:
        msg = "the domain pack block must hold one files list"
        raise ValueError(msg)
    listed, placed = block.split(FILES)
    kept_directories = [line for line in listed.splitlines(keepends=True) if not _belongs(line, tenant_id, target)]
    preamble, *items = placed.split(FILE_ITEM)
    if preamble:
        msg = "the domain pack files list must start with a file"
        raise ValueError(msg)
    kept_files = [FILE_ITEM + item for item in items if not _belongs(FILE_ITEM + item, tenant_id, target)]
    directories, files = pack
    return "".join([head, begin, *kept_directories, *directories, FILES, *kept_files, *files, end, tail])


def _belongs(entry: str, tenant_id: str, target: str) -> bool:
    """Is this entry's path the tenant's folder or anything in it? ``acme`` never claims ``acme-2``."""
    return re.search(rf"path: {re.escape(PACK_ROOTS[target])}/{re.escape(tenant_id)}(?=[/,\s])", entry) is not None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Put a published native pack into the deployment contract")
    parser.add_argument("--root", type=Path, required=True, help="store written by tools/publish_domain_pack.py")
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--target", required=True, choices=sorted(PACK_ROOTS), help="whose pack folder")
    parser.add_argument(
        "--contract", type=Path, default=Path(".l9/deployment.yaml"), help="under the working directory"
    )
    args = parser.parse_args(argv)
    try:
        contract = resolve_existing_file_under_root(args.contract, resolve_root("."), option="--contract")
    except PathPolicyError:
        parser.error("--contract must stay under the working directory")
    pack = render(args.root, args.tenant_id, args.target)
    contract.write_text(declare(contract.read_text(), args.tenant_id, pack, args.target))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
