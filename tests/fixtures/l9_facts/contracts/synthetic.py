"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, semantic-compiler, contract-impact, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

SYNTHETIC compiler outputs and conformance receipts for ``tools/lower_contract_impact.py``.

Invented products in the shape that the Semantic Compiler (0.26.0) and l9-conformance (0.5.1) write, reduced to the
fields the tool reads plus one it must ignore, with real digests by each producer's own rule. ``Store`` writes the
files and the index a run starts from.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

from tools import lower_contract_impact as impact
from tools.lower_topology_packets import canonical, sha256

CONTRACT_V1, CONTRACT_V2 = "example.contract/price@1", "example.contract/price@2"
OTHER_CONTRACT = "example.contract/weather@1"
AUTHORITY = "Example-Org/authority@" + "a" * 40
FIRST, LATER, LAST = (f"2026-12-{day}T00:00:00Z" for day in (28, 29, 30))
REHEARSAL = "candidate_authority_rehearsal"


def surface(contract: str) -> dict[str, Any]:
    """One exported surface. Its behavior contract shares the contract's name and version, as the compiler's do."""
    name = contract.split("/")[1]
    return {
        "surface": name.split("@")[0],
        "contract_ref": contract,
        "behavior_contract_ref": f"example.behavior/{name}",
        "behavior_contract_digest": sha256(contract.encode()),
        "exported_as": f"example:{name.split('@')[0]}",
    }


def capability(contract: str) -> str:
    return "example.capability/" + contract.split("/")[1].split("@", maxsplit=1)[0]


def record(package: dict[str, Any], *contracts: str) -> dict[str, Any]:
    """The ``consumed_packages`` record of *package*, used by *contracts*."""
    return {
        "product_ref": package["product_ref"],
        "manifest_schema": impact.PACKAGE,
        "manifest_digest": sha256(canonical(package)),
        "distribution": {"name": package["product_ref"].split("/")[1], "version": "0.1.0"},
        "import_package": package["product_ref"].split("/")[1],
        "capabilities": [{"capability_ref": capability(c), "surfaces": [surface(c)]} for c in contracts],
    }


def package(
    product: str, *consumed: dict[str, Any], offers: Iterable[str] = (), build: str = "1", needs: str = ""
) -> dict[str, Any]:
    """A package manifest. *build* is anything that changed the product without changing what it uses."""
    emission: dict[str, Any] = {
        "product_ref": product,
        "compiler_version": "0.26.0",
        "public_programmatic_surfaces": [
            {
                "id": surface(c)["surface"],
                "capability_ref": capability(c),
                "contract_ref": c,
                "behavior_contract_ref": surface(c)["behavior_contract_ref"],
            }
            for c in offers
        ],
    }
    emission["record_digest"] = sha256(canonical(emission))
    return {
        "schema": impact.PACKAGE,
        "product_ref": product,
        "target_binding": "example.binding/package@1",
        "authority_revision": AUTHORITY,
        "binding_admission": "admitted",
        "implementation_ir_digest": sha256(build.encode()),
        "manifest_digest": needs or sha256(product.encode()),
        "emission": emission,
        **({"consumed_packages": list(consumed)} if consumed else {}),
    }


def product_manifest(
    product: str, requires: list[Any] | None, *consumed: dict[str, Any], relations: list[Any] | None = None
) -> dict[str, Any]:
    """A product manifest. *requires* None leaves ``capabilities`` out; *consumed* empty leaves the records out."""
    body: dict[str, Any] = {
        "schema": impact.PRODUCT,
        "product": {"id": product, "kind": "dependency"},
        "relationships": {
            "products": [{"product_ref": "example/pricing", "relation": "compose"}] if relations is None else relations
        },
        "provenance": {"consumed_packages": list(consumed)} if consumed else {},
    }
    if requires is not None:
        body["capabilities"] = {"provides": [], "requires": requires}
    return body | {"manifest_digest": sha256(canonical(body))}


