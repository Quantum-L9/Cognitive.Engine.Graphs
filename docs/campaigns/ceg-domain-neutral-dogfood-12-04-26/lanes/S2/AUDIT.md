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
