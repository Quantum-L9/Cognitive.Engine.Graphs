<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, lane-s2c, audit]
owner: engine-team
status: active
/L9_META -->

# Lane S2c — independent audit of the compile receipt

**Subject:** PR #669, head `30b4ffcf5d9825fa55a1c2dec45a4e950f766245` (base `0c0a3d9`). This supersedes the audit of `518777e`; the only change since then is `tests/unit/test_s2c_extract.py` plus one receipt line.
**Spec audited against:** [SUCCESSOR-CAMPAIGN.md](../../SUCCESSOR-CAMPAIGN.md) S2 (compile step), the operator direction of 2026-12-04, and the CTO audit note: any replay nondeterminism, including the CEG Repository Model divergence, must be reported as a finding and not hidden.
**Governing projection:** `l9.projection/coding-agent-execution@1`, `ADMITTED_AND_CURRENT`, bundle `@acbd296b0714`. Source classes used: L9-EVIDENCE-001 (a receipt must bind its claim so it can be independently checked), L9-ASSURANCE-001, L9-VALIDATION-001.

## Independent replay (auditor's own run, 2026-12-04)

The auditor rebuilt every input from the receipt alone, outside every repository working tree:
- pristine subject checkouts made with `git init` and `fetch --depth 1 <sha>` at the five recorded SHAs;
- tool checkouts at the same SHAs, prepared with `npm ci` and `uv sync --locked` under uv 0.13.8;
- node v22.23.5 and npm 10.9.9.

The auditor then ran the committed `compile.sh` and `extract.py` unchanged.

| Claim in COMPILE-RECEIPT.md | Auditor replay |
|---|---|
| Topology `semantic_hash` `sha256:b8162bac…e8d9` | **Reproduced** |
| `topology-packet.SHA256SUMS` (23 files) | **Byte-identical** |
| `repository-model-bundles.SHA256SUMS` (5 bundles) | **Byte-identical** |
| `extract/` (MANIFEST, repository, edge, contains) | **Byte-identical** (`diff -r`) |
| `arm-ii/impact-resolution-aware`: raw stdout `8ccff017…`, 2906 bytes | **Reproduced** |
| `arm-ii/impact-both`: raw stdout `104117cd…`, 443010 bytes | **Reproduced** |
| `arm-ii/claims-ceg-repository`: raw stdout `6fc21a53…`, 29449 bytes | **Reproduced** |
| `arm-ii/claims-ceg-conflicted`: 16445 total, 5227 CEG (47 confirmed, 5180 possible) | Counts **reproduced**; `filtered_claims_sha256` **not reproducible** (R1) |
| F3: `verify-determinism` gives `artifact_hash_equal: false` with status `passed` | **Reproduced**, with an equal `semantic_hash` and equal payload hashes |
| F2: the CEG Repository Model hash depends on working-tree contents | **Reproduced, and wider than reported** (R2) |

## Extractor tests (`tests/unit/test_s2c_extract.py`, CTO-approved write path)

3 passed. They cover subject filtering, CONTAINS summarization, re-derivation of `record_sha256` for one edge and one repository, byte determinism across two runs, and rejection of a missing subject. Key order matters for the canonical digest, and the synthetic records use unsorted keys, so a non-canonical digest would be caught. Nothing in them weakens or contradicts the lane spec.

Observations, not findings (no effect on the committed extract):
- A CONTAINS edge that touches two subject repositories would be counted once per repository, so `counts.contains_edges_summarized` would exceed the number of edges. The packet has no cross-repository edge, so 9918 is exact.
- The unresolved-evidence branch (`{"evidence_id", "unresolved": true}`) is untested. All 123 committed edges resolve.

## Verdict: FAIL (2 findings)

