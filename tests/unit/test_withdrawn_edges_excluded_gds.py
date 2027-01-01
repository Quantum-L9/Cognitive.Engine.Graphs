"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, gds, resolution, causal, withdrawal, m2-l9, withdrawn-readers]
owner: engine-team
status: active
--- /L9_META ---

WITHDRAWN-READERS (PR-B): under ``withdrawn_edges_excluded_enabled`` (which requires
``relationship_withdrawal_enabled``) the remaining readers skip an edge marked ``_withdrawn``, in
Cypher: the GDS Louvain projection (the native one routes to the Cypher projection), the
nodeSimilarity projection, the co-occurrence, reinforcement, temporal-recency and causal-chain GDS
jobs, resolve degree, structural similarity, and causal attribution.

The two projections keep their native form while the database answers that nothing they read is
withdrawn (CEG-COMMUNITY-NATIVE). The recorder here gives no such answer, so the filtered form is used.

Off (either flag), every query is byte-identical to before: the goldens are the sha256 of each
reader's recorded queries and parameters, taken on the PR-A head ab5e34b (before this change).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from neo4j.exceptions import ServiceUnavailable

from engine.config.schema import DomainSpec, GDSJobScheduleSpec, GDSJobSpec, GDSProjectionSpec
from engine.config.settings import settings

pytestmark = pytest.mark.unit

FLAG = "withdrawn_edges_excluded_enabled"
BASE = "relationship_withdrawal_enabled"
LIVE = "coalesce({var}._withdrawn, false) = false"
LIVE_PATH = "all(_wx IN relationships({var}) WHERE coalesce(_wx._withdrawn, false) = false)"

# sha256 of each reader's recorded transcript, on the PR-A head ab5e34b (before this change).
GOLDEN = {
    "louvain_native": "f8ec5265f4a97450b94e9d95c6733a22a4d4630da149a3fed3601cf2e97b55b0",
    "louvain_projected": "3c05d655bcfbab56d18f24c7d6a8098a0bcd37b158221e23717867a48fae73ed",
    "node_similarity": "09862e5a88c8a5fdf3c52e6259d366c6b03c9b61d952379d862d712d485c433a",
    "cooccurrence": "700f9b7b87c3ed9fecd1eb50d6fc749d2ab51381abd95fe2d9a160f8938b3b12",
    "reinforcement": "b8426cd338296f76dbd95d3416ff36e9907a16ec8a6728b276d809ff77b5de5c",
    "temporal_recency": "b7f0b8d402e94f92480a627f3146735d3d98238c069e517f2b6d02eccd5207d7",
    "temporal_recency_decaying": "8c671ea2623aab8b7d02a6ec4ca67386e8ce5b2bba0653b8675431059213f6c0",
    "causal_chain_scoring": "5313943452ebc248e1746d1a6ddc4036af1549e2d908f91fdc18d8514e29abe9",
    "resolve_degree": "cf8f512b2abc04c2ba2b3bc17565983608c3ba68f8d6dbf659dbb4abefca2e44",
    "resolve_degree_legacy": "d49c8f98cd55e56bc63594801caf76391f578ccf5874923459bf2c9bd01aa36b",
    "structural_similarity": "72d2867e9f04664c1c46ee1429aaaa1426c1e42b0bf897f56b5581cb2cca0d2a",
    "attribution": "1c76d5ea5f0f536e7872c5b4d00d2da20eded89cd165e011a4e180e59d030e12",
}


class _Row(dict):  # type: ignore[type-arg]
    """A result row answering any column with 0, so every reader runs to its last query."""

    def __missing__(self, key: str) -> int:
        return 0


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def execute_query(
        self, cypher: str = "", parameters: dict[str, Any] | None = None, database: str = "", **_: Any
    ) -> list[dict[str, Any]]:
        params = {k: "<now>" if k == "as_of" else v for k, v in (parameters or {}).items()}  # wall clock
        self.calls.append({"cypher": cypher, "parameters": sorted(params.items(), key=str)})
        return [_Row()]

    async def execute_write(self, cypher: str = "", parameters: dict[str, Any] | None = None, **kwargs: Any) -> Any:
        return await self.execute_query(cypher, parameters, **kwargs)


