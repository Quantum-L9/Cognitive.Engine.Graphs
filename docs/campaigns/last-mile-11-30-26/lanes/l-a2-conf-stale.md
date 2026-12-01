<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, sync, confidence]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-a2-conf-stale

## Status
STEP 1 (witness). Owner A1 (session_013kCcgKr7VaCs1wow7ji63w).

## Objective
Prove whether CEG leaves a stale stored confidence behind when an enriched write changes or re-writes X without an `X_confidence` companion, against the rule in M-XCONF-2 / A2 addendum A4 (../contracts/two-writer-contract-v1-A2.md): such a write removes the stored confidence (declared: `X_confidence`; captured: `xenr_X_confidence`); a value kept by precedence, or an omitted X, leaves its confidence untouched.

## Decisions
M-XCONF-2 (option A, CEG side, no wire change; B and C rejected), A2 (b), M-XCONF.

## Cases (each a witness test)
1. New enriched value without a companion: stored confidence removed.
2. Same value re-sent without a companion: stored confidence removed (a re-write counts).
3. Value kept by precedence (observed stored, enriched incoming): confidence untouched.
4. Captured `xenr_X` / `xenr_X_confidence` pair, re-written without a companion: `xenr_X_confidence` removed.
5. Observed value replacing an enriched one: confidence removed (existing A2 (b) behaviour, kept as a regression witness).
6. X omitted from the row: confidence untouched.

## Preliminary code reading (UNVERIFIED)
engine/sync/generator.py:203-213 and :612-614 appear to write the confidence only when the companion is present and not to clear it otherwise. Not verified by a test; step 1 establishes it.

## Exclusive write paths
Step 1: tests only (new witness tests). Step 2, only for a case step 1 proves stale and only after a spec update: engine/sync paths behind the existing `sync_enriched_extension_capture_enabled` flag.

## Dependencies
None. No overlap with #622 (l-obl-key) or l-obl-order (obligation keys and delivery, not sync writes).

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
Step 1 not yet published.
