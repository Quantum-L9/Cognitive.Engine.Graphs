<!-- L9_META
l9_schema: 1
origin: l9-template
engine: graph
layer: [docs, contracts]
tags: [L9_TEMPLATE, contracts]
owner: platform
status: active
/L9_META -->

<!-- L9_TEMPLATE: true -->
# L9 Return Value Contract

## Rule
ALL handler returns are dicts that the chassis wraps in the outbound envelope.
The engine NEVER constructs the full envelope — only the `data` payload.

## Success Returns
Every success return MUST include a `status` field (redundant but explicit):
```python
return {
    "status": "success",
    # ... action-specific fields from HANDLER_PAYLOADS.md
}
```


## Flag-gated additive fields

A default-off flag may add a key to a success return. Off, the return is byte-identical to the
return without the flag, and no existing key changes meaning.

| Action | Key | Flag | Value |
|---|---|---|---|
| `match` | `match_id` | `OUTCOME_EVALUATION_BINDING_ENABLED` | The per-call `query_id`, under the name `outcomes` takes |
| `match` | `contract_version`, `domain`, `domain_spec_version`, `model_version` | `MATCH_RESPONSE_CONTRACT_ENVELOPE_ENABLED` | Only for a contract-form request (one carrying `contract_version`, admitted as `MatchRequest`): the request's `contract_version`, the served spec's `domain.id` and `domain.version`, and `"ceg-" + engine.__version__`. A legacy-form request's return is unchanged |
| `match` | `query_evidence_gaps` | `MATCH_EVIDENCE_GAP_FIELDS_ENABLED` (with `MATCH_CONSUMER_CONTRACT_ENABLED`, ships `True`) | A list, possibly empty: the declared request fields a gate of the direction null-checks that resolved to null, once for the match, each `{field, owner: "query", node_label, source, source_ids, gate_critical, priority_score, researchable}`. The same flag adds the candidate-side list `evidence_gaps` to every row of `candidates` (FEATURE_GATES "Match evidence gap fields") |
| `outcomes` | `outcome_not_attached` | `OUTCOME_UNATTACHED_SIGNAL_ENABLED` | `true` when the causal gate allowed `RESULTED_IN` but the recorded outcome has no such edge (its `candidate_id` matched no candidate). Absent otherwise, including on a causal rejection (`rejected_count`). A keyed replay reports the first write's value, judged by the candidate edge count and causal decision stored with the outcome. A preference-history edge is not an attachment |
| `outcomes` | `scoring_context` | `OUTCOME_FINGERPRINT_FROM_RECORDED_MATCH_ENABLED` | Where the outcome's scoring context came from: `recorded` (CEG's own stored response to the cited match held the candidate, and its scores were written), `caller` (nothing resolved and the caller's fingerprint carried `dimension_scores`), `none` (neither). A keyed replay reports the first write's value as stored on the outcome; an outcome stored before the flag reports `caller` when it holds `dimension_scores`, else `none`. Always present with the flag on |

`outcomes` under `OUTCOME_EVALUATION_BINDING_ENABLED` adds no return key. A binding it refuses
is raised, never returned: `ValidationError` for a partial or malformed pair, and
`OutcomeEvaluationMismatchError` (a `ValidationError`) for a `spec_digest` that is not the
served revision.

## Flag-gated actions

| Action | Flag | Success return |
|---|---|---|
| `subgraph` | `SUBGRAPH_READ_ENABLED` | `status`, `subject`, `nodes`, `edges`, `truncated`, `hops_reached`, `withdrawn_skipped`, `limits` (`contracts/payloads/subgraph-response.schema.yaml`). Off: `FeatureNotEnabled` before any spec load. |

## Error Propagation

Handlers raise exceptions. They do NOT return error dicts.
The chassis catches exceptions and constructs the error envelope.

```python
# ✅ CORRECT — raise, let chassis handle
async def handle_match(tenant: str, payload: dict) -> dict:
    if not payload.get("query"):
        raise ValueError("Missing required field: query")


# ❌ WRONG — returning error dict
async def handle_match(tenant: str, payload: dict) -> dict:
    if not payload.get("query"):
        return {"status": "error", "message": "Missing query"}  # BANNED
```


## Chassis Wrapping (for reference — engine does NOT do this)

```python
# The chassis produces:
{
    "status": "success",  # or "failed"
    "action": "match",
    "tenant": "plasticos",
    "data": {...},  # ← THIS is what the engine returns
    "meta": {
        "trace_id": "abc-123",
        "execution_ms": 45.2,
        "version": "2.5.0",
        "timestamp": "2026-03-01T20:00:00Z",
    },
}
```

```
