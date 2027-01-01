"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [kge]
tags: [kge, lifecycle]
owner: engine-team
status: active
--- /L9_META ---

Authoritative, tenant-scoped CompoundE3D lifecycle.

This module is deliberately small: it is the bridge between an admitted
DomainSpec/GraphDriver and the already-existing CompoundE3D implementation.
It does not create a registry or a second scoring path.  Scores are written at
exactly ``(candidate, relation)`` grain and are query-independent.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any

from engine.causal.identity import node_id_property
from engine.config.schema import DomainSpec, KGESpec
from engine.graph.driver import GraphDriver
from engine.kge.compound_e3d import CompoundE3D, CompoundE3DConfig
from engine.kge.transformations import transformation_from_dict
from engine.utils.security import sanitize_label
from engine.utils.withdrawn_edges import live_edge, withdrawn_edges_excluded


class KGERuntimeError(RuntimeError):
    """A lifecycle stage refused or failed; no activation receipt is valid."""


@dataclass(frozen=True)
class KGETriple:
    head: str
    relation: str
    tail: str
    head_label: str
    tail_label: str


@dataclass(frozen=True)
class KGEModelReceipt:
    status: str
    tenant: str
    domain_id: str
    spec_digest: str
    graph_snapshot_fingerprint: str
    model_id: str
    model: str
    embedding_dim: int
    training_relations: tuple[str, ...]
    triple_count: int
    icp_cohort: tuple[str, ...]
    model_persisted: bool
    score_count: int
    write_verified: bool

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["training_relations"] = list(self.training_relations)
        value["icp_cohort"] = list(self.icp_cohort)
        return value


def _digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def spec_digest(spec: DomainSpec) -> str:
    """Digest the complete admitted spec, not a caller-provided alias."""
    return "sha256:" + _digest(spec.model_dump(mode="json"))