def _spec(*, causal: bool = False) -> DomainSpec:
    node = {"managedby": "sync"}
    edge = {"from": "Site", "to": "Site", "direction": "DIRECTED", "category": "transaction", "managedby": "sync"}
    raw: dict[str, Any] = {
        "domain": {"id": "withdrawn-gds", "name": "Withdrawn GDS", "version": "0.0.1"},
        "ontology": {
            "nodes": [
                {**node, "label": "Site", "candidate": True, "properties": [{"name": "sid", "type": "string"}]},
                {**node, "label": "Query", "queryentity": True, "properties": [{"name": "qid", "type": "string"}]},
            ],
            "edges": [{**edge, "type": "LINKS"}],
        },
        "matchentities": {
            "candidate": [{"label": "Site", "matchdirection": "d1"}],
            "queryentity": [{"label": "Query", "matchdirection": "d1"}],
        },
        "queryschema": {"matchdirections": ["d1"], "fields": []},
        "gates": [],
        "scoring": {"dimensions": []},
        "sync": {
            "endpoints": [
                {"path": "/v1/sync/sites", "targetnode": "Site", "idproperty": "sid", "batchstrategy": "UNWINDMERGE"}
            ]
        },
        "feedbackloop": {"enabled": False, "outcome_node_label": "SiteOutcome"},
        "causal": {"enabled": causal, "causal_edges": [{"edge_type": "LINKS", "source_label": "Site"}]},
    }
    raw["causal"]["causal_edges"][0]["target_label"] = "Site"
    return DomainSpec.model_validate(raw)


def _job(algorithm: str, **fields: Any) -> GDSJobSpec:
    declared: dict[str, Any] = {"writeproperty": "cluster", "sourceedge": "LINKS", "writeedge": "CO_LINKS"}
    declared["writeproperties"] = [
        {"negative_writeedge": "AVOIDS"},
        {"positive_writeedge": "PREFERS"},
        {"timestamp_property": "created_at"},
        {"outcome_property": "outcome"},
    ]
    return GDSJobSpec(
        name=f"{algorithm.lower()}_job",
        algorithm=algorithm,
        schedule=GDSJobScheduleSpec(type="manual"),
        projection=GDSProjectionSpec(nodelabels=["Site"], edgetypes=["LINKS"]),
        **(declared | fields),
    )


