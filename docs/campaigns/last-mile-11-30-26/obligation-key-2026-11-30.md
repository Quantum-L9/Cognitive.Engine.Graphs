<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, design-note, obligation-key]
owner: engine-team
status: active
/L9_META -->

# Design note (2026-11-30; APPROVED 2026-12-01 as lane l-obl-key): obligation_key reuse (option A)

Finding (CodeRabbit on #599): engine/feedback/graph_inference_trigger.py binds `obligation_key` to `evidence_revision`, so a sent-but-unaccepted (pending/unconfirmed/partial) obligation is re-keyed and resent when the revision moves; a resent partial delivery can queue outputs twice downstream. #599 reduced this to one re-key per flag flip.

Direction (master): option A — reuse the stored pending key when the new findings equal the stored pending findings. Changes the idempotency-key contract Gate and EIE deduplicate on. Not built until the master forwards Gate's and EIE's dedup semantics.

Status: APPROVED as lane l-obl-key (master 2026-12-01 ~04:44Z) with the two conditions below; Gate and EIE answers recorded in lanes/l-obl-key.md.