def extract_triples(rows_by_edge: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> tuple[KGETriple, ...]:
    """Normalize graph rows deterministically and reject missing identity."""
    triples: list[KGETriple] = []
    for edge, rows in rows_by_edge:
        for row in rows:
            required = ("head", "tail", "head_label", "tail_label", "relation")
            if any(row.get(key) in (None, "") for key in required):
                raise KGERuntimeError("KGE extraction refused: graph row is missing declared identity")
            triples.append(
                KGETriple(
                    head=str(row["head"]),
                    relation=str(row["relation"]),
                    tail=str(row["tail"]),
                    head_label=str(row["head_label"]),
                    tail_label=str(row["tail_label"]),
                )
            )
    return tuple(sorted(set(triples), key=lambda t: (t.relation, t.head_label, t.head, t.tail_label, t.tail)))


async def extract_graph_triples(
    graph_driver: GraphDriver, tenant: str, domain_id: str, spec: DomainSpec
) -> tuple[KGETriple, ...]:
    """Read only declared ontology edges, filtered to one tenant database.

    An edge its source withdrew is not training evidence, so it is skipped when
    withdrawn-edge exclusion is on.
    """
    if tenant != domain_id:
        raise KGERuntimeError(f"KGE extraction refused: tenant {tenant!r} does not match domain {domain_id!r}")
    selected = set(spec.kge.trainingrelations if spec.kge else ())
    live = f"AND {live_edge('r')} " if withdrawn_edges_excluded(domain_id) else ""
    requests: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for edge in sorted(spec.ontology.edges, key=lambda e: (e.type, e.from_, e.to)):
        if selected and edge.type not in selected:
            continue
        head_label = sanitize_label(edge.from_)
        tail_label = sanitize_label(edge.to)
        relation = sanitize_label(edge.type)
        head_prop = sanitize_label(node_id_property(spec, edge.from_))
        tail_prop = sanitize_label(node_id_property(spec, edge.to))
        pattern = f"(h:{head_label})-[r:{relation}]->(t:{tail_label})"
        returning = (
            f"h.{head_prop} AS head, t.{tail_prop} AS tail, "
            "$head_label AS head_label, $tail_label AS tail_label, $relation AS relation"
        )
        cypher = (
            "MATCH " + pattern + " "
            "WHERE h._tenant = $tenant AND t._tenant = $tenant AND r._tenant = $tenant " + live + "RETURN " + returning
        )
        rows = await graph_driver.execute_read(
            cypher,
            parameters={
                "tenant": tenant,
                "head_label": head_label,
                "tail_label": tail_label,
                "relation": relation,
            },
            database=domain_id,
        )
        requests.append(({"relation": relation}, rows or []))
    return extract_triples(requests)


def graph_snapshot_fingerprint(triples: tuple[KGETriple, ...]) -> str:
    return "sha256:" + _digest([asdict(t) for t in triples])


def deterministic_model_id(tenant: str, domain_id: str, spec_hash: str, snapshot_hash: str, kge: KGESpec) -> str:
    if tenant != domain_id:
        raise KGERuntimeError("KGE model identity refused: tenant/domain mismatch")
    return (
        "kge_"
        + _digest(
            {
                "tenant": tenant,
                "domain": domain_id,
                "spec": spec_hash,
                "snapshot": snapshot_hash,
                "model": kge.model,
                "dim": kge.embeddingdim,
                "seed": kge.seed,
                "relations": sorted(kge.trainingrelations),
            }
        )[:32]
    )


def serialize_model(model: CompoundE3D) -> dict[str, Any]:
    """Return a deterministic JSON-safe model artifact for graph persistence."""
    return {
        "model": "CompoundE3D",
        "embedding_dim": model.dim,
        "seed": model.config.seed,
        "training_relations": sorted(model.config.training_relations),
        "entity_embeddings": {key: value.tolist() for key, value in sorted(model._entity_embeddings.items())},
        "relation_embeddings": {key: value.tolist() for key, value in sorted(model._relation_embeddings.items())},
        "head_ops": {key: [op.to_dict() for op in value] for key, value in sorted(model._head_ops.items())},
        "tail_ops": {key: [op.to_dict() for op in value] for key, value in sorted(model._tail_ops.items())},
        "platt": {"alpha": model._platt_alpha, "beta": model._platt_beta},
    }


def restore_model(artifact: dict[str, Any]) -> CompoundE3D:
    """Restore a model artifact without training or mutating graph state."""
    try:
        dim = int(artifact["embedding_dim"])
        seed = int(artifact["seed"])
        relations = [str(value) for value in artifact["training_relations"]]
        entity_values = artifact["entity_embeddings"]
        relation_values = artifact["relation_embeddings"]
        head_values = artifact["head_ops"]
        tail_values = artifact["tail_ops"]
        platt = artifact["platt"]
    except (KeyError, TypeError, ValueError) as exc:
        raise KGERuntimeError("KGE model restoration refused: malformed artifact") from exc
    model = CompoundE3D(CompoundE3DConfig(embedding_dim=dim, seed=seed, training_relations=relations))
    import numpy as np

    def vectors(values: dict[str, Any], kind: str) -> dict[str, Any]:
        restored: dict[str, Any] = {}
        for key, value in sorted(values.items()):
            vector = np.asarray(value, dtype=np.float64)
            if vector.shape != (dim,) or not np.all(np.isfinite(vector)):
                raise KGERuntimeError(f"KGE model restoration refused: invalid {kind} vector {key!r}")
            restored[str(key)] = vector
        return restored

    model._entity_embeddings = vectors(entity_values, "entity")
    model._relation_embeddings = vectors(relation_values, "relation")
    model._head_ops = {
        str(key): [transformation_from_dict(value) for value in values] for key, values in sorted(head_values.items())
    }
    model._tail_ops = {
        str(key): [transformation_from_dict(value) for value in values] for key, values in sorted(tail_values.items())
    }
    model._platt_alpha = float(platt["alpha"])
    model._platt_beta = float(platt["beta"])
    if not np.isfinite(model._platt_alpha) or not np.isfinite(model._platt_beta):
        raise KGERuntimeError("KGE model restoration refused: non-finite calibration parameters")
    model._trained = True
    return model


def _write_model_cypher() -> str:
    return (
        "MERGE (m:KGEModel {model_id: $model_id}) "
        "SET m._tenant = $tenant, m.domain_id = $domain_id, "
        "m.kge_spec_digest = $spec_digest, "
        "m.kge_graph_snapshot_fingerprint = $snapshot, "
        "m.embedding_dim = $embedding_dim, m.model = $model, "
        "m.artifact_json = $artifact_json "
        "RETURN m.model_id AS model_id"
    )


async def write_model_artifact(
    graph_driver: GraphDriver,
    tenant: str,
    domain_id: str,
    receipt: KGEModelReceipt,
    model: CompoundE3D,
) -> bool:
    """Persist one tenant-bound model artifact before score writeback."""
    if tenant != domain_id or receipt.tenant != tenant:
        raise KGERuntimeError("KGE model persistence refused: tenant/domain mismatch")
    artifact = json.dumps(serialize_model(model), sort_keys=True, separators=(",", ":"))
    rows = await graph_driver.execute_write(
        cypher=_write_model_cypher(),
        parameters={
            "model_id": receipt.model_id,
            "tenant": tenant,
            "domain_id": domain_id,
            "spec_digest": receipt.spec_digest,
            "snapshot": receipt.graph_snapshot_fingerprint,
            "embedding_dim": receipt.embedding_dim,
            "model": receipt.model,
            "artifact_json": artifact,
        },
        database=domain_id,
    )
    if isinstance(rows, dict) and rows.get("records"):
        return any(row.get("model_id") == receipt.model_id for row in rows["records"])
    return True


def _write_cypher(label: str, id_prop: str, score_prop: str) -> str:
    label = sanitize_label(label)
    id_prop = sanitize_label(id_prop)
    score_prop = sanitize_label(score_prop)
    node = f"(n:{label} {{{id_prop}: row.candidate}})"
    assignment = f"n.{score_prop} = row.score"
    return (
        "UNWIND $scores AS row MATCH " + node + " "
        "WHERE n._tenant = $tenant "
        "SET " + assignment + ", n.kge_model_id = $model_id, "
        "n.kge_tenant = $tenant, n.kge_spec_digest = $spec_digest, "
        "n.kge_graph_snapshot_fingerprint = $snapshot "
        "RETURN count(n) AS written"
    )


async def write_scores(
    graph_driver: GraphDriver,
    tenant: str,
    domain_id: str,
    spec: DomainSpec,
    *,
    receipt: KGEModelReceipt,
    scores: list[dict[str, Any]],
) -> int:
    if tenant != domain_id:
        raise KGERuntimeError("KGE writeback refused: tenant/domain mismatch")
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in scores:
        label = sanitize_label(str(row["candidate_label"]))
        relation = sanitize_label(str(row["relation"]))
        grouped.setdefault((label, relation), []).append(
            {"candidate": str(row["candidate"]), "score": float(row["score"])}
        )
    written = 0
    for (label, relation), batch in sorted(grouped.items()):
        prop = sanitize_label("kge_score_" + relation)
        id_prop = sanitize_label(node_id_property(spec, label))
        result = await graph_driver.execute_write(
            cypher=_write_cypher(label, id_prop, prop),
            parameters={
                "scores": batch,
                "tenant": tenant,
                "model_id": receipt.model_id,
                "spec_digest": receipt.spec_digest,
                "snapshot": receipt.graph_snapshot_fingerprint,
            },
            database=domain_id,
        )
        written += int((result or {}).get("written", len(batch))) if isinstance(result, dict) else len(batch)
    return written


async def verify_score_writeback(
    graph_driver: GraphDriver,
    tenant: str,
    domain_id: str,
    spec: DomainSpec,
    *,
    receipt: KGEModelReceipt,
    scores: list[dict[str, Any]],
) -> bool:
    """Verify every expected score property at the declared score grain."""
    if tenant != domain_id or receipt.tenant != tenant:
        raise KGERuntimeError("KGE verification refused: tenant/domain mismatch")
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in scores:
        label = sanitize_label(str(row["candidate_label"]))
        relation = sanitize_label(str(row["relation"]))
        grouped.setdefault((label, relation), []).append(
            {"candidate": str(row["candidate"]), "score": float(row["score"])}
        )
    for (grouped_label, grouped_relation), batch in sorted(grouped.items()):
        label = sanitize_label(grouped_label)
        relation = sanitize_label(grouped_relation)
        id_prop = sanitize_label(node_id_property(spec, label))
        score_prop = sanitize_label("kge_score_" + relation)
        node = f"(n:{label} {{{id_prop}: row.candidate}})"
        score_match = f"n.{score_prop} = row.score"
        result = await graph_driver.execute_read(
            "UNWIND $scores AS row MATCH " + node + " "
            "WHERE n._tenant = $tenant AND n.kge_tenant = $tenant "
            "AND n.kge_model_id = $model_id AND n.kge_spec_digest = $spec_digest "
            "AND n.kge_graph_snapshot_fingerprint = $snapshot "
            "AND " + score_match + " RETURN count(n) AS verified",
            parameters={
                "scores": batch,
                "tenant": tenant,
                "model_id": receipt.model_id,
                "spec_digest": receipt.spec_digest,
                "snapshot": receipt.graph_snapshot_fingerprint,
            },
            database=domain_id,
        )
        actual = int((result[0] or {}).get("verified", 0)) if result else 0
        if actual != len(batch):
            return False
    return True


async def cleanup_lifecycle_writes(
    graph_driver: GraphDriver,
    tenant: str,
    domain_id: str,
    spec: DomainSpec,
    *,
    receipt: KGEModelReceipt,
    scores: list[dict[str, Any]],
) -> None:
    """Remove only the model-owned state from a failed lifecycle attempt."""
    if tenant != domain_id or receipt.tenant != tenant:
        raise KGERuntimeError("KGE cleanup refused: tenant/domain mismatch")
    grouped = {(sanitize_label(str(row["candidate_label"])), sanitize_label(str(row["relation"]))) for row in scores}
    for grouped_label, grouped_relation in sorted(grouped):
        label = sanitize_label(grouped_label)
        relation = sanitize_label(grouped_relation)
        score_prop = sanitize_label("kge_score_" + relation)
        node = f"(n:{label})"
        removal = f"n.{score_prop}"
        await graph_driver.execute_write(
            cypher=(
                "MATCH " + node + " WHERE n._tenant = $tenant AND n.kge_model_id = $model_id "
                "REMOVE " + removal + " "
                "SET n.kge_model_id = null, n.kge_tenant = null, n.kge_spec_digest = null, "
                "n.kge_graph_snapshot_fingerprint = null RETURN count(n) AS cleaned"
            ),
            parameters={"tenant": tenant, "model_id": receipt.model_id},
            database=domain_id,
        )
    await graph_driver.execute_write(
        cypher=(
            "MATCH (m:KGEModel {model_id: $model_id}) WHERE m._tenant = $tenant "
            "DETACH DELETE m RETURN count(m) AS cleaned"
        ),
        parameters={"tenant": tenant, "model_id": receipt.model_id},
        database=domain_id,
    )


async def run_lifecycle(graph_driver: GraphDriver, tenant: str, domain_id: str, spec: DomainSpec) -> KGEModelReceipt:
    if tenant != domain_id or spec.domain.id != tenant:
        raise KGERuntimeError("KGE lifecycle refused: tenant/domain/spec identity mismatch")
    if spec.kge is None:
        raise KGERuntimeError("KGE lifecycle refused: spec has no kge section")
    triples = await extract_graph_triples(graph_driver, tenant, domain_id, spec)
    if not triples:
        raise KGERuntimeError("KGE lifecycle refused: no declared training triples")
    snapshot = graph_snapshot_fingerprint(triples)
    spec_hash = spec_digest(spec)
    model_id = deterministic_model_id(tenant, domain_id, spec_hash, snapshot, spec.kge)
    from engine.kge.parked import construct_compound_e3d

    model = construct_compound_e3d(spec.kge)
    model.train([(t.head, t.relation, t.tail) for t in triples])
    cohort = tuple(sorted({t.head for t in triples}))
    model.build_icp_centroid(list(cohort))
    candidates = {(t.tail, t.tail_label, t.relation) for t in triples}
    scores = [
        {
            "candidate": candidate,
            "candidate_label": label,
            "relation": relation,
            "score": model.score_against_icp(candidate, relation),
        }
        for candidate, label, relation in sorted(candidates)
    ]
    receipt = KGEModelReceipt(
        "kge_staged",
        tenant,
        domain_id,
        spec_hash,
        snapshot,
        model_id,
        spec.kge.model,
        model.dim,
        tuple(sorted(spec.kge.trainingrelations)),
        len(triples),
        cohort,
        False,
        0,
        False,
    )

    async def _persist_write_and_verify() -> tuple[bool, int]:
        persisted = await write_model_artifact(graph_driver, tenant, domain_id, receipt, model)
        if not persisted:
            raise KGERuntimeError("KGE lifecycle refused: model artifact persistence was not verified")
        count = await write_scores(graph_driver, tenant, domain_id, spec, receipt=receipt, scores=scores)
        if not await verify_score_writeback(graph_driver, tenant, domain_id, spec, receipt=receipt, scores=scores):
            raise KGERuntimeError("KGE lifecycle refused: exact score-grain write verification failed")
        return persisted, count

    try:
        persisted, count = await _persist_write_and_verify()
    except Exception as exc:
        try:
            await cleanup_lifecycle_writes(graph_driver, tenant, domain_id, spec, receipt=receipt, scores=scores)
        except Exception as cleanup_exc:
            raise KGERuntimeError(f"KGE lifecycle refused and cleanup failed: {cleanup_exc}") from exc
        if isinstance(exc, KGERuntimeError):
            raise
        raise KGERuntimeError(f"KGE lifecycle refused: writeback failed: {exc}") from exc
    return KGEModelReceipt(
        "kge_activated",
        tenant,
        domain_id,
        spec_hash,
        snapshot,
        model_id,
        spec.kge.model,
        model.dim,
        tuple(sorted(spec.kge.trainingrelations)),
        len(triples),
        cohort,
        persisted,
        count,
        True,
    )
