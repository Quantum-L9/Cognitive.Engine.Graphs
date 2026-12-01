<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec, sync, provenance]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-p22-provenance-marker

## Status
Product defect ACCEPTED by the master (2026-12-01T18:32Z, M-P22). The FACT below is ESTABLISHED by witness: cross-writer removal is possible, so under the ruling A is REJECTED and C applies. Option B is not decided by CEG (operator; see ../deploy-checklist-two-writer.md). Order: this spec, then the witness test, then the fix as a separate PR. Tests first.

## Finding
On main (8e7a5ee0 and f7855471; neo4j:5.18-enterprise) all 5 tests in tests/integration/test_inference_resync_identity.py fail deterministically:
- `test_identical_resync_keeps_the_evidence_revision[companions_omitted, companions_omitted_sync_version_bumped, identical_row_same_sync_version, sync_version_bumped]`
- `test_concurrent_identical_resyncs_keep_one_obligation_and_one_send`

Each fails with `ValueError: sync /v1/sync/facilities: Facility property 'line_provenance': provenance companion of no storable property declared beside it` (engine/sync/row_contract.py:227, `provenance_defects`), surfacing as `Sync refused, nothing written`. The failure is at sync admission, upstream of the inference trigger. Neither #622 (l-obl-key) nor l-obl-order changes this behaviour. This lane makes the five green and no other lane may mask them.