async def _gds(name: str, driver: _Recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.gds.scheduler import GDSScheduler

    scheduler = GDSScheduler(_spec(causal=name == "causal_chain_scoring"), driver)  # type: ignore[arg-type]
    # The decaying recency writer is the default; the legacy one is its rollback.
    monkeypatch.setattr(settings, "gds_temporal_recency_decay_existing", name == "temporal_recency_decaying")
    if name == "node_similarity":
        monkeypatch.setattr(settings, "gds_node_similarity_enabled", True)
    if name == "louvain_projected":
        monkeypatch.setattr(settings, "gds_projection_evidence_filter_enabled", True)
    method, job = {
        "louvain_native": ("_run_louvain", _job("louvain")),
        "louvain_projected": ("_run_louvain", _job("louvain")),
        "node_similarity": ("_run_node_similarity", _job("nodeSimilarity", writeedge="SIMILAR_TO")),
        "cooccurrence": ("_run_cooccurrence", _job("cooccurrence")),
        "reinforcement": ("_run_reinforcement", _job("reinforcement")),
        "temporal_recency": ("_run_temporal_recency", _job("temporalrecency")),
        "temporal_recency_decaying": ("_run_temporal_recency", _job("temporalrecency")),
        "causal_chain_scoring": ("_run_causal_chain_scoring", _job("causalchainscoring")),
    }[name]
    await getattr(scheduler, method)(job)


async def _resolution(name: str, driver: _Recorder, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.config.schema import SemanticRegistrySpec
    from engine.resolution.resolver import EntityResolver
    from engine.resolution.similarity import SimilarityScorer

    spec = _spec()
    registry = SemanticRegistrySpec(enabled=True)
    if name == "structural_similarity":
        scorer = SimilarityScorer(registry, driver, spec.domain.id, spec)  # type: ignore[arg-type]
        await scorer._structural_similarity("s1", "s2", "Site")
        return
    monkeypatch.setattr(settings, "entity_resolution_merge_integrity", name == "resolve_degree")
    resolver = EntityResolver(registry, driver, spec.domain.id, spec)  # type: ignore[arg-type]
    await resolver._find_canonical(["s1", "s2"], "Site")


async def _attribution(driver: _Recorder) -> None:
    from engine.causal.attribution import AttributionCalculator

    await AttributionCalculator(driver, _spec(causal=True)).compute_attribution("out-1")  # type: ignore[arg-type]


async def _transcript(name: str, monkeypatch: pytest.MonkeyPatch) -> tuple[str, _Recorder]:
    driver = _Recorder()
    if name in ("resolve_degree", "resolve_degree_legacy", "structural_similarity"):
        await _resolution(name, driver, monkeypatch)
    elif name == "attribution":
        await _attribution(driver)
    else:
        await _gds(name, driver, monkeypatch)
    digest = hashlib.sha256(json.dumps(driver.calls, separators=(",", ":"), default=repr).encode()).hexdigest()
    return digest, driver


def _cypher(driver: _Recorder) -> str:
    return "\n".join(call["cypher"] for call in driver.calls)


def _flags(monkeypatch: pytest.MonkeyPatch, *, base: bool, flag: bool) -> None:
    monkeypatch.setattr(settings, BASE, base)
    monkeypatch.setattr(settings, FLAG, flag)


@pytest.mark.parametrize("name", sorted(GOLDEN))
@pytest.mark.parametrize(("base", "flag"), [(False, False), (True, False), (False, True)])
async def test_off_is_byte_identical(monkeypatch: pytest.MonkeyPatch, name: str, base: bool, flag: bool) -> None:
    _flags(monkeypatch, base=base, flag=flag)
    digest, driver = await _transcript(name, monkeypatch)
    assert "_withdrawn" not in _cypher(driver)
    assert digest == GOLDEN[name]


# The filtered form of each reader, with both flags on.
EXPECTED_ON = {
    "louvain_native": "OPTIONAL MATCH (source)-[r]->(target) WHERE type(r) IN $edge_types AND ",
    "louvain_projected": LIVE.format(var="r") + "\nWITH gds.graph.project(",
    "node_similarity": "AND coalesce(r._withdrawn, false) = false\nWITH gds.graph.project(",
    "cooccurrence": "-[_wa:LINKS]->(common)<-[_wb:LINKS]-",
    "reinforcement": "AND " + LIVE.format(var="t"),
    "temporal_recency": "WHERE t.created_at IS NOT NULL AND " + LIVE.format(var="t"),
    "temporal_recency_decaying": "WHERE t.created_at IS NOT NULL AND " + LIVE.format(var="t"),
    "causal_chain_scoring": "->(effect) WHERE " + LIVE_PATH.format(var="path"),
    "resolve_degree": "WHERE type(r) <> 'RESOLVED_FROM'\n        AND " + LIVE.format(var="r") + "\n        WITH ",
    "resolve_degree_legacy": "OPTIONAL MATCH (e)-[r]-() WHERE " + LIVE.format(var="r"),
    "structural_similarity": "-[_wa]-(neighbor_a) WHERE " + LIVE.format(var="_wa"),
    "attribution": "->(outcome)\nWHERE " + LIVE_PATH.format(var="path") + "\nRETURN ",
}


@pytest.mark.parametrize("name", sorted(GOLDEN))
async def test_on_filters_every_reader(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    _flags(monkeypatch, base=True, flag=True)
    _, driver = await _transcript(name, monkeypatch)
    assert EXPECTED_ON[name] in _cypher(driver)


async def test_on_the_native_louvain_projection_routes_to_the_cypher_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A native projection cannot test ``_withdrawn``: without a clear answer that none is, it is not used."""
    _flags(monkeypatch, base=True, flag=True)
    _, driver = await _transcript("louvain_native", monkeypatch)
    cypher = _cypher(driver)
    assert "gds.graph.project($graph_name, [" not in cypher
    assert "WITH gds.graph.project($graph_name, source, target" in cypher


class _Answering(_Recorder):
    """A recorder that answers the withdrawal question, each time with the next of ``answers`` (the last one stays)."""

    def __init__(self, *answers: Any) -> None:
        super().__init__()
        self.answers = list(answers)

    async def execute_query(self, cypher: str = "", *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        found = await super().execute_query(cypher, *args, **kwargs)
        if "AS withdrawn" not in cypher:
            return found
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def forms(self) -> list[str]:
        forms = {"CALL gds.graph.project(": "native", "WITH gds.graph.project(": "filtered"}
        return [form for call in self.calls for text, form in forms.items() if text in call["cypher"]]

    def questions(self) -> list[str]:
        return [call["cypher"] for call in self.calls if "AS withdrawn" in call["cypher"]]


NONE = [{"withdrawn": False}]
DOWN = ServiceUnavailable("no server")
UNCLEAR = [[{"withdrawn": True}], [{"withdrawn": None}], [{"withdrawn": 0}], [{"other": False}], [], DOWN]


@pytest.mark.parametrize("name", ["louvain_native", "node_similarity"])
async def test_on_a_projection_stays_native_only_on_a_clear_answer(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    _flags(monkeypatch, base=True, flag=True)
    driver = _Answering(NONE)
    await _gds(name, driver, monkeypatch)
    assert driver.forms() == ["native"]
    assert len(driver.questions()) == 2  # before the projection and over the finished one
    for answer in UNCLEAR:
        driver = _Answering(answer)
        await _gds(name, driver, monkeypatch)
        assert driver.forms() == ["filtered"], answer
        driver = _Answering(NONE, answer)  # the second answer is the one that is not clear
        await _gds(name, driver, monkeypatch)
        assert driver.forms() == ["native", "filtered"], answer
        names = [str(call["cypher"]).split("gds.")[-1] for call in driver.calls if "gds." in call["cypher"]]
        write = next(i for i, text in enumerate(names) if ".write(" in text)
        assert all(".write(" not in text for text in names[write + 1 :])  # one write, from the filtered projection
        assert any(text.startswith("graph.drop") for text in names[:write])


async def test_on_every_stability_run_asks_for_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.gds.scheduler import GDSScheduler

    _flags(monkeypatch, base=True, flag=True)
    driver = _Answering(NONE, NONE, [{"withdrawn": True}])
    job = _job("louvain", stability_runs=3)
    result = await GDSScheduler(_spec(), driver).execute_job(job)  # type: ignore[arg-type]
    assert result["status"] == "success", result
    assert driver.forms() == ["native", "filtered", "filtered"]


@pytest.mark.parametrize(
    "flag",
    [
        "gds_tenant_scoped_projection_enabled",
        "gds_projection_evidence_filter_enabled",
        "gds_projection_qualified_evidence_enabled",
    ],
)
async def test_on_another_reason_for_the_filtered_form_asks_nothing(monkeypatch: pytest.MonkeyPatch, flag: str) -> None:
    from engine.gds.scheduler import GDSScheduler

    _flags(monkeypatch, base=True, flag=True)
    monkeypatch.setattr(settings, flag, True)
    driver = _Answering(NONE)
    await GDSScheduler(_spec(), driver).execute_job(_job("louvain"))  # type: ignore[arg-type]
    assert "native" not in driver.forms()
    assert not driver.questions()


def test_the_question_names_exactly_what_the_job_projects() -> None:
    from engine.gds.scheduler import withdrawn_in_projection_cypher

    job = _job("louvain")
    asked = (
        "RETURN EXISTS {{ MATCH (source)-[r{types}]->(target)\nWHERE NOT (" + LIVE.format(var="r") + ") AND {ends} }}"
    )
    asked += " AS withdrawn"
    job.projection.nodelabels, job.projection.edgetypes = ["Site", "Yard"], ["LINKS", "FEEDS"]
    ends = "(source:Site OR source:Yard) AND (target:Site OR target:Yard)"
    assert withdrawn_in_projection_cypher(job) == asked.format(types=":LINKS|FEEDS", ends=ends)
    job.projection.nodelabels, job.projection.edgetypes = ["*"], ["*"]
    assert withdrawn_in_projection_cypher(job) == asked.format(types="", ends="true AND true")


async def test_on_every_reinforcement_query_is_filtered(monkeypatch: pytest.MonkeyPatch) -> None:
    _flags(monkeypatch, base=True, flag=True)
    _, driver = await _transcript("reinforcement", monkeypatch)
    reads = [call["cypher"] for call in driver.calls if "-[t:LINKS]->" in call["cypher"]]
    assert len(reads) == 2  # positive and negative
    assert all(LIVE.format(var="t") in cypher for cypher in reads)


@pytest.mark.parametrize("name", sorted(GOLDEN))
async def test_a_domains_own_values_reach_its_readers_and_no_other_domains(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """DOMAIN-SETTINGS: a scheduled job asks for its own domain; on there is the process-wide on, elsewhere off."""
    own_values = {BASE.upper(): True, FLAG.upper(): True}
    _flags(monkeypatch, base=False, flag=False)
    monkeypatch.setattr(settings, "domain_setting_overrides", {"another-domain": own_values})
    beside, _ = await _transcript(name, monkeypatch)
    assert beside == GOLDEN[name]
    monkeypatch.setattr(settings, "domain_setting_overrides", {"withdrawn-gds": own_values})
    own, _ = await _transcript(name, monkeypatch)
    monkeypatch.setattr(settings, "domain_setting_overrides", {})
    _flags(monkeypatch, base=True, flag=True)
    process, _ = await _transcript(name, monkeypatch)
    assert own == process != GOLDEN[name]


async def test_one_process_runs_both_forms_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two domains' schedulers in one process: each job keeps its own form, whichever ran before it."""
    from engine.gds.scheduler import GDSScheduler

    _flags(monkeypatch, base=False, flag=False)
    monkeypatch.setattr(settings, "domain_setting_overrides", {"named": {BASE.upper(): True, FLAG.upper(): True}})
    seen: list[tuple[str, bool]] = []
    for domain_id in ("named", "other", "named", "other"):
        spec = _spec()
        spec.domain.id = domain_id
        driver = _Recorder()
        await GDSScheduler(spec, driver)._run_louvain(_job("louvain"))  # type: ignore[arg-type]
        seen.append((domain_id, "_withdrawn" in _cypher(driver)))
    assert seen == [("named", True), ("other", False)] * 2
