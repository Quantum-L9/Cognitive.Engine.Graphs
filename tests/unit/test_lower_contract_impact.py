"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, semantic-compiler, contract-impact, l9-domain-intelligence-expansion-01]
owner: engine-team
status: active
--- /L9_META ---

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-FND: ``tools/lower_contract_impact.py`` reads only documents whose
digest verifies, takes every link from them and none from anywhere else, keeps versions and compilations apart, says
what it did not see, and gives the same facts in any order. Every product here is invented
(``tests/fixtures/l9_facts/contracts/synthetic.py``).
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from engine.sync.generator import MAX_RELATIONSHIP_BATCH, normalize_relationship_rows
from tests.fixtures.l9_facts.contracts import synthetic as syn
from tools import lower_contract_impact as impact

pytestmark = pytest.mark.unit

V1, V2 = syn.CONTRACT_V1, syn.CONTRACT_V2


@pytest.fixture
def store(tmp_path: Path) -> syn.Store:
    return syn.Store(tmp_path)


def _rows(payloads: list[dict[str, Any]], entity_type: str) -> list[dict[str, Any]]:
    return [row for p in payloads if p["entity_type"] == entity_type for row in p["batch"]]


def _add_all(store: syn.Store, *bodies: dict[str, Any], at: str = syn.FIRST) -> None:
    for body in bodies:
        store.add(body, at)


def _covers(store: syn.Store) -> list[dict[str, Any]]:
    return impact.lower(store.documents())[1]["covers"]


def _users(store: syn.Store, contract: str) -> set[str]:
    """The products whose package uses *contract* by a record of its own."""
    payloads, _ = impact.lower(store.documents())
    products = {p["manifest_digest"]: p["product_id"] for p in _rows(payloads, "compiled-packages")}
    return {products[e["from_id"]] for e in _rows(payloads, "uses-contract") if e["to_id"] == contract}


# ── The links ────────────────────────────────────────────────────────────────


def test_a_record_links_two_packages_by_digest_and_names_the_contracts_used(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.WEATHER, syn.UNRELATED)
    payloads, _ = impact.lower(store.documents())
    shop, pricing = (impact.sha256(impact.canonical(p)) for p in (syn.DIRECT, syn.PROVIDER))
    bound = {(e["from_id"], e["to_id"]) for e in _rows(payloads, "bound-to")}
    assert (shop, pricing) in bound
    assert len(bound) == 2
    uses = {(e["from_id"], e["to_id"]) for e in _rows(payloads, "uses-contract")}
    assert {contract for package, contract in uses if package == shop} == {V1, "example.behavior/price@1"}


def test_every_edge_names_the_digest_of_a_supplied_document(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.THROUGH, syn.closure(syn.DIRECT), syn.receipt(syn.DIRECT))
    payloads, _ = impact.lower(store.documents())
    supplied = {entry["digest"] for entry in store.entries}
    edges = [row for t in impact.EDGE_TYPES for row in _rows(payloads, t)]
    assert {t for t in impact.EDGE_TYPES if _rows(payloads, t)} == set(impact.EDGE_TYPES)
    for row in edges:
        kind, algorithm, rest = row["evidence_ref"].split(":", 2)
        assert kind in impact._KIND.values()
        assert f"{algorithm}:{rest.split('/')[0]}" in supplied
        assert row["source_ref"].split("@")[-1].split("#")[0] in supplied


