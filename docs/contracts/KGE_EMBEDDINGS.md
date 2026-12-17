<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, contracts]
tags: [contracts, kge, embeddings]
owner: engine-team
status: active
/L9_META -->

# KGE Embeddings Contract

**Enforces:** `CONTRACT-20` (`contracts/contract_20.yaml`)
**Closes:** Agents wiring embeddings as a side channel or sharing vectors across tenants

## Status: parked, un-park approved

`kge_enabled` and `parked_subsystems_enabled` both default to `False` in
`engine/config/settings.py`. CompoundE3D, the beam search and the Pareto and
cross-dimensional ensembles are parked (`CEG-KGE-PARK`, `docs/PARKED_SUBSYSTEMS.md`).
The operator approved un-parking on 2026-12-17 (`CEG-KGE-UNPARK`). It takes effect only
after the closure conditions recorded there are met.

No production path extracts triples, trains, stores a model or writes a KGE score today.
A pack declaring a `kge`, `variantdiscovery` or `ensembleconfidence` dimension is withheld
at admission while either flag is off (`docs/FEATURE_GATES.md` §1b).

## Rule

Knowledge-graph embeddings are a **scoring dimension**, not a parallel ranking system.
KGE scores feed the same `WITH` clause as every other dimension and are subject to the
same weight ceiling.

## Model

| Property | Value |
|---|---|
| Model | CompoundE3D |
| Default dimension | 256 (`kge_embedding_dim`, must match `KGESpec.embeddingdim`) |
| Confidence threshold | 0.3 (`kge_confidence_threshold`) |
| Training relations | `spec.kge.trainingrelations`. They are not yet enforced against the triples trained on (MATH-03) |
| Link prediction | `CompoundE3D.predict_tail` / `compute_kge_scores` |
| Transformation search | Beam search (`KGEBeamSearchSpec` width 10, depth 3) over operator cascades. Its objective does not yet measure link prediction (KGE-002) |
| Triple scoring | `d = ‖H_r(h) + r − T_r(t)‖`: per-relation operator cascades built by `CompoundE3D._build_relation_operators` at train time (head `[Rotation, Scale]`, learned jointly with the embeddings; tail identity); TransE `‖h + r − t‖` for a relation without operators |
| Vector index | Named by `kge.vectorindex`. `trigger_kge` checks only that an index of that name exists. No code creates, populates or reads it yet |
| Score grain (decided 2026-12-17) | Per (candidate, relation), scored against the tenant's ICP centroid and stored as `kge_score_<relation>` together with `kge_model_id`. Query-independent |

Ensemble strategies (`KGEEnsembleSpec.strategy`, spelled as `FusionStrategy` values): `weightedaverage`, `rankaggregation`, `mixtureofexperts`. Any other value — including the unimplemented `median` and `max` — is rejected with a `ValueError`, never replaced by the weighted mean.

## Tenant isolation

Embeddings are **domain-specific and never shared across tenants**. A vector trained on
one tenant's graph must not be read, indexed, or ensembled into another tenant's scoring.
This is the same isolation boundary as every Neo4j query (`CONTRACT-03`) — the vector
index does not get an exception.

## Correct

```yaml
scoring:
  dimensions:
    - name: kge_similarity
      source: candidateproperty
      computation: kge
      candidateprop: kge_score_supplies   # one stored score per (candidate, relation)
      weightkey: w_kge
      defaultweight: 0.15                 # counts against the 1.0 ceiling like any other dimension
```

## Wrong

```python
# WRONG — embeddings ranked separately, then merged in Python
kge_ranked = await kge_service.rank(query)
gate_ranked = await run_match(tenant, payload)
return merge(kge_ranked, gate_ranked)
```

Post-hoc merging in Python violates `CONTRACT-13` (gate-then-score in Cypher). KGE scores
belong in the single scoring clause.

```python
# WRONG — cross-tenant vector reuse
index = shared_vector_index  # violates tenant isolation
```

## Verified by

- `tests/contracts/test_contracts.py::TestContract20KGEEmbeddings`
- `tests/unit/test_kge_dimension_admission.py` (a disabled or parked KGE never scores)
- `tests/contracts/test_contracts.py::TestContract20KGEEmbeddings` checks schema defaults and the enum only
