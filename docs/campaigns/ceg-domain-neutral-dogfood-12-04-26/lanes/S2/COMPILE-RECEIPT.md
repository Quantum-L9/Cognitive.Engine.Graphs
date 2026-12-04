<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, evidence, s2c]
owner: engine-team
status: active
/L9_META -->

# S2c compile receipt: CEG snapshot subject (read-only Meta/Topology compile)

Lane S2c of [SUCCESSOR-CAMPAIGN.md](../../SUCCESSOR-CAMPAIGN.md) §S2, compile step only. There is no lowering, no Neo4j, and no engine change; the only test change is the lane's own test files. Nothing was written to Meta, Topology, EIE or Gate. All compile output went to scratch, outside every repository working tree.

## Result

| | |
|---|---|
| Topology Packet `semantic_hash` | `sha256:b8162bac02d373477ee405d1fb535ba1559d46a9f52c1763a758407bf2c2e8d9` (`l9.topology` 1.1.0, profile `foundational-topology@1.0.0`) |
| Compile / validation | `passed` / `passed`, receipt `receipt:8d7fc75c…f16f` |
| Replay | A second, fully independent compile reproduced the `semantic_hash`, the [`topology-packet.SHA256SUMS`](topology-packet.SHA256SUMS) (23 files), the [`repository-model-bundles.SHA256SUMS`](repository-model-bundles.SHA256SUMS), the extract and the `impact` outputs byte for byte. Runs 1–2 were diagnostic runs and are superseded (F2). |
| CEG coverage | 1 repository record, 1265 artifacts, 2556 edges |
| Immediate repository dependencies in compiled evidence | **None** (F1) |

## Inputs and tools