| # | Finding |
|---|---|
| R1 | `arm-ii/claims-ceg-conflicted.summary.jsonl` gives `filtered_claims_sha256: sha256:1e4c0e1f…` but does not record what it is a digest of. The receipt records neither the ownership filter used for "subjects owned by CEG" nor the serialization: record order, key order, separators or line framing. The auditor reproduced the exact claim set (5227 claims, the same status split) from the replayed packet. No canonical serialization of that set (JSON list or JSON Lines; sorted or unsorted keys; compact or default separators; output order or `claim_id` order; or the sorted claim-id list) yields the recorded digest. So the arm-ii evidence carries a digest that cannot be independently checked. |
| R2 | F2 describes the divergence as depending on **ignored** working-tree contents, where "the only payload difference is the `paths-omitted` diagnostic count". The auditor reproduced it with an **untracked, non-ignored** file (`.l9/coding-agent-mode/status.json`; `.l9/` is not ignored by CEG's `.gitignore` at `0c0a3d9`). The producer ingested the file as a new artifact: CEG went from 1265 to 1266 artifacts, with new evidence records, and `semantic_hash` became `sha256:06721ee2…`, not `sha256:f9ea0738…`. A packet that claims `--revision git:<sha>` can therefore carry content that is not in that revision. That is a content-integrity defect, not only a diagnostic count. `compile.sh` already refuses untracked files (`status --porcelain --ignored`), so the committed packet is unaffected. The reported finding understates the nondeterminism, and its owner (l9-meta-injector) is told less than the evidence shows. |

What passed: every input SHA, the packet hash, both `SHA256SUMS` and the extract digests reproduce exactly from the receipt. F2 and F3 are reported, not hidden. Runs 1–2 are disclosed as superseded diagnostic runs. No Meta, Topology, EIE or Gate working tree was written.

## Delivery

R1 and R2 are delivered as failing tests in [`tests/unit/test_s2c_compile_receipt_audit.py`](../../../../../tests/unit/test_s2c_compile_receipt_audit.py), a write path the CTO approved on 2026-12-04. The auditor owns that file, and the builder does not edit it.
- `test_r1_conflicted_claims_digest_names_what_it_digests`
- `test_r2_f2_reports_that_untracked_files_enter_the_packet_as_artifacts`

---

# Lane S2 lowering and materialization — independent audit (PR #671)

**Subject:** PR #671, heads `83b3ad0` and the follow-up `b0300072d37ec0d514e92f4109a6baa5a25728ab` (base `fe9d86d`). The follow-up retargets S2C-F1 CONCERNS to CEG and records CEG's contract-declared dependencies as LOWER-RECEIPT L4. The auditor checked each L4 citation at its path:line and found it holds (`engine/spec.yaml:51-57`, `rbac-policy.yaml:148`, `FEEDBACK_LOOPS.md:26`, `HANDLER_PAYLOADS.md:404`, `pyproject.toml:84`, `AGENTS.md:126`). The ontology has no Repository→Repository edge, so recording them as a finding rather than relabelling them is the non-distorting choice.
**Spec:** [SUCCESSOR-CAMPAIGN.md](../../SUCCESSOR-CAMPAIGN.md) S2 Lower / Materialize / Snapshot identity / Exit; the operator direction of 2026-12-04 (no semantic distortion; content, not counts); the verifier's PREREG §2.1 B5 and B6.
**Findings as tests:** `tests/unit/test_l9_org_pack_audit.py`, the `test_b*` functions (auditor-owned).

## What reproduces (auditor's own run)

| Check | Result |
|---|---|
| `lower.py` re-run in-process, against the committed `batches.jsonl` and `manifest.jsonl` | Both byte-identical |
| Row contract | Every edge row carries `from_id, to_id, evidence_ref, source_ref, confidence, assertion_status, polarity`. Batches are ≤ 500. No engine-internal property is row-supplied. Compiled facts cite the packet hash `b8162bac…`; curated facts cite a campaign record and are `curated` (PREREG B6). |
| Materialize, then read-back by content (`tests/integration/test_l9_org_s2_snapshot.py`, real `neo4j:5.18-enterprise`) | Passed. Every node's label, id and property digest, and every edge's type, endpoints, `evidence_ref` and property digest, equal the manifest. The replay creates 0 edges and leaves the content unchanged. |
| Lane unit tests, pack shape, S1 pack tests, neutrality acceptance | 155 passed, 8 skipped (dormant packs), at both heads |
| `engine/` and `chassis/` diff | Empty |
| C3 modelled with no reach and no cost evidence | Consistent with PREREG B5 and W4; not a finding |

## Verdict at `b030007` (and `83b3ad0`): FAIL (3 findings; B3 added on CTO request)

| # | Finding | Failing test |
|---|---|---|
| B1 | 12 of the 39 lowered compiled edges have only a test file as evidence. They are 3 CEG `tests/unit/test_chassis_auth_middleware.py` routes, 2 EIE test routes, and Topology's `tests/fixtures/semantic_assertion_repository` (3 routes, 2 `IMPLEMENTS`, 2 `GOVERNED_BY`). They become l9-org `PROVIDES` capabilities, **both** `Contract` nodes and **both** `DECLARES` edges. S2c F4 (on main) already records that test-file `EXPOSES` edges are not served surface. LOWER-RECEIPT does not mention it. | `test_b1_no_lowered_compiled_fact_rests_only_on_a_test_file` |
| B2 | Topology `GOVERNED_BY` (an artifact governed by a contract) is lowered as `DECLARES` (a repository declares a contract). That relabels a relation to fit the ontology. The pack's `GOVERNED_BY` is Capability→Contract. | `test_b2_topology_governed_by_is_not_relabelled_as_declares` |
| B3 | The campaign records disagree on whether DQ-3 is decided, and W1 depends on it. `curated.yaml` has `decided: false`, citing CENSUS §A (open); M2B-CLOSE:41 and VERIFY PREREG F8 agree. PR #666's M2-L9 SPEC:14-15 says withdrawal contract v1 (the DQ-3 wire form, CLOSE.md:94) "is admitted on both sides": the CEG CTO, plus EIE D19 = A "on 2026-12-04 at about 23:00 EST". No `D19` record exists on EIE main at the S2c-pinned `856901f`. The auditor does not pick a side. LOWER-RECEIPT records one reading and does not name the conflicting record. | `test_b3_lower_receipt_names_the_conflicting_dq3_record` |

Observation (not a finding): DN-D1 is recorded with Topology and CEG as owners. DECISION-WORLD-MODEL-OWNERSHIP §6 also names the Memory owner, which is not a repository in this snapshot (Option A: no completeness claim).
