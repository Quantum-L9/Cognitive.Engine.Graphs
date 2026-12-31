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

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-FND: ``tools/lower_contract_impact.py`` names what a change to a
contract touches from compiler outputs alone, keeps versions and grades apart, says what it did not see, and gives the
same facts in any order. Every product here is invented (``tests/fixtures/l9_facts/contracts/synthetic.py``).
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from engine.config.loader import validate_native_bytes
from engine.sync.generator import MAX_RELATIONSHIP_BATCH, normalize_relationship_rows
from tests.fixtures.l9_facts.contracts import synthetic as syn
from tools import lower_contract_impact as impact

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "tests/fixtures/l9_facts/contracts/pack/spec.yaml"
V1, V2 = syn.CONTRACT_V1, syn.CONTRACT_V2


@pytest.fixture
def store(tmp_path: Path) -> syn.Store:
    return syn.Store(tmp_path)


def _answer(store: syn.Store, contract: str = V1) -> dict[str, Any]:
    payloads, account = impact.lower(store.documents())
    return impact.answer(payloads, account, contract)


def _touched(answer: dict[str, Any]) -> dict[str, list[list[str]]]:
    paths: dict[str, list[list[str]]] = {}
    for row in answer["touched"]:
        paths.setdefault(row["product_id"], []).append(row["path"])
    return paths


def _rows(payloads: list[dict[str, Any]], entity_type: str) -> list[dict[str, Any]]:
    return [row for p in payloads if p["entity_type"] == entity_type for row in p["batch"]]


def _add_all(store: syn.Store, *bodies: dict[str, Any], at: str = syn.FIRST) -> None:
    for body in bodies:
        store.add(body, at)


# ── AC-1 ─────────────────────────────────────────────────────────────────────


def test_a_change_names_the_direct_and_the_bound_product_with_their_paths_and_no_other(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.THROUGH, syn.WEATHER, syn.UNRELATED)
    answer = _answer(store)
    assert _touched(answer) == {
        "example/shop": [["example/shop", "example/pricing", V1]],
        "example/portal": [["example/portal", "example/shop", "example/pricing", V1]],
    }
    digests = [impact.sha256(impact.canonical(p)) for p in (syn.THROUGH, syn.DIRECT, syn.PROVIDER)]
    portal, shop = answer["touched"]
    assert (portal["bindings"], shop["bindings"]) == (2, 1)
    assert portal["path_digests"] == digests
    assert shop["path_digests"] == digests[1:]
    assert [o["product_id"] for o in answer["offered_by"]] == ["example/pricing"]


def test_a_behavior_contract_is_a_contract_of_its_own(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT)
    (row,) = _answer(store, "example.behavior/price@1")["touched"]
    assert (row["product_id"], row["contract_kind"]) == ("example/shop", "behavior")


# ── AC-2 ─────────────────────────────────────────────────────────────────────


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
    assert set(_touched(_answer(store))) == {"example/shop"}


# ── AC-3 ─────────────────────────────────────────────────────────────────────


def test_two_versions_of_a_contract_stay_apart(store: syn.Store) -> None:
    second = syn.package("example/pricing", offers=[V2], build="2")
    modern = syn.package("example/kiosk", syn.record(second, V2))
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.THROUGH, modern)
    store.add(second, syn.LATER)
    assert set(_touched(_answer(store, V2))) == {"example/kiosk"}
    assert set(_touched(_answer(store, V1))) == {"example/shop", "example/portal"}


# ── AC-4 ─────────────────────────────────────────────────────────────────────


def test_a_receipt_is_evidence_about_its_exact_package_and_keeps_its_grade(store: syn.Store) -> None:
    rebuilt = syn.package("example/shop", syn.record(syn.PROVIDER, V1), build="2")
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.THROUGH, syn.receipt(syn.DIRECT))
    rows = {r["product_id"]: r["conformance"] for r in _answer(store)["touched"]}
    assert rows["example/portal"] == []  # not the package the receipt judged
    (shown,) = rows["example/shop"]
    assert (shown["evidence_grade"], shown["canonical"], shown["authority_admitted"]) == (syn.REHEARSAL, False, False)
    store.add(rebuilt, syn.LATER)
    rows = {r["product_id"]: r["conformance"] for r in _answer(store)["touched"]}
    assert rows["example/shop"] == []  # the receipt does not carry over to another build


