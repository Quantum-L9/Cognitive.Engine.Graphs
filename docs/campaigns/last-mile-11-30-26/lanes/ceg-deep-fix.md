<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane, spec, deep-nightly]
owner: engine-team
status: active
/L9_META -->

# CEG-DEEP-FIX: two test-only defects behind the red deep nightly
- Evidence: CEG deep nightly run 46833534842, job 143296311237, head 1f849d23: 9 failed / 7130 passed.
- Systemic note: CEG integration-marked tests run only in the nightly `make test-deep`; PR CI runs `-m unit` (Repo.mk:116,150). That is why both defects merged green.
## Defect 1: tests/integration/test_sync_version_guard.py (7 failures)
- The fixture at :33-35 turns on only `sync_provenance_precedence_enabled`, while the PlasticOS design pack now declares `line_provenance` (#612, spec.yaml:42).
- Precedence-only over such a domain is the configuration D37 ruled invalid. #630 repaired two sibling files and missed this one.
- Fix, per the #630 pattern:
  - also set `sync_writer_scoped_line_delete_enabled` and `sync_writer_node_provenance={"odoo-plasticos-sync":"observed"}`;
  - run `_sync` inside `writer_node("odoo-plasticos-sync")`;
  - add `line_provenance` (and `name_provenance` if the contract requires it) "observed" to the rows at :39-47 and :123.
- UNKNOWN until run against Neo4j: whether the sync_version assertions (:66, :129-131) hold unchanged under writer-scoped versions. If any assertion would have to change, STOP and raise a CTO-QUESTION: that is a contract question, not a fixture fix.
## Defect 2: tests/integration/test_obligation_delivery_order_multiprocess.py (2 failures)
- Spawned workers fail with ModuleNotFoundError.
- Suspected polluter: tests/fixtures/match_response_contract.py:94-95 does `sys.path.insert(0, <Odoo checkout root>)` and never removes it, so the child resolves a foreign `tests.integration`.
- Confirm before fixing: show the Odoo checkout's tests/ shadowing (or the actual cause) from a deep-run log or a local reproduction.
- Fix by appending instead of inserting at 0, or by removing the entry after import. No product code.
## Proof
- Both files' tests pass against a real Neo4j: local docker if this container has it; otherwise state NOT RUN.
- A dispatched deep-plan / test-deep run on the PR branch shows 0 failed. Report the run id; the CTO or master dispatches it if you cannot.
- Assertions are byte-identical (diff them).
- Report the master's diagnosis as VERIFIED or CORRECTED, with evidence: it is a read-only diagnosis, so verify it, do not trust it.

## Ruling (master via Gate CTO, 2026-12-02): option (a)
The Defect 1 STOP condition was raised as a CTO-QUESTION and answered: the two Cypher reads in
`tests/integration/test_sync_version_guard.py` (`_state` and the `g-other` read) read
`f.sync_version_observed` instead of `f.sync_version`. Those two reads are the only non-fixture
change; every `assert` stays byte-identical. Authority:
- CEG main `engine/sync/generator.py`, `_generate_writer_scoped_merge` ("two writers (FROZEN two-writer
  contract v1, L5)"): "The stale-write guard compares ``sync_version`` with that writer's own stored
  version (``sync_version_observed`` / ``sync_version_enriched``), so neither writer's sequence refuses
  the other's rows (F-L5-2); the shared ``sync_version`` is left as stored."
- D37 (l-p22-provenance-marker, #630): precedence alone over a served domain declaring
  `line_provenance` is an invalid configuration that startup refuses (`LineProvenanceConfigurationError`);
  precedence runs only under the two-writer contract, so this suite runs under it.
- `tests/integration/test_two_writer_lines.py:641`: the existing two-writer witness asserts the
  observed writer's sequence on `sync_version_observed`, with the shared `sync_version` held as stored.

Finding recorded while applying the #630 pattern: under the two-writer contract an observed row must
also label `name_provenance: observed`, else the row is refused (`node_provenance_not_observed`).
