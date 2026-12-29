#!/usr/bin/env python3
"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tools]
tags: [packet-store, postgres, l9-deploy]
owner: engine-team
status: active
--- /L9_META ---

Put the PacketStore's schema and start scripts into the deployment contract.

The PostgreSQL container that l9-deploy runs reads three files of this repository, which reach the
host as declared files of ``.l9/deployment.yaml`` (l9-deploy ADR 0017). They sit in a folder named
after their digest. A change therefore gives the container another mount, l9-deploy recreates it on
its volume, and its start applies the new schema; the other environment keeps the folder it runs.
Run this after changing one of the files. It contacts nothing.
"""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / ".l9" / "deployment.yaml"
FOLDER = "/srv/l9/config/cognitive-engine-graphs/packet-store"
SOURCES = (
    "engine/packet/packet_store.sql",
    "scripts/postgres-init/02_ceg_app_role.sh",
    "scripts/postgres-init/start_packet_store.sh",
)


def declare(contract: str, files: dict[str, bytes]) -> str:
    """``contract`` with these bytes, by file name, in place of the ones it carries."""
    digests = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    listing = "".join(f"{digest}  {name}\n" for name, digest in sorted(digests.items()))
    revision = hashlib.sha256(listing.encode()).hexdigest()
    contract = re.sub(rf"(?<={re.escape(FOLDER)}/)[0-9a-f]{{64}}", revision, contract)
    for name, data in files.items():
        entry = re.compile(
            rf"(path: {re.escape(f'{FOLDER}/{revision}/{name}')}\n(?: +(?:owner|group|mode): .*\n)+)"
            r"( +)sha256: .*\n +content_base64: .*\n"
        )
        text = f"sha256: {digests[name]}\n"
        content = f"content_base64: {base64.b64encode(data).decode()}\n"
        contract, count = entry.subn(rf"\g<1>\g<2>{text}\g<2>{content}", contract)
        if count != 1:
            msg = f"the contract must declare {name} exactly once, found {count}"
            raise ValueError(msg)
    return contract


def main() -> int:
    files = {Path(source).name: (ROOT / source).read_bytes() for source in SOURCES}
    CONTRACT.write_text(declare(CONTRACT.read_text(encoding="utf-8"), files), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