@pytest.mark.parametrize("grade", ["canonical", syn.REHEARSAL, "synthetic_test"])
def test_only_the_canonical_grade_is_canonical(store: syn.Store, grade: str) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.receipt(syn.DIRECT, grade=grade))
    ((shown,),) = [r["conformance"] for r in _answer(store)["touched"]]
    assert shown["evidence_grade"] == grade
    assert shown["canonical"] is (grade == "canonical")


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5])
def test_a_receipt_adds_no_dependency_and_one_without_a_package_is_listed(store: syn.Store, version: int) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT)
    before = _answer(store)
    stated = syn.receipt(syn.DIRECT, version=version)
    store.add(stated)
    payloads, account = impact.lower(store.documents())
    after = impact.answer(payloads, account, V1)
    assert _touched(after) == _touched(before)
    assert after["covers"] == before["covers"]
    named = version >= 4
    assert account["receipts_naming_no_package"] == ([] if named else [stated["receipt_identity"]])
    assert len(_rows(payloads, "attests")) == int(named)


# ── AC-5 and AC-10 ───────────────────────────────────────────────────────────


def test_an_answer_states_what_it_covers_and_a_product_outside_is_not_observed(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT)
    answer = _answer(store)
    assert [c["product_id"] for c in answer["covers"]] == ["example/pricing", "example/shop"]
    assert "example/portal" not in json.dumps(answer["touched"])
    assert "not observed" in answer["outside"]
    assert "unaffected" in answer["outside"]
    unseen = _answer(store, "example.contract/never-seen@1")
    assert (unseen["contract_observed"], unseen["touched"]) == (False, [])
    assert unseen["covers"] == answer["covers"]
    assert unseen["limits"] == list(impact.LIMITS)


def test_a_layer_whose_manifest_was_not_supplied_is_listed(store: syn.Store) -> None:
    store.add(syn.THROUGH)
    answer = _answer(store)
    assert answer["touched"] == []
    (covered,) = answer["covers"]
    assert covered["layers_not_read"] == [
        {"product_id": "example/shop", "manifest_digest": impact.sha256(impact.canonical(syn.DIRECT))}
    ]


