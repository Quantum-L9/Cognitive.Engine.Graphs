<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, two-writer, witness]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-line-takeover-witness

## Objective
Witness on real Neo4j, with tests only, how a keyed line edge written by the enriched writer behaves when the observed writer later sends the same line. The expected behaviour below comes from reading `engine/sync/generator.py`. A witness that contradicts it is a PRODUCT finding: the failing test is committed and reported as a CTO-QUESTION, and the test is never adjusted to fit the behaviour. Case (a)'s result is forwarded to the EIE CTO.

## Decisions
Master approval 2026-12-01T19:44Z (CTO ASSIGN). Two-writer contract v1 + A1/A1.1 + A2 (../contracts/).

## Setup
Two-writer flags on (`sync_provenance_precedence_enabled`, `sync_writer_scoped_line_delete_enabled`), writer map `odoo-plasticos-sync` -> observed and `enrichment-engine` -> enriched, writer-node context bound as `tests/integration/test_two_writer_lines.py` does. `sync_enriched_extension_capture_enabled` is on as well: it is what stores an enriched line value's `X_confidence` and an undeclared item key as `xenr_<name>`. Each case first asserts the enriched line as written (X, `X_confidence` 0.8, enriched provenance, the captured `xenr_*`) before the observed write.

## Cases (expected per code reading)
(a) EIE writes an enriched line L (line_id k, child target t) with a governed edge value X and `X_confidence` 0.8. Odoo then sends line_id k, target t, X=u:
- the keyed MERGE (`engine/sync/generator.py:799`) matches the same edge;
- X=u and the item provenance flips to observed (`generator.py:110-164`);
- `X_confidence` is removed (`generator.py:218-238`, `733-737`);
- any edge `xenr_*` is untouched;
- a later empty EIE list does not delete L; a later Odoo list without k deletes it.

(b) Same setup as (a), but Odoo sends X null or omits it: the same edge keeps X and `X_confidence` (and the captured `xenr_*`). Case (b) asserts only these values; the line's ownership and later deletions are not part of it.

(c) Odoo sends line_id k with a different child target t2: a second edge is created, and the enriched edge stays, counted `retained_foreign` (`generator.py:778-779`).

## Exclusive write paths
tests/integration/test_line_takeover_witness.py (new)

## Acceptance
The three witnesses run on real Neo4j and either pass as written or are reported as a product finding (CTO-QUESTION) with the failing test committed. Proof: `Analyze (central Core)` green on a head containing then-current main; the witnesses themselves run in the nightly deep plan (integration tests are not part of the pull-request `make test`).

## Dependencies
None.

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
SPECIFIED; owner A2 (master-approved 2026-12-01T19:44Z). Spec published via #632 (folded from #633 at af16d100, its three review threads addressed there).