## Product question: does a sync get refused under the shipped defaults?
No. Evidence on main e79b1aaf:
1. Shipped defaults are `sync_provenance_precedence_enabled = False` (engine/config/settings.py:475) and `sync_writer_scoped_line_delete_enabled = False` (:486). With these defaults the refusal is never reached: `provenance_defects` runs only through `_provenance_scope_defects`, called only when precedence is on (engine/sync/row_contract.py:482-483). The handler builds the row contract only when row-type validation or precedence is on (engine/handlers.py:1676). No compose or env file sets either flag.
2. With precedence ON and writer-scoped OFF, any domain declaring `Facility.line_provenance` is refused at row_contract.py:227. The writer-marker exemption requires the writer-scoped flag (row_contract.py:222-223). The design pack declares the marker as well (tests/fixtures/design_packs/plasticos/spec.yaml:42), as does the test-only pack (tests/fixtures/test_only_packs/plasticos/spec.yaml:62, added by #612, 28e5eff7).
3. The settings validator forbids writer-scoped without precedence (settings.py:27-35 `WRITER_SCOPED_LINE_DELETE_REQUIRES`, validator at :1267) but not the converse, so the refused combination is a valid configuration.
4. Whether the Constellation.Gate seam runs with precedence on and writer-scoped off is UNKNOWN from CEG: its flag set lives in Constellation.Gate, and its 40/40 pass cannot be read from here. Asked of the master.

So the defect is real for any deployment that turns precedence on before the two-writer contract, which is exactly what the test does (test_inference_resync_identity.py:82 enables precedence only).

## FACT (ESTABLISHED by witness, 2026-12-01)
Question: with `sync_provenance_precedence_enabled` ON and `sync_writer_scoped_line_delete_enabled` OFF, on a domain that declares `Facility.line_provenance` with two writers, and the admission refusal bypassed in the test (calling the generator / sync Cypher directly):
- When the enriched writer syncs a line list, can the legacy (non-writer-scoped) stale-line delete remove lines the observed writer wrote?
- Can the reverse happen?

Answer: **YES to both.** With precedence on and writer-scoped off, a target declaring `line_provenance` is not writer-scoped (`SyncRowContract.writer_scoped`, engine/sync/row_contract.py:1383-1387, needs the writer-scoped flag), so its line list is written by the legacy childsync clauses. Their stale-line delete, engine/sync/generator.py:555-562 (`OPTIONAL MATCH (n)-[stale:<edge>]->(stale_target)` … `AND stale.<identity> IS NOT NULL` … `AND NOT any(line IN keyed_lines WHERE …)` … `DELETE stale`), matches stale lines by line identity alone and carries no provenance predicate. Off the writer-scoped path the line edge does not even store the item provenance.
- The enriched writer's line list removes keyed lines the observed writer wrote.
- The reverse also happens.

Witness tests (both pass on main e79b1aaf; the admission refusal is bypassed only by patching `row_contract._writer_scoped_enabled`, whose sole caller is the marker exemption at row_contract.py:224, so the Cypher is the configuration's own):
- Unit, Cypher shape: tests/unit/test_line_provenance_cross_writer_delete.py (2 tests: the target is not writer-scoped; the stale-delete block has no provenance predicate).
- Real Neo4j 5.18 Enterprise: tests/integration/test_line_provenance_cross_writer_delete.py (2 tests: enriched line list removes observed lines 1 and 2; observed line list removes enriched line 7). Run locally against a neo4j:5.18-enterprise container, `CEG_REQUIRE_INTEGRATION=1`: 2 passed.

Baseline reproduced locally on the same container: the 5 tests in tests/integration/test_inference_resync_identity.py fail on main with the admission refusal quoted under Finding.

Consequence: precedence-only with a declared `line_provenance` is an INVALID configuration. Option A (accept the marker) would admit a configuration that lets each writer delete the other's lines.

## Ruling (master 2026-12-01T18:32Z), conditional on the FACT
- **Cross-writer removal possible ⇒ A is REJECTED, C applies.** Extend the existing settings validator (engine/config/settings.py, beside :27-35 / :1265-1273) so startup fails, naming the missing flag, when precedence is on, writer-scoped is off and a loaded domain declares `line_provenance`. If domains load after `Settings`, the check goes where domains load at boot; engine/boot.py is Ask-First, so CTO-QUESTION before touching it. The 5 resync-identity tests then set `sync_writer_scoped_line_delete_enabled` ON in their fixture, assertions unchanged: that is a correct fixture, not a mask, because the configuration they ran (precedence-only with a declared marker) is invalid.
- **Safe ⇒ A applies.** One line in `provenance_defects` (accept a declared `line_provenance` marker regardless of the writer-scoped flag; its `enum[observed|enriched]` declaration still checked), a unit test, and the 5 tests passing unchanged.

Rejected or not ours: B (both flags on by default plus `SYNC_WRITER_NODE_PROVENANCE`) is the operator's decision, not CEG's.

## Valid configurations
The same table goes into docs/FEATURE_GATES.md in the fix PR.

| `sync_provenance_precedence_enabled` | `sync_writer_scoped_line_delete_enabled` | Writer map (`SYNC_WRITER_NODE_PROVENANCE`) | Valid? |
|---|---|---|---|
| off | off | — | Valid (shipped default): last write wins, legacy stale-line delete, no provenance admission check. |
| on | on | set, every writer node mapped | Valid: two-writer contract live (also needs the defaults in ../deploy-checklist-two-writer.md). |
| on | off | — | Valid only if no served domain declares `line_provenance` (precedence alone, no two-writer lines). Invalid when one does: the legacy stale-line delete crosses writers (FACT); option C refuses it at startup. A withheld pack is not served and does not refuse startup. |
| off | on | — | Invalid: startup refused (settings.py:27-35, :1265-1273). |

## Exclusive write paths
Witness: a new test file (e.g. tests/unit/test_line_provenance_cross_writer_delete.py, and/or tests/integration/ for real Neo4j). Option A: engine/sync/row_contract.py (`provenance_defects` only), a new unit test file, docs/FEATURE_GATES.md (the configuration table). Option C (D37): engine/config/settings.py (the pure helper only), engine/boot.py (one call in `startup` beside the init_schema step, approved by D37; placed before the `init_schema_at_boot_enabled` guard and outside `_init_domain_schemas`, so it runs whatever that flag says and whether or not Neo4j connected), tests/unit/test_line_provenance_boot_check.py (new), tests/integration/test_inference_resync_identity.py (fixture lines only, assertions unchanged), docs/FEATURE_GATES.md (the configuration table).

## Acceptance
- The witness test states its answer to both FACT questions and the delete clause's file:line.
- The 5 tests in tests/integration/test_inference_resync_identity.py pass on real Neo4j with assertions unchanged (option A: file untouched; option C: settings fixture only).
- Option C: startup refused, naming the missing flag, for precedence on + writer-scoped off + a loaded domain declaring `line_provenance`; startup unaffected for both configurations listed as valid.
- No assertion is weakened anywhere.
- A malformed `line_provenance` declaration is still refused; a `*_provenance` companion with no storable base other than the marker is still refused.
- The flag-off path (precedence off) is unaffected: `provenance_defects` is still not reached.

## Where the option C check goes (CTO-QUESTION)
`Settings` is built before any domain loads, so the settings validator alone cannot see which domains declare `line_provenance`. Domains load at boot in engine/boot.py `GraphLifecycle.startup` (loader built at :92; the init_schema loop at :182-200 already turns per-domain failures into a startup error, `SchemaInitAtBootError`). engine/boot.py is Ask-First. Candidate placements, for the CTO to choose:
1. engine/boot.py, beside the init_schema loop: fail startup naming the missing flag `sync_writer_scoped_line_delete_enabled` and the domains that declare `line_provenance` (recommended; matches the ruling's "startup fails").
2. engine/config/loader.py admission (`admission_defects` / `withholding_reason`): withhold such a pack instead of failing startup (does not match "startup fails").
The settings validator part (settings.py beside :27-35 / :1265-1273) is still added as a pure helper the boot check calls, so the rule lives in one place.

## Finding while building C (2026-12-01)
Read at main e79b1aaf, confirmed by test:
1. In the half-configuration the loader withholds a plain pack that declares `line_provenance`, unless the operator override is on: `validate_native_bytes` → `withholding_reason` → `admission_defects` → `_sync_shape_defects` reaches `provenance_defects` (engine/config/loader.py:298-315, :629-645), so `list_domains` omits it (logged at INFO, engine/config/loader.py:1237-1258) and `load_domain` raises `DomainNotFoundError`. With `UNVALIDATED_DOMAIN_PACKS_ENABLED=true`, `withholding_reason` skips `admission_defects` for a plain pack (engine/config/loader.py:981-1036), so an otherwise valid marker-bearing pack loads and is served; sync admission still refuses its affected endpoint (row_contract.py:227). In neither case is the cross-writer delete the witness proved in Cypher reachable through admission: the configuration is refused at load (default) or at sync (override), not executed. The witness tests reach it only by bypassing admission.
2. Consequence for D37 (1), answered by the CTO (2026-12-01 ~19:25Z): no loader method; engine/config/loader.py stays out of the lane. D37 (2) says "a LOADED domain": the boot check inspects only domains the loader serves (`list_domains`). A withheld pack is never served, so it cannot be synced and the delete is unreachable; a pack served under `UNVALIDATED_DOMAIN_PACKS_ENABLED=true` is listed and refuses startup. Unit tests: the half-configuration with the served marker domain refuses; with the same domain withheld, startup boots (tests/unit/test_line_provenance_boot_check.py).
3. Consequence for D37 (4): the CTO rejected dropping `line_provenance` from the test's `_spec()` and directed a fixture-only change as tests/integration/test_two_writer_lines.py does it (writer-scoped on, `sync_writer_node_provenance` mapping the rows' node, the writer node bound via engine/sync/writer_context.py). Built and run: every row is then refused `line_provenance_absent` (the rows carry no `line_provenance`; the two-writer contract requires each row to name its writer). With one data key added in the row helper `_facts()` (`"line_provenance": "observed"`, no assertion changed) all 5 pass on neo4j:5.18-enterprise (probe, not committed). APPROVED by the CTO (2026-12-01 ~20:42Z): under the writer-scoped flag the frozen two-writer contract requires every row to carry its writer marker, so the key is fixture data inside D37 (4). Built on #630 (ab55b86f): writer-scoped on, writer map `{odoo-plasticos-sync: observed}`, writer node bound, `_facts()` rows carry `line_provenance: observed`; assertions unchanged; 5/5 pass on neo4j:5.18-enterprise (audit F2).

## Dependencies
The CTO-QUESTION under point 3. Separately, the Gate seam flag set (point 4 under the product question).

## Merge method
Squash by master on a ready line naming this spec.

## PR & status
Witness done (PR #630). D37 approved C in engine/boot.py. Boot check over served domains committed on the #630 branch (a568aff8) with its unit tests and the docs/FEATURE_GATES.md table. Resync fixture committed (ab55b86f, audit F2); PR #630 head 5ee363b7. Open: D37 scope for `line_provenance` beside a storable `line` (../OPEN_QUESTIONS.md).
