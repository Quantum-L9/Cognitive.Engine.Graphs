<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, obligation-key]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-obl-order

## Status
APPROVED as specified (D33, master 2026-12-01T17:50Z; spec at 55e9de8e). Tracking issue #624. Dispatch after #622 (l-obl-key) merges: they share engine/feedback/graph_inference_trigger.py, engine/config/settings.py and the flag docs.

## Objective
Per-obligation delivery ordering that holds across processes. Production is one container running 4 uvicorn workers (docker-compose.prod.yml:22, Dockerfile.prod:52,:67, per the D29 master ruling), so ordering inside one process does not close the gap. The arbiter is the stored obligation record, not process memory.

## Decisions
D29 (option A2, cross-process; option B, a receiver-side sequence with a wire change, is a next-campaign candidate for the operator). D24–D28 govern the key; this lane changes no key and no wire field.

## Current behaviour (main f7855471, engine/feedback/graph_inference_trigger.py)
- `record_evaluations` (UNWIND MERGE on the obligation, write-lock by `SET o._ceg_lock = true REMOVE o._ceg_lock`, compare-and-set on the prior revisions) sets `pending_key`, `pending_findings_digest` and `pending_outputs_json` on an `emit` decision, in one statement.
- `schedule_deliveries` starts one `asyncio` task per pending obligation (bounded by `MAX_INFLIGHT_DELIVERIES`), never awaited inside the sync that caused it.
- `deliver` reads the obligation, skips if `pending_key` changed (superseded), awaits `emit_graph_inference_result`, then calls `record_delivery`.
- `record_delivery` updates status, attempts, `wire_key`, `accepted_key` and `accepted_findings_digest` only `WHERE o.pending_key = $pending_key`.
- `retry_pending` re-delivers a pending, blocked or unconfirmed obligation under its stored key (or a derived zero-intake key).

Gap: the check in `deliver` and the send are not atomic. Two workers, or two tasks in one worker, can each pass the check and send, so an older send can reach Gate after a newer one. Nothing serializes sends for one obligation across processes.

## Design (proposed; the builder records final choices in the PR)
Stored fields on the obligation node (new, all optional; absent = legacy):
- `emit_seq` (int): incremented by 1 on every `emit` decision, in the same `record_evaluations` statement that sets `pending_key`.
- `claimed_seq` (int), `claimed_at` (datetime), `claim_owner` (string, process/task id): the sequence a sender has claimed for sending.
- `settled_seq` (int): the highest claimed sequence whose disposition has been recorded.

Rules:
1. A sender may send sequence n only when n is the current `emit_seq`, `pending_key` still equals its key, and no earlier claim is unsettled (`coalesce(claimed_seq, 0) = coalesce(settled_seq, 0)`). An earlier sequence that was never claimed was never on the wire and is simply superseded; it is not waited for (otherwise a superseded unsent sequence would block forever).
2. The claim is a conditional update in its own write-locked statement, made before `emit_graph_inference_result`. Zero rows returned = do not send; the obligation stays pending and the delivery reports `deferred`.
3. `record_delivery` settles the claim in the same statement that records the disposition (`settled_seq = claimed_seq`, guarded by `claimed_seq = $seq` and `pending_key = $pending_key`). After it settles, if `emit_seq > settled_seq`, the newest pending obligation is scheduled (through the existing `schedule_deliveries` bound).
4. A claim older than a lease (`claimed_at` before now minus the lease TTL) may be taken over: the stale claim is settled as `claim_expired` and the newer sequence claimed, in one conditional statement. Lease TTL (D30) = delivery timeout + margin. The delivery timeout today is not a setting: it is `DEFAULT_INFERENCE_TIMEOUT_MS = 10_000` in engine/gate_egress.py:56, the default `timeout_ms` of `emit_graph_inference_result`; the builder derives the lease from that value plus a stated margin (proposed 20 s, lease 30 s) and records the number in the PR. A takeover keeps the same wire idempotency key (D30, no rotation). EIE deduplicates a duplicate by that key for seven days. Gate's cache is per process and not durable, so Gate does not deduplicate a duplicate after a restart or when another worker handles the takeover.

Cypher shapes (parameterized, through `GraphDriver.execute_query`, labels via `sanitize_label` as `_pattern` already does):

