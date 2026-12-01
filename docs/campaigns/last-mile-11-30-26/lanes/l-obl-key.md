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
Approved (master 2026-12-01 ~04:44Z, option A with two binding conditions); condition 1 replaced by D24 and flag default set by D25 (master 2026-12-01T16:40Z).

## Objective
A sent-but-not-accepted graph-inference obligation (pending / unconfirmed / partial) keeps its idempotency key when what CEG would send is byte-identical, so Gate and EIE never see a duplicate under a new key; and the key changes whenever anything the receiver acts on changes.

## Binding conditions (master ruling, as amended by D24)
1. (D24, precedence per D31.) Canonical bytes: canonical JSON of the payload CEG would send (sorted keys, no insignificant whitespace, exact numeric rendering), not a semantic summary. The key is chosen in this order: (1) bytes equal the stored pending bytes ⇒ the stored pending key; (2) bytes equal the last sent bytes (stored `last_sent_outputs` digest) ⇒ `last_sent_key`; (3) otherwise sha256(canonical bytes || `last_sent_key`), with an empty previous key on the first emission. A reverted findings set (A→B(sent)→A) gets a new key; A sent and unconfirmed, B pending never sent, back to A reuses key_A.
2. (Stands.) That payload includes each finding's confidence, so a confidence change is a content change.

No wire change. A `supersedes` field (option D) is rejected.

New stored fields (D31; none on the wire): `last_sent_key` and the `last_sent_outputs` digest beside it, both written in the same statement that records the send; they survive a process restart and a no_findings write.

## Design
Derive the key from a digest of the canonical outbound payload (tenant, entity, rule set/revision as sent, every finding with value and confidence), instead of from evidence_revision; evidence_revision stays on the obligation for audit/change detection but no longer feeds the key. Behind `graph_inference_content_key_enabled`, default ON (D25; off restores today's evidence_revision-bound key byte for byte). The first emission per obligation after deploy re-keys once; the ready line carries that deploy note. Deploy note (D32): only new emissions re-key (changed content or no stored pending key); an identical resend of an obligation pending or unconfirmed before deploy keeps its stored key. The off-pinning test and the 'awaits a cross-CTO decision' comment are removed; FEATURE_GATES.md and .claude/rules/feature-flags.md state default True. The key is what CEG sends as the packet header idempotency_key (verify in engine/gate_egress.py emit_graph_inference_result and engine/feedback/graph_inference_trigger.py; if it is not, CTO-QUESTION).

## Receiver facts this relies on
Verbatim from the Gate and EIE CTOs, 2026-12-01, relayed by the master:

- Gate: dedups only on header.idempotency_key, cache key (tenant org_id, canonical action, key), in-process only (DURABLE=False), TTL GATE_IDEMPOTENCY_TTL_SECONDS default 86400, only terminal success cached; a same-key packet within TTL is answered from cache and its new payload ignored (resilience/idempotency.py, execute_service.py:147-161). Unsafe if the key is reused while content differs; recommends deriving the key from a digest of the canonical payload.
- EIE: producer_key = header.idempotency_key or `packet:<packet_id>` (graph_return_channel.py:136-143); intake_key = sha256(producer_key | fact_key), fact_key = sha256(tenant | entity | field | rule | value_digest) (pg_store.py:1637-1648); graph_return_targets unique (tenant_id, intake_key), 7-day expiry; _unchanged_facts drops a fact already accepted with ≥ confidence (pg_store.py:1717-1739). Stable key across an evidence-revision change is safe; caveat: confidence must be part of identity or a confidence increase under a reused key is lost.

## Exclusive write paths
engine/feedback/graph_inference_trigger.py, engine/gate_egress.py (only if the key derivation lives there), engine/config/settings.py, docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/unit/test_obligation_key_content.py, tests/integration/test_obligation_key_content.py, tests/unit/test_graph_inference_trigger.py and tests/unit/test_graph_inference_handlers.py (assertion lines only, D26)

## Acceptance & required tests
Unit — identical canonical payload ⇒ identical key across an evidence_revision change; any change in a finding's value, rule, entity, tenant or confidence ⇒ new key; canonicalisation is order-independent (dict key order, finding order defined); flag off ⇒ today's key. Integration (real Neo4j) — resync that bumps evidence_revision with unchanged findings re-sends nothing new under a new key; a confidence-only change produces a new key; concurrent resync round (≥20) yields one key per content. A test proving the key is the packet header idempotency_key.

D24 acceptance, tests first:
- (a) A→B→A yields three distinct keys, both when B was accepted and when B was a Gate success but is recorded unconfirmed.
- (b) An identical resend across an evidence_revision bump and across a process restart keeps its key, with state read from the stored obligation.
- (c) ≥20 concurrent resyncs: the read of the previous sent key and the write of the new pending key happen in one transaction; no two keys for the same content.
- (d) Flag off = today's key, byte for byte.

D26/D27 acceptance:
- (e) D27: findings that revert to the accepted set while a later emission is outstanding (unconfirmed or partial) are emitted under a new chained key (D24); same_findings is returned only when no later emission is outstanding (pending_findings_digest absent or equal to the accepted digest).
- (f) Flag off keeps today's same_findings behaviour (#599) unchanged.
- (g) D26: the two out-of-lane tests assert the default-on form; the flag-off form stays covered by test_flag_off_sends_todays_bytes_under_todays_key.
- (h) D28: with the flag on, an emission is outstanding while last_sent_key is set and differs from accepted_key, and this survives a no_findings evaluation; legacy rows keep the pending-digest test; flag off unchanged. No stored-field or wire change.

D31/D32 acceptance, tests first:
- (i) A sent and unconfirmed, B pending never sent, back to A ⇒ key_A, and no second intake.
- (j) A → B (sent) → A ⇒ a new key distinct from key_A and key_B.
- (k) The `last_sent_outputs` digest survives a process restart and a no_findings write.
- (l) D32: an identical resend of an obligation pending or unconfirmed before deploy keeps its stored key; only new emissions re-key.
- (m) Flag off unchanged byte for byte.

Not in this lane (D29): delivery ordering across processes is lane l-obl-order (../lanes/l-obl-order.md).

Questions raised by review of PR #623: R1 → D31, R2 → D29 (l-obl-order), R3 → D28, R4 → D32. Open: R5 (review of PR #625), whether the revision-dependent `provenance` string is part of the canonical key input (../OPEN_QUESTIONS.md).

## Dependencies
None beyond main (#599 merged). Shares settings.py/FEATURE_GATES.md with #600 and l-l10-capture: merge serialized.

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
PR #622 (open), head f32e00d73b9479cf376645b8afffc3d3af782159; Q1/Q2 answered by master as D24/D25 (remediation to the amended conditions and acceptance (a)–(d) in progress); audit pending (auditor session_013kCcgPggaaDBr5K8B1yYgF).