| Key | Repository | Revision (origin/main, 2026-12-04) |
|---|---|---|
| ceg | Quantum-L9/Cognitive.Engine.Graphs | `0c0a3d927df4ab923aa66e8f5cc8d70324838778` (PR #667) |
| gate | Quantum-L9/Constellation.Gate | `1b599afb19e82d973463f85f999cd690e258bc79` |
| eie | Quantum-L9/Enrichment.Inference.Engine | `856901f889ea3e006e34aaee8539e0cf7445976d` |
| topology | Quantum-L9/l9-constellation-topology | `1adca2d47572b4876c02a0d1c4efe5c7fce7848c` |
| meta | Quantum-L9/l9-meta-injector | `540e13f7d80969551b76a0e9120658d9cd09864e` |

Gate, EIE, Topology and Meta were compiled because the brief named them, not because compiled evidence did (F1).

Tools: producer `l9-meta-injector.repository-model` 4.4.0 (`npm run repository-model`); compiler `l9-constellation-topology` via `uv sync --locked` (version: F5); policy `l9-topology-assertion-predicates@1.4.0`; node v22.23.5, npm 10.9.9, uv 0.13.8 (pinned by Topology), Python 3.12.13.

Each run used pristine subject checkouts (`git init` + `git fetch --depth 1 origin <sha>`) and separate tool checkouts at the same SHAs. Then:

```bash
bash compile.sh <run-dir> <uv-0.13.8>       # producer x5, shared compile-packet, SHA256SUMS
python3 -I extract.py <run-dir>/topo <out>  # bounded extract
```

[`compile.sh`](compile.sh) is the exact command record. It refuses a subject holding any ignored or untracked file.

## Repository Model Packets

| Key | `semantic_hash` | `artifact_hash` | Artifacts | Evidence | Assertions | Diagnostics |
|---|---|---|---|---|---|---|
| ceg | `sha256:f9ea07385de8ea51df98f99ad159c7fadbd588668823743603f912cc8db11c6f` | `sha256:b402ba243d31b27074ae15c0c42f9fb5b48a93807bbad985279e310a1ceb81a8` | 1265 | 1310 | 19492 | 56 |
| gate | `sha256:1e29d8a7afd946141ee98085c4315fab239643c45f640b2c76dc6e4b3eccf096` | `sha256:dadd3bf0cd2a78202a67760552888de83999b1bb52847e4da566207d517a9cf4` | 698 | 709 | 3021 | 35 |
| eie | `sha256:97e1d1d1af430ba78d3962d6fa7ab47384932d20af44b81b5aa606b40b19c0c0` | `sha256:d44cbeccf92d4c806f109edbdbc56017f45f77729545f7c07184622b6c5d4016` | 1184 | 1232 | 9144 | 141 |
| topology | `sha256:8453e247b7ae4abf566ee3e1bf38893bb909a313a3ea45e295ad40d9afbfab75` | `sha256:dd772863072df7db7d984c370c044b51b6c1a240b2c2ff5bbc4b8a7220960db9` | 602 | 659 | 3059 | 23 |
| meta | `sha256:3ee228d8dfd6d24cc850a9500450fab6ce92463fac3dde1d9701fa88b5f4e18e` | `sha256:5d9ae0644ea06b57a6ca85264df8701c2b7b6f7e6690e0e653b23b6bbd86e594` | 1210 | 1321 | 5722 | 255 |

## Topology Packet contents

Payload domain counts: artifact-records 4959, capability-records 37, conflicts 32, diagnostics 3484, edge-records 10041, evidence 45669, flow-records 61, graph-records 15100, impact-indexes 5, maturity 5, repository-records 5, risks 6, semantic-claims 38008, unknowns 3175; candidate-clusters, candidate-relations, corpus-records, readiness-evidence, root-records and topology-reasoning-candidates 0 each.

Edge types: CONTAINS 9918, DEPENDS_ON 61, EXPOSES 35, SUPERSEDES 11, REFERENCES 8, BLOCKED_BY 4, IMPLEMENTS 2, GOVERNED_BY 2. No edge joins two repositories, and every repository record has empty upstream, downstream and unresolved dependency lists.

CEG's record: `primary_role` `unknown`, completeness `partial`; 11 ADR refs (ADR-103 to ADR-112, ADR-DEC-001), 7 governance refs, 22 workflows, 3 languages, 1 package manager; no owner, entrypoint or capability ids; one risk, `ownership_gap`; maturity band `mature`.

CEG's 26 non-CONTAINS edges all start at CEG or at a CEG artifact: 16 package `DEPENDS_ON` (`pyproject.toml:10–25`), 2 unresolved work-reference `DEPENDS_ON`, 4 unresolved `BLOCKED_BY` (`DEFERRED.md`) and 4 `EXPOSES` http-route (F4).

## Extract

[`extract/`](extract/) is produced by [`extract.py`](extract.py). It holds the 5 repository records (`artifact_ids` reduced to a count and a digest), the 123 non-CONTAINS edges kept whole with resolved evidence source locations, and the 9918 CONTAINS edges summarized per repository by count and digests.

Every record carries `record_sha256`, the canonical-JSON digest of the record as it appears in the packet. [`extract/MANIFEST.jsonl`](extract/MANIFEST.jsonl) lists the per-record digests, the source packet and payload hashes, and these file hashes: `repository-records.jsonl` `64dffba8491984213eb50a9881e440d966db17bd4c0cf7095534283f7dea6dfc`, `edge-records.jsonl` `a546a4b238a4920132b87dba845b7e54122338279b3a7e04e5a868d1dda28c1c`, `contains-summary.jsonl` `9640309a3da85f85df7d94f32e27ade96d9d85478584a3e0c6b1428d18248f48`.

[`tests/unit/test_s2c_extract.py`](../../../../../tests/unit/test_s2c_extract.py) (a CTO-approved write path) tests the extractor on a synthetic bundle. To verify the extract, recompile with `compile.sh`, run `extract.py`, and diff against this directory.

## Arm-ii baseline material for S4

These are Topology outputs on the run-3 packet. CEG was not evaluated here. All files are JSON Lines: line 1 is the `_l9_meta` header (C-18), then one record or section per line, so they stay reviewable and formatter-stable. Each file's first record names its command and the sha256 of the raw tool stdout.

| File | Content |
|---|---|
| [`impact-resolution-aware`](arm-ii/impact-resolution-aware.jsonl) | `impact --entity <CEG> --direction both --resolution-aware`, verbatim on one line; raw stdout `sha256:8ccff017…ce73` (2906 B). 16 packages, 0 repositories, 0 unresolved edges. |
| [`impact-both.summary`](arm-ii/impact-both.summary.jsonl) | `impact --direction both`, summarized (raw stdout 443 010 B, hash recorded). 1291 entities: 1265 artifacts, 16 packages, 6 work-references, 4 capabilities. 0 repositories, 4 held relations. |
| [`claims-ceg-repository`](arm-ii/claims-ceg-repository.jsonl) | `query-claims --subject <CEG>`: an envelope line plus 19 claims in output order; raw stdout `sha256:6fc21a53…85eb` (29449 B). |
| [`claims-ceg-conflicted.summary`](arm-ii/claims-ceg-conflicted.summary.jsonl) | `query-claims --conflict conflicted` (17 pages), filtered to CEG-owned subjects. 5227 of 16445 conflicted claims: 47 `confirmed` (`document.title`, included in full) and 5180 `possible` `unsupported-predicate` (5056 `source.import.absolute`). `filtered_claims_sha256` names its ownership filter, order and serialization in `filtered_claims_canonicalization`, and it reproduces from the raw paged output (audit R1). |

From Topology alone, arm ii can answer CEG's declared package surface (with file and line), its open deferrals, its route exposures (F4) and its conflicted document titles. What it cannot answer: any CEG↔Gate, EIE, Topology or Meta relationship (F1).

`make validate` passes on this branch after `make setup`.

## Findings

These are reported, not repaired.

- **F1: compiled evidence names no immediate repository dependency of CEG.** There are zero repository-to-repository edges. The only cross-repository coupling is the shared package `constellation-node-sdk` (CEG, Gate, EIE). CEG's `pyproject.toml:84` pins it to `Quantum-L9/Gate_SDK` @ `v1`, which is outside the campaign set. CEG source mentions Gate and EIE, but the producer emits no assertion for them (`MISSING_PRODUCER_ASSERTION` class). CTO ruling: record as found. Contract-declared dependencies enter the S2 lowering as `curated` facts.
- **F2: a Repository Model packet that claims `--revision git:<sha>` can carry content that is not in that revision.** An **untracked** file in the checkout is ingested as a new artifact. The independent audit reproduced this with an untracked `.l9/coding-agent-mode/status.json`: CEG went to 1266 artifacts with new evidence, and `semantic_hash` changed from `f9ea0738…`. The builder's re-check with different file bytes also gave 1266 artifacts and `sha256:761fcec8…`. **Ignored** files are not ingested, but they still change the hash through the `paths-omitted` diagnostic count (run 1, `e647d0a3…`; meta and topology runs with `node_modules/` or `.venv/` present). So the packet is not a function of the revision alone. `compile.sh` refuses untracked and ignored files, and the committed packet is unaffected. The owner is l9-meta-injector.
- **F3: `verify-determinism` reports `artifact_hash_equal: false`, yet `semantic_hash` and every payload hash are equal.** Two separate compiles produced byte-identical bundles. Cause: UNKNOWN. The owner is l9-constellation-topology.
- **F4: 3 of CEG's 4 `EXPOSES` http-route edges come from `tests/unit/test_chassis_auth_middleware.py`.** A test fixture is read as served surface.
- **F5:** the packet's `producer.version` is 2.0.0, while the topology `pyproject.toml` at `1adca2d` says 3.0.0.
- **F6:** `primary_role` is producer-inferred (`unknown` for CEG, EIE and Meta; `topology` for Gate and Topology). It is not a declared role.

Option A semantics apply: this snapshot claims no currentness, completeness or retirement.