def _needing(*requires: dict[str, Any], related: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    stated = syn.product_manifest("example/shop", list(requires), related=related)
    return [syn.package("example/shop", needs=stated["manifest_digest"]), stated]


def test_a_required_product_without_a_record_is_unknown_and_not_absent(store: syn.Store) -> None:
    need = {"capability_ref": syn.capability(V1), "contract_refs": [V1]}
    _add_all(store, *_needing(need, related=("example/pricing",)))
    answer = _answer(store)
    (row,) = answer["touched"]
    assert (row["support"], row["provider"], row["path"]) == ("required_without_record", None, ["example/shop", V1])
    (covered,) = answer["covers"]
    assert covered["required_without_record"] == [need]
    assert covered["related_products_without_record"] == ["example/pricing"]


def test_a_requirement_that_names_no_contract_is_listed_without_a_guess(store: syn.Store) -> None:
    _add_all(store, *_needing({"capability_ref": syn.capability(V1)}))
    answer = _answer(store)
    assert answer["touched"] == []
    assert answer["covers"][0]["required_without_record"] == [
        {"capability_ref": syn.capability(V1), "contract_refs": []}
    ]


def test_without_a_product_manifest_the_requirements_are_unknown(store: syn.Store) -> None:
    store.add(syn.DIRECT)
    (covered,) = _answer(store)["covers"]
    assert covered["requirements_stated"] is False
    assert covered["required_without_record"] is None
    assert covered["related_products_without_record"] is None


def test_what_the_compiler_accepts_and_should_not_is_shown(store: syn.Store) -> None:
    rival = syn.package("example/rates", offers=[V1])
    other = syn.package("example/pricing", offers=[V1], build="2")
    left = syn.package("example/left", syn.record(other, V1), offers=["example.contract/left@1"])
    top = syn.package(
        "example/top", syn.record(left, "example.contract/left@1"), syn.record(syn.PROVIDER, V1), syn.record(rival, V1)
    )
    _add_all(store, syn.PROVIDER, rival, left, top)
    (covered,) = [c for c in _answer(store)["covers"] if c["product_id"] == "example/top"]
    assert {i["kind"] for i in covered["irregularities"]} == {
        "one_contract_from_two_providers",
        "one_package_at_two_digests",
    }
    assert covered["irregularities"][0]["providers"] == ["example/pricing", "example/rates"]


# ── AC-6 ─────────────────────────────────────────────────────────────────────


def test_any_order_and_any_repeat_give_the_same_facts(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.THROUGH, syn.closure(syn.DIRECT), syn.receipt(syn.DIRECT))
    first = impact.lower(store.documents())
    store.entries = [*reversed(store.entries), *store.entries]
    assert impact.lower(store.documents()) == first


def test_an_older_compilation_does_not_replace_a_newer_one(store: syn.Store) -> None:
    without = syn.package("example/shop", build="2")
    _add_all(store, syn.PROVIDER)
    store.add(without, syn.LATER)
    store.add(syn.DIRECT, syn.FIRST)  # read last, published first
    (row,) = _answer(store)["touched"]
    assert (row["status"], row["observed_at"]) == ("unconfirmed", syn.FIRST)
    again = syn.package("example/shop", syn.record(syn.PROVIDER, V1), build="3")
    store.add(again, syn.LAST)
    (row,) = _answer(store)["touched"]
    assert (row["status"], row["observed_at"]) == ("confirmed", syn.LAST)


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


# ── AC-7 ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["package", "product", "closure", "receipt"])
def test_a_document_that_does_not_verify_is_refused_by_name(store: syn.Store, kind: str) -> None:
    body = {
        "package": syn.DIRECT,
        "product": syn.product_manifest("example/shop", []),
        "closure": syn.closure(syn.DIRECT),
        "receipt": syn.receipt(syn.DIRECT),
    }[kind]
    entry = store.add(body)
    path = store.root / entry["path"]
    changed = path.read_text(encoding="utf-8").replace("example/shop", "example/shoq")
    path.write_text(changed, encoding="utf-8")
    with pytest.raises(impact.ImpactError, match=f"^{entry['path']}: digest does not verify"):
        store.documents()


def test_a_receipt_with_a_digest_of_its_own_choice_is_refused(store: syn.Store) -> None:
    store.add(syn.receipt(syn.DIRECT) | {"evidence_grade": "canonical"})
    with pytest.raises(impact.ImpactError, match="digest does not verify"):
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
    store.add(syn.DIRECT)["schema"] = impact.PRODUCT
    with pytest.raises(impact.ImpactError, match="the file says"):
        store.documents()


@pytest.mark.parametrize("published_at", [None, "yesterday", "2026-12-28T00:00:00"])
def test_a_publication_without_a_time_is_refused(store: syn.Store, published_at: str | None) -> None:
    store.add(syn.DIRECT)["publication"]["published_at"] = published_at
    with pytest.raises(impact.ImpactError, match="published_at"):
        store.documents()


def test_documents_that_disagree_about_one_package_are_refused(store: syn.Store) -> None:
    stated = syn.closure(syn.DIRECT) | {"consumed_packages": []}
    _add_all(store, syn.DIRECT, stated)
    documents = store.documents()
    with pytest.raises(impact.ImpactError, match="states other consumed packages"):
        impact.lower(documents)


def test_a_verified_document_without_its_fields_is_refused_by_name(store: syn.Store) -> None:
    body = {k: v for k, v in syn.closure(syn.DIRECT).items() if k != "package"}
    entry = store.add(body)
    documents = store.documents()
    with pytest.raises(impact.ImpactError, match=f"^{entry['path']}: not a complete"):
        impact.lower(documents)


def test_the_command_writes_nothing_when_it_refuses(store: syn.Store, capsys: pytest.CaptureFixture[str]) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT)
    argv = ["--root", str(store.root), "--index", str(store.index()), "--out", "out", "--contract", V1]
    assert impact.main(argv) == 0
    written = {p.name: p.read_text(encoding="utf-8") for p in (store.root / "out").iterdir()}
    assert set(written) == {"batches.jsonl", "account.jsonl", "answers.jsonl"}
    (answer,) = [json.loads(line) for line in written["answers.jsonl"].splitlines()[1:]]
    assert set(_touched(answer)) == {"example/shop"}
    store.entries[0]["digest"] = "sha256:" + "0" * 64
    store.index()
    argv[5] = "refused"
    assert impact.main(argv) == 1
    assert "0.yaml: digest does not verify" in capsys.readouterr().err
    assert not (store.root / "refused").exists()


# ── The rows and the pack ────────────────────────────────────────────────────


def test_every_row_fits_the_engines_contract_and_the_pack(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.THROUGH, syn.closure(syn.DIRECT), syn.receipt(syn.DIRECT))
    payloads, account = impact.lower(store.documents())
    spec = validate_native_bytes(PACK.read_bytes())
    assert spec.domain.id == impact.TENANT == account["tenant"]
    endpoints = {e.path.rsplit("/", 1)[1]: e for e in spec.sync.endpoints}
    assert set(endpoints) == {*impact.NODE_TYPES, *impact.EDGE_TYPES}
    properties = {n.label: {p.name for p in n.properties} for n in spec.ontology.nodes}
    for payload in payloads:
        entity_type, batch = payload["entity_type"], payload["batch"]
        assert len(batch) <= MAX_RELATIONSHIP_BATCH
        if entity_type in impact.EDGE_TYPES:
            assert endpoints[entity_type].targetedge == impact.EDGE_TYPES[entity_type]
            normalize_relationship_rows(batch)
            continue
        label, key = impact.NODE_TYPES[entity_type]
        assert (endpoints[entity_type].targetnode, endpoints[entity_type].idproperty) == (label, key)
        assert {name for row in batch for name in row} <= properties[label]
