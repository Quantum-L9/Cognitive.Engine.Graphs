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

L9-DOMAIN-INTELLIGENCE-EXPANSION-01, lane DIX-FND-2: what a change to a contract touches, by which path, and
how well each link is supported: the answer, closures, receipts, unmet requirements and what was not read. Every product here is invented (``tests/fixtures/l9_facts/contracts/synthetic.py``).
"""

from __future__ import annotations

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
    (offer,) = answer["offered_by"]
    assert (offer["product_id"], offer["status"], offer["observed_at"]) == ("example/pricing", "confirmed", syn.FIRST)


def test_a_behavior_contract_is_a_contract_of_its_own(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT)
    (row,) = _answer(store, "example.behavior/price@1")["touched"]
    assert (row["product_id"], row["contract_kind"]) == ("example/shop", "behavior")


def test_what_the_records_say_of_a_contract_is_stored(store: syn.Store) -> None:
    """The digest a behavior contract was used at, and which package offers a contract."""
    _add_all(store, syn.PROVIDER, syn.DIRECT)
    payloads, _ = impact.lower(store.documents())
    digests = {s["contract_id"]: s.get("contract_digest") for s in _rows(payloads, "dependence-statements")}
    assert digests == {V1: None, "example.behavior/price@1": syn.surface(V1)["behavior_contract_digest"]}
    pricing = impact.sha256(impact.canonical(syn.PROVIDER))
    assert (pricing, V1) in {(e["from_id"], e["to_id"]) for e in _rows(payloads, "offers-contract")}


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


def _needing(requires: list[Any] | None) -> list[dict[str, Any]]:
    stated = syn.product_manifest("example/shop", requires)
    return [syn.package("example/shop", needs=stated["manifest_digest"]), stated]


NEED = {"capability_ref": syn.capability(V1), "contract_refs": [V1]}


def test_an_unmet_requirement_names_capability_and_contract_and_no_provider(store: syn.Store) -> None:
    _add_all(store, *_needing([NEED]))
    payloads, account = impact.lower(store.documents())
    answer = impact.answer(payloads, account, V1)
    assert account["covers"][0]["unmet_requirements"] == [NEED]
    (row,) = answer["required_with_no_package_seen"]
    assert (row["product_id"], row["capability_ref"]) == ("example/shop", NEED["capability_ref"])
    assert row["observed_at"] == syn.FIRST
    assert answer["touched"] == []  # shown, and never a dependence
    assert not [t for t in ("uses-contract", "on-contract", "bound-to") if _rows(payloads, t)]
    assert "example/pricing" not in json.dumps([payloads, answer["touched"], answer["offered_by"]])
    (relation,) = answer["product_relations"]  # lane DIX-IMP-NODE: shown as a declaration, and as nothing else
    assert (relation["note"], relation["provider"]) == (impact.NOT_A_LINK, "example/pricing")
    assert "holds for that build only" in " ".join(answer["limits"])


def test_a_later_build_that_was_given_the_package_has_no_unmet_requirement(store: syn.Store) -> None:
    _add_all(store, *_needing([NEED]))
    given = syn.record(syn.PROVIDER, V1)
    stated = syn.product_manifest("example/shop", [NEED], given)
    _add_all(store, syn.package("example/shop", given, needs=stated["manifest_digest"]), stated, at=syn.LATER)
    answer = _answer(store)
    assert [c["unmet_requirements"] for c in answer["covers"]] == [[NEED], []]
    assert [r["observed_at"] for r in answer["required_with_no_package_seen"]] == [syn.FIRST]
    assert {t["status"] for t in answer["touched"]} == {"confirmed"}


@pytest.mark.parametrize("need", [syn.capability(V1), {"capability_ref": syn.capability(V1)}])
def test_a_requirement_that_names_no_contract_is_listed_without_one(store: syn.Store, need: Any) -> None:
    _add_all(store, *_needing([need]))
    answer = _answer(store)
    assert answer["covers"][0]["unmet_requirements"] == [{"capability_ref": syn.capability(V1), "contract_refs": []}]
    assert answer["required_with_no_package_seen"] == []


def test_where_no_product_manifest_says_the_requirements_are_unknown(store: syn.Store) -> None:
    store.add(syn.DIRECT)
    assert _answer(store)["covers"][0]["unmet_requirements"] is None


def test_a_product_manifest_without_capabilities_leaves_them_unknown(store: syn.Store) -> None:
    _add_all(store, *_needing(None))
    assert _answer(store)["covers"][0]["unmet_requirements"] is None


def test_a_product_manifest_of_another_schema_is_refused_and_answers_nothing(store: syn.Store) -> None:
    package, stated = _needing([NEED])
    store.add(package)
    store.add(stated)["schema"] = "l9.product-manifest/v2"
    with pytest.raises(impact.ImpactError, match="unknown schema 'l9.product-manifest/v2'"):
        store.documents()
    store.entries.pop()
    assert _answer(store)["covers"][0]["unmet_requirements"] is None


def test_a_product_manifest_of_no_supplied_package_is_listed(store: syn.Store) -> None:
    store.add(syn.DIRECT)
    stated = syn.product_manifest("example/shop", [NEED])
    store.add(stated)
    _, account = impact.lower(store.documents())
    assert account["product_manifests_of_no_supplied_package"] == ["product-manifest:" + stated["manifest_digest"]]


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


def test_evidence_names_every_document_that_was_read_and_no_other(store: syn.Store) -> None:
    closed = store.add(syn.closure(syn.DIRECT))
    assert _answer(store)["touched"][0]["evidence_refs"] == ["closure:" + closed["digest"]]
    read = store.add(syn.DIRECT)
    (row,) = _answer(store)["touched"]
    assert row["evidence_refs"] == ["closure:" + closed["digest"], "package-manifest:" + read["digest"]]


def test_which_is_newer_is_told_within_one_second(store: syn.Store) -> None:
    store.add(syn.DIRECT, "2026-12-28T00:00:00.100000Z")
    store.add(syn.package("example/shop", build="2"), "2026-12-28T00:00:00.900000Z")
    (row,) = _answer(store)["touched"]
    assert (row["status"], row["observed_at"]) == ("unconfirmed", "2026-12-28T00:00:00.100000Z")
    store.add(syn.package("example/shop", syn.record(syn.PROVIDER, V1), build="3"), "2026-12-28T00:00:00.900001Z")
    (row,) = _answer(store)["touched"]
    assert (row["status"], row["observed_at"]) == ("confirmed", "2026-12-28T00:00:00.900001Z")


def test_of_two_builds_at_one_time_only_what_both_state_has_a_status(store: syn.Store) -> None:
    """Nobody can tell which build is newer, so a use or an offer that one of them states is not known."""
    _add_all(store, syn.PROVIDER, syn.package("example/pricing", build="2"))
    _add_all(store, syn.DIRECT, syn.package("example/shop", build="2"))
    answer = _answer(store)
    assert [row["status"] for row in [*answer["touched"], *answer["offered_by"]]] == [None, None]
    both = [syn.package("example/shop", syn.record(syn.PROVIDER, V1), build=build) for build in "34"]
    _add_all(store, *both, at=syn.LATER)
    assert [row["status"] for row in _answer(store)["touched"]] == ["confirmed", "confirmed"]


def test_two_builds_at_one_time_that_both_offer_a_contract_are_both_named(store: syn.Store) -> None:
    again = syn.package("example/pricing", offers=[V1], build="2")
    _add_all(store, syn.PROVIDER, again)
    digests = {impact.sha256(impact.canonical(body)) for body in (syn.PROVIDER, again)}
    offers = _answer(store)["offered_by"]
    assert {o["manifest_digest"] for o in offers} == digests
    assert [o["status"] for o in offers] == ["confirmed", "confirmed"]


def test_a_late_rebuild_of_old_source_counts_as_newer_and_the_answer_says_so(store: syn.Store) -> None:
    store.add(syn.package("example/shop", build="2"), syn.FIRST, revision="example-org/shop@new")
    store.add(syn.DIRECT, syn.LATER, revision="example-org/shop@old")
    answer = _answer(store)
    (row,) = answer["touched"]
    assert (row["status"], row["observed_at"]) == ("confirmed", syn.LATER)
    assert row["source_revisions"] == ["example-org/shop@old"]
    assert [c["source_revisions"] for c in answer["covers"]] == [["example-org/shop@new"], ["example-org/shop@old"]]
    assert "a late rebuild of old source counts as newer" in " ".join(answer["limits"])


def test_a_closure_shows_its_own_source_revision_and_refuses_another(store: syn.Store) -> None:
    store.add(syn.DIRECT)
    entry = store.add(syn.closure(syn.DIRECT, revision="example-org/shop@one"))
    assert _answer(store)["touched"][0]["source_revisions"] == ["example-org/shop@one"]
    entry["publication"]["source_revision"] = "example-org/shop@two"
    with pytest.raises(impact.ImpactError, match="different source revisions"):
        store.documents()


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


def test_the_command_writes_the_answer_that_was_asked_for(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT)
    argv = ["--root", str(store.root), "--index", str(store.index()), "--out", "out", "--contract", V1]
    assert impact.main(argv) == 0
    written = {p.name: p.read_text(encoding="utf-8") for p in (store.root / "out").iterdir()}
    assert set(written) == {"batches.jsonl", "account.jsonl", "answers.jsonl"}
    (answer,) = [json.loads(line) for line in written["answers.jsonl"].splitlines()[1:]]
    assert set(_touched(answer)) == {"example/shop"}


def test_every_row_of_every_kind_fits_the_engines_contract(store: syn.Store) -> None:
    _add_all(store, syn.PROVIDER, syn.DIRECT, syn.THROUGH, syn.closure(syn.DIRECT), syn.receipt(syn.DIRECT))
    payloads, _ = impact.lower(store.documents())
    assert {p["entity_type"] for p in payloads} == {*impact.NODE_TYPES, *impact.EDGE_TYPES}
    supplied = {entry["digest"] for entry in store.entries}
    for payload in payloads:
        assert len(payload["batch"]) <= MAX_RELATIONSHIP_BATCH
        if payload["entity_type"] in impact.EDGE_TYPES:
            normalize_relationship_rows(payload["batch"])
            assert {row["source_ref"].split("@")[-1].split("#")[0] for row in payload["batch"]} <= supplied