```cypher
// record_evaluations, added to the existing SET (flag on only)
o.emit_seq = CASE WHEN emit AND $ordering THEN coalesce(o.emit_seq, 0) + 1 ELSE o.emit_seq END

// ceg:inference:claim_send
MATCH (o:<Obligation> {tenant: $tenant, entity_type: $label, entity_id: $entity_id})
SET o._ceg_lock = true REMOVE o._ceg_lock
WITH o
WHERE o.pending_key = $pending_key
  AND o.emit_seq = $seq
  AND (coalesce(o.claimed_seq, 0) = coalesce(o.settled_seq, 0)
       OR o.claimed_at < datetime() - duration({seconds: $lease_seconds}))
SET o.settled_seq = CASE WHEN coalesce(o.claimed_seq, 0) <> coalesce(o.settled_seq, 0)
                         THEN o.claimed_seq ELSE o.settled_seq END,
    o.last_detail = CASE WHEN coalesce(o.claimed_seq, 0) <> coalesce(o.settled_seq, 0)
                         THEN 'claim_expired' ELSE o.last_detail END,
    o.claimed_seq = $seq, o.claimed_at = datetime(), o.claim_owner = $owner
RETURN o.emit_seq AS seq

// record_delivery, added (flag on only)
WHERE o.pending_key = $pending_key AND ($seq IS NULL OR o.claimed_seq = $seq)
SET ..., o.settled_seq = CASE WHEN $seq IS NULL THEN o.settled_seq ELSE $seq END
```

`PendingDelivery` carries `seq` (read with the obligation). Flag: new `graph_inference_delivery_ordering_enabled` in engine/config/settings.py; off = today's statements byte for byte (no `emit_seq`, no claim). Default (D33): ON in the lane PR only if the multi-process test reproduces the defect with the flag off and proves ordered, non-overlapping sends with it on, on the PR head, and the auditor confirms both halves ran; if the reproduction cannot be made deterministic, ship default OFF and return to the master.

## Exclusive write paths
engine/feedback/graph_inference_trigger.py, engine/config/settings.py (the new flag only), docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/unit/test_obligation_delivery_order.py, tests/integration/test_obligation_delivery_order.py, tests/integration/test_obligation_delivery_order_multiprocess.py

## Acceptance & required tests (tests first)
- Unit: claim refused while an earlier claim is unsettled; claim granted for the newest `emit_seq` when the earlier sequence was never claimed; stale claim taken over after the lease; flag off produces today's Cypher text and parameters.
- Integration (real Neo4j): settle-then-schedule sends the newest pending obligation; a superseded unclaimed sequence never sends; `retry_pending` under the flag goes through the claim.
- Multi-process (at least 2 OS processes against one real Neo4j, a stub emitter that records arrival order): on main the test reproduces an older send landing after a newer one for the same obligation; with the flag on, sends for one obligation arrive in `emit_seq` order and never overlap.
- Flag off: existing graph-inference unit and integration tests unchanged.

## Does NOT guarantee (also stated in the PR body, D33)
- Crash after send: a sender that crashed after its send left CEG, before its disposition was recorded, may have that send arrive after a newer one sent under a takeover (the same key is kept, D30, so receivers deduplicate a duplicate of the same content).
- A paused sender: a sender that claimed a sequence and then stalled (event-loop stall, GC pause, slow I/O) past the lease, before sending, can still send after a takeover has sent a newer sequence. The lease alone cannot revoke its permission; there is no fencing at the receiver (that would be option B). The lease must exceed the longest expected pause, and the acceptance tests cover the crash and pause cases only as these stated limits, not as ordered.
- Network reordering between CEG and Gate after a send leaves CEG.
- Receiver-side ordering at Gate or EIE (option B, a wire change, next campaign).
- Ordering across different obligations.

## Open questions
O1 answered by D33, O2 by D30. Open (CTO, ../OPEN_QUESTIONS.md): confirm the narrowed guarantee for a paused sender past the lease (stated under "Does NOT guarantee"), or require fencing. The approval (D33) predates this limit.

## Dependencies
After #622 merges (shared files). Approved by the master (D33). Tracking issue #624.

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
Approved; not dispatched (after #622 merges).
