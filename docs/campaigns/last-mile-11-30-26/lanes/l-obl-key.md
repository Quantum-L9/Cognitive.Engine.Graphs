<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, obligation-key]
owner: engine-team
status: active
/L9_META -->

# Lane l-obl-key — stable obligation idempotency key for unchanged content

## Status
Approved (master 2026-12-01 ~04:44Z, option A with two binding conditions).

## Objective
A sent-but-not-accepted graph-inference obligation (pending / unconfirmed / partial) keeps its idempotency key when what CEG would send is byte-identical, so Gate and EIE never see a duplicate under a new key; and the key changes whenever anything the receiver acts on changes.

## Binding conditions (master ruling)
1. Identity is computed over the canonical bytes of the payload CEG would send (canonical JSON: sorted keys, no insignificant whitespace, exact numeric rendering), not a semantic summary.
2. That payload includes each finding's confidence, so a confidence change is a content change.

## Design
Derive the key from a digest of the canonical outbound payload (tenant, entity, rule set/revision as sent, every finding with value and confidence), instead of from evidence_revision; evidence_revision stays on the obligation for audit/change detection but no longer feeds the key. Behind a flag (default on; off restores today's evidence_revision-bound key). The key is what CEG sends as the packet header idempotency_key (verify in engine/gate_egress.py emit_graph_inference_result and engine/feedback/graph_inference_trigger.py; if it is not, CTO-QUESTION).

## Receiver facts this relies on
Verbatim from the Gate and EIE CTOs, 2026-12-01, relayed by the master:

- Gate: dedups only on header.idempotency_key, cache key (tenant org_id, canonical action, key), in-process only (DURABLE=False), TTL GATE_IDEMPOTENCY_TTL_SECONDS default 86400, only terminal success cached; a same-key packet within TTL is answered from cache and its new payload ignored (resilience/idempotency.py, execute_service.py:147-161). Unsafe if the key is reused while content differs; recommends deriving the key from a digest of the canonical payload.
- EIE: producer_key = header.idempotency_key or `packet:<packet_id>` (graph_return_channel.py:136-143); intake_key = sha256(producer_key | fact_key), fact_key = sha256(tenant | entity | field | rule | value_digest) (pg_store.py:1637-1648); graph_return_targets unique (tenant_id, intake_key), 7-day expiry; _unchanged_facts drops a fact already accepted with ≥ confidence (pg_store.py:1717-1739). Stable key across an evidence-revision change is safe; caveat: confidence must be part of identity or a confidence increase under a reused key is lost.

## Exclusive write paths
engine/feedback/graph_inference_trigger.py, engine/gate_egress.py (only if the key derivation lives there), engine/config/settings.py, docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/unit/test_obligation_key_content.py, tests/integration/test_obligation_key_content.py

## Acceptance & required tests
Unit — identical canonical payload ⇒ identical key across an evidence_revision change; any change in a finding's value, rule, entity, tenant or confidence ⇒ new key; canonicalisation is order-independent (dict key order, finding order defined); flag off ⇒ today's key. Integration (real Neo4j) — resync that bumps evidence_revision with unchanged findings re-sends nothing new under a new key; a confidence-only change produces a new key; concurrent resync round (≥20) yields one key per content. A test proving the key is the packet header idempotency_key.

## Dependencies
None beyond main (#599 merged). Shares settings.py/FEATURE_GATES.md with #600 and l-l10-capture: merge serialized.

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
PR tbd; approved.