def test_the_tool_opens_no_file_but_the_index_and_what_it_names() -> None:
    """No scan of a tree, no pattern over text, no process: only the index, and one read per named document."""
    tree = ast.parse(Path(impact.__file__).read_text(encoding="utf-8"))
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {str(n.module) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not imported & {"re", "subprocess", "difflib", "fnmatch", "glob", "importlib", "urllib", "httpx"}
    called = [n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
    assert (called.count("read_bytes"), called.count("read_text")) == (1, 1)
    assert not {"glob", "rglob", "iterdir", "walk"} & set(called)


def test_a_similar_name_makes_no_link(store: syn.Store) -> None:
    lookalike = syn.package("example/pricing-shop", offers=["example.contract/price-list@1"])
    _add_all(store, syn.PROVIDER, syn.DIRECT, lookalike)
    assert _users(store, V1) == {"example/shop"}
    assert _users(store, "example.contract/price-list@1") == set()


def test_two_versions_of_a_contract_are_two_contracts(store: syn.Store) -> None:
    second = syn.package("example/pricing", offers=[V2], build="2")
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.package("example/kiosk", syn.record(second, V2)))
    store.add(second, syn.LATER)
    assert (_users(store, V1), _users(store, V2)) == ({"example/shop"}, {"example/kiosk"})


# ── What was read, and what stays unknown ────────────────────────────────────


def test_the_account_states_what_it_covers_and_a_product_outside_is_not_observed(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT)
    _, account = impact.lower(store.documents())
    assert [c["product_id"] for c in account["covers"]] == ["example/pricing", "example/shop"]
    assert "not observed" in account["outside"]
    assert "unaffected" in account["outside"]
    assert "null means that no product manifest says" in " ".join(account["limits"])


# ── Order and repetition ─────────────────────────────────────────────────────


def test_any_order_and_any_repeat_give_the_same_facts(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.THROUGH, syn.closure(syn.DIRECT), syn.receipt(syn.DIRECT))
    store.add(syn.DIRECT, syn.LATER)
    first = impact.lower(store.documents())
    store.entries = [*reversed(store.entries), *store.entries]
    assert impact.lower(store.documents()) == first


def test_an_older_compilation_read_last_stays_the_older_one(store: syn.Store) -> None:
    newer = syn.package("example/shop", build="2")
    store.add(newer, syn.LATER)
    store.add(syn.DIRECT, syn.FIRST)
    payloads, _ = impact.lower(store.documents())
    observed = _rows(payloads, "compilation-observations")
    assert len(observed) == 2
    latest = max(observed, key=lambda o: o["observed_micros"])
    assert latest["manifest_digest"] == impact.sha256(impact.canonical(newer))


def test_a_late_rebuild_of_old_source_counts_as_newer_and_the_account_says_so(store: syn.Store) -> None:
    store.add(syn.package("example/shop", build="2"), syn.FIRST, revision="example-org/shop@new")
    store.add(syn.DIRECT, syn.LATER, revision="example-org/shop@old")
    _, account = impact.lower(store.documents())
    shown = [(c["observed_at"], c["source_revisions"]) for c in account["covers"]]
    assert shown == [(syn.FIRST, ["example-org/shop@new"]), (syn.LATER, ["example-org/shop@old"])]
    assert "a late rebuild of old source counts as newer" in " ".join(account["limits"])


def test_a_source_revision_nobody_states_is_not_filled_in(store: syn.Store) -> None:
    store.add(syn.DIRECT)
    assert _covers(store)[0]["source_revisions"] == []


def test_one_publication_with_two_source_revisions_is_refused(store: syn.Store) -> None:
    store.add(syn.DIRECT, revision="example-org/shop@one")
    store.add(syn.DIRECT, revision="example-org/shop@two")
    documents = store.documents()
    with pytest.raises(impact.ImpactError, match="two source revisions"):
        impact.lower(documents)


def test_nodes_of_separate_runs_never_contradict_each_other(store: syn.Store, tmp_path: Path) -> None:
    """A node's properties follow from its id, so the graph is the same whichever run is loaded last."""
    later = syn.package("example/shop", syn.record(syn.PROVIDER, V1), build="2")
    _add_all(store, syn.PROVIDER, syn.DIRECT)
    old, _ = impact.lower(store.documents())
    (tmp_path / "next").mkdir()
    second = syn.Store(tmp_path / "next")
    _add_all(second, syn.PROVIDER, later, syn.THROUGH, at=syn.LATER)
    new, _ = impact.lower(second.documents())
    shared = 0
    for entity_type, (_, key) in impact.NODE_TYPES.items():
        held = {row[key]: row for row in _rows(old, entity_type)}
        for row in _rows(new, entity_type):
            if row[key] in held:
                shared += 1
                assert all(held[row[key]].get(k, v) == v for k, v in row.items())
    assert shared


def test_two_compilations_of_one_product_at_one_time_are_refused(store: syn.Store) -> None:
    _add_all(store, syn.DIRECT, syn.package("example/shop", build="2"))
    documents = store.documents()
    with pytest.raises(impact.ImpactError, match="which is newer is not stated"):
        impact.lower(documents)


def test_one_moment_in_two_spellings_is_one_observation(store: syn.Store) -> None:
    store.add(syn.DIRECT, "2026-12-28T00:00:00Z")
    store.add(syn.DIRECT, "2026-12-28T02:00:00+02:00")
    payloads, _ = impact.lower(store.documents())
    assert len(_rows(payloads, "compilation-observations")) == 1


# ── What is refused ──────────────────────────────────────────────────────────


def test_a_document_that_does_not_verify_is_refused_by_name(store: syn.Store) -> None:
    entry = store.add(syn.DIRECT)
    path = store.root / entry["path"]
    path.write_text(path.read_text(encoding="utf-8").replace("admitted", "refused"), encoding="utf-8")
    with pytest.raises(impact.ImpactError, match=f"^{entry['path']}: digest does not verify"):
        store.documents()


def test_a_changed_emission_record_is_refused_even_when_the_index_was_changed_with_it(store: syn.Store) -> None:
    emission = {**syn.DIRECT["emission"], "public_programmatic_surfaces": []}
    store.add({**syn.DIRECT, "emission": emission})
    with pytest.raises(impact.ImpactError, match=r"emission\.record_digest"):
        store.documents()


@pytest.mark.parametrize("schema", ["l9.conformance-closure/v2", "l9-conformance/conformance-receipt@6", None])
def test_an_unknown_schema_is_refused_by_name(store: syn.Store, schema: str | None) -> None:
    entry = store.add(syn.DIRECT)
    entry["schema"] = schema
    with pytest.raises(impact.ImpactError, match=f"^{entry['path']}: unknown schema"):
        store.documents()


def test_a_file_of_another_schema_than_the_index_says_is_refused(store: syn.Store) -> None:
    store.add({**syn.DIRECT, "schema": "another/v1"})["schema"] = impact.PACKAGE
    with pytest.raises(impact.ImpactError, match="the file says"):
        store.documents()


@pytest.mark.parametrize("published_at", [None, "yesterday", "2026-12-28T00:00:00", "2026-12-28T00:00:00.1234567Z"])
def test_a_publication_without_an_exact_time_is_refused(store: syn.Store, published_at: str | None) -> None:
    store.add(syn.DIRECT)["publication"]["published_at"] = published_at
    with pytest.raises(impact.ImpactError, match="published_at"):
        store.documents()


def test_two_documents_that_name_one_package_differently_are_refused(store: syn.Store) -> None:
    renamed = {**syn.record(syn.PROVIDER, V1), "product_ref": "example/other-name"}
    _add_all(store, syn.PROVIDER, syn.package("example/shop", renamed))
    documents = store.documents()
    with pytest.raises(impact.ImpactError, match=r"compiled-packages .* state a different \['product_id'\]"):
        impact.lower(documents)


def test_a_verified_document_without_its_fields_is_refused_by_name(store: syn.Store) -> None:
    entry = store.add({k: v for k, v in syn.DIRECT.items() if k != "target_binding"})
    documents = store.documents()
    with pytest.raises(impact.ImpactError, match=f"^{entry['path']}: not a complete"):
        impact.lower(documents)


def test_the_command_writes_nothing_when_it_refuses(store: syn.Store, capsys: pytest.CaptureFixture[str]) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT)
    argv = ["--root", str(store.root), "--index", str(store.index()), "--out", "out"]
    assert impact.main(argv) == 0
    written = {p.name: p.read_text(encoding="utf-8") for p in (store.root / "out").iterdir()}
    assert set(written) == {"batches.jsonl", "account.jsonl"}
    batches = [json.loads(line) for line in written["batches.jsonl"].splitlines()[1:]]
    assert batches == impact.lower(store.documents())[0]
    store.entries[0]["digest"] = "sha256:" + "0" * 64
    store.index()
    argv[5] = "refused"
    assert impact.main(argv) == 1
    assert "0.yaml: digest does not verify" in capsys.readouterr().err
    assert not (store.root / "refused").exists()


def test_every_row_fits_the_engines_contract(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.THROUGH, syn.closure(syn.DIRECT), syn.receipt(syn.DIRECT))
    payloads, _ = impact.lower(store.documents())
    assert {p["entity_type"] for p in payloads} == {*impact.NODE_TYPES, *impact.EDGE_TYPES}
    for payload in payloads:
        assert len(payload["batch"]) <= MAX_RELATIONSHIP_BATCH
        if payload["entity_type"] in impact.EDGE_TYPES:
            normalize_relationship_rows(payload["batch"])
        else:
            _, key = impact.NODE_TYPES[payload["entity_type"]]
            assert all(row[key] for row in payload["batch"])