def node(needs: dict[str, Any], *, offers: Iterable[str] = (), build: str = "1") -> dict[str, Any]:
    """The manifest of the node built from the product manifest *needs*. Its ``manifest_digest`` names that one."""
    return {
        "schema": impact.NODE,
        "product_ref": needs["product"]["id"],
        "target_binding": "example.binding/node@1",
        "authority_revision": AUTHORITY,
        "implementation_ir_digest": sha256(build.encode()),
        "manifest_digest": needs["manifest_digest"],
        "behavior_contracts": [
            {"ref": surface(c)["behavior_contract_ref"], "digest": surface(c)["behavior_contract_digest"]}
            for c in offers
        ],
        "actions": ["order.place"],
        "bound": [{"port_ref": "example.port/orders", "actions": ["order.place"]}],
    }


def closure(of: dict[str, Any], revision: str = "example-org/repo@1") -> dict[str, Any]:
    """The closure of a package: the package's own records, each with the ``dir`` its files are in."""
    records = [{**r, "dir": f"consumed/{n}"} for n, r in enumerate(of.get("consumed_packages") or [])]
    return {
        "schema": impact.CLOSURE,
        "product_ref": of["product_ref"],
        "source_revision": revision,
        "authority_status": "admitted",
        "package": {"dir": "package", "manifest_digest": sha256(canonical(of))},
        "consumed_packages": records,
    }


def receipt(of: dict[str, Any], *, version: int = 4, grade: str = REHEARSAL, verdict: str = "pass") -> dict[str, Any]:
    subject: dict[str, Any] = {
        "product_ref": of["product_ref"],
        "implementation": {"source_revision": "example-org/repo@1", "bound_source_digest": sha256(b"source")},
    }
    if version >= 4:
        subject["package"] = {"product_ref": of["product_ref"], "manifest_digest": sha256(canonical(of))}
    body = {
        "schema": f"l9-conformance/conformance-receipt@{version}",
        "exact_subject_ref": subject,
        "governing_coordinates": {
            "canonical_authority": {
                "repository": "Example-Org/authority",
                "revision": "a" * 40,
                "admitted": grade == impact.CANONICAL_GRADE,
            },
            "conformance_closure": {"digest": sha256(b"closure")},
        },
        "observation_or_outcome": {"overall_verdict": verdict},
        "evidence_grade": grade,
        "emitted_at": LATER,
    }
    digest = sha256(canonical(body))
    return body | {"receipt_digest": digest, "receipt_identity": impact.RECEIPT_IDENTITY + digest}


class Store:
    """Writes documents and their index lines under one root."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.entries: list[dict[str, Any]] = []

    def add(self, body: dict[str, Any], at: str = FIRST, run: str = "1", revision: str = "") -> dict[str, Any]:
        """Write *body* as its producer does and return its index line, whose digest is by the producer's rule."""
        schema = body["schema"]
        text = (
            json.dumps(body, indent=1)
            if schema not in (impact.PACKAGE, impact.PRODUCT, impact.NODE)
            else yaml.safe_dump(body)
        )
        name = f"{len(self.entries)}.{'json' if text[0] == '{' else 'yaml'}"
        (self.root / name).write_text(text, encoding="utf-8")
        digest = {
            impact.PACKAGE: lambda: sha256(canonical(body)),
            impact.NODE: lambda: sha256(canonical(body)),
            impact.PRODUCT: lambda: body["manifest_digest"],
            impact.CLOSURE: lambda: "sha256:" + hashlib.sha256(text.encode()).hexdigest(),
        }.get(schema, lambda: body.get("receipt_digest", ""))()
        entry = {
            "schema": schema,
            "path": name,
            "digest": digest,
            "publication": {"run_id": run, "published_at": at} | ({"source_revision": revision} if revision else {}),
        }
        self.entries.append(entry)
        return entry

    def index(self) -> Path:
        path = self.root / "INDEX.jsonl"
        lines = [{"_l9_meta": {"l9_schema": 1}}, *self.entries]
        path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        return path

    def documents(self) -> list[impact.Document]:
        return impact.read_index(self.index(), self.root)


PROVIDER = package("example/pricing", offers=[CONTRACT_V1])
DIRECT = package("example/shop", record(PROVIDER, CONTRACT_V1), offers=["example.contract/order@1"])
THROUGH = package("example/portal", record(DIRECT, "example.contract/order@1"))
WEATHER = package("example/weather", offers=[OTHER_CONTRACT])
UNRELATED = package("example/garden", record(WEATHER, OTHER_CONTRACT))
