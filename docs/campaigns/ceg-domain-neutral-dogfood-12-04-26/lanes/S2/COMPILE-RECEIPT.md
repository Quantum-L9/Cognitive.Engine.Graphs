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

Lane S2c of [SUCCESSOR-CAMPAIGN.md](../../SUCCESSOR-CAMPAIGN.md) §S2, compile step only. No lowering, no Neo4j, no engine or test change, and no write to Meta, Topology, EIE or Gate. All compile output was written to a scratch directory outside every repository working tree.

## Result

| | |
|---|---|
| Topology Packet `semantic_hash` | `sha256:b8162bac02d373477ee405d1fb535ba1559d46a9f52c1763a758407bf2c2e8d9` |
| Packet type | `l9.topology` 1.1.0, profile `foundational-topology@1.0.0` (`sha256:5d92409d…398d80`) |
| Compile / validation status | `passed` / `passed`, receipt `receipt:8d7fc75c…f16f` |
| Replay | A second, fully independent compile reproduced the same `semantic_hash`, a byte-identical `SHA256SUMS` over all 23 bundle files, byte-identical Repository Model bundles, a byte-identical extract and byte-identical `impact` outputs. |
| CEG coverage | Present: 1 repository record, 1265 artifacts, 2556 edges. |
| Immediate repository dependencies named by compiled evidence | **None.** See F1. |

## Inputs

| Key | Repository | Revision |
|---|---|---|
| ceg | Quantum-L9/Cognitive.Engine.Graphs | `0c0a3d927df4ab923aa66e8f5cc8d70324838778` (origin/main, PR #667) |
| gate | Quantum-L9/Constellation.Gate | `1b599afb19e82d973463f85f999cd690e258bc79` |
| eie | Quantum-L9/Enrichment.Inference.Engine | `856901f889ea3e006e34aaee8539e0cf7445976d` |
| topology | Quantum-L9/l9-constellation-topology | `1adca2d47572b4876c02a0d1c4efe5c7fce7848c` |
| meta | Quantum-L9/l9-meta-injector | `540e13f7d80969551b76a0e9120658d9cd09864e` |

All revisions were origin/main at 2026-12-04. The brief named Gate, EIE, Topology and Meta as the expected dependencies. They were compiled because the brief named them, not because compiled evidence did (F1).

## Tools

| Tool | Version | Source |
|---|---|---|
| Repository Model producer | `l9-meta-injector.repository-model` 4.4.0 | meta @ `540e13f`, `npm ci`, run as `npm run repository-model` |
| Topology compiler | `l9-constellation-topology` 2.0.0 per the packet's `producer` field; `pyproject.toml` says 3.0.0 | topology @ `1adca2d`, `uv sync --locked` |
| Interpreter policy | `l9-topology-assertion-predicates@1.4.0` (`sha256:de9d7ad3…d8d120`) | carried in the packet |
| Runtimes | node v22.23.5, npm 10.9.9, uv 0.13.8 (the topology repo pins `==0.13.8`), Python 3.12.13 (topology venv) | |

## Commands

Each run had its own pristine subject checkouts, created with `git init`, `git fetch --depth 1 origin <sha>` and `git checkout FETCH_HEAD`, plus its own tool checkouts at the same SHAs (`npm ci` in meta, `uv sync --locked` in topology). Then:

```bash
bash compile.sh <run-dir> <uv-0.13.8>       # this directory: producer x5, then compile-packet, then SHA256SUMS
python3 -I extract.py <run-dir>/topo <out>  # this directory: bounded extract
```

[`compile.sh`](compile.sh) is the exact command record. Per subject it runs:

```bash
npm run --silent repository-model -- <src>/<key> --name <Repository> --revision git:<sha> --out <run>/rmp/<key>
```

Then it runs one shared compile:

```bash
uv run --locked l9-topology compile-packet --repo-root . \
  --input-bundle <run>/rmp/ceg --input-bundle <run>/rmp/gate --input-bundle <run>/rmp/eie \
  --input-bundle <run>/rmp/topology --input-bundle <run>/rmp/meta --out <run>/topo
```

The script refuses to run if any subject checkout holds an ignored or untracked file, and fails if the compile changed one.

## Repository Model Packets

| Key | `semantic_hash` | `artifact_hash` | Artifacts | Evidence | Assertions | Diagnostics |
|---|---|---|---|---|---|---|
| ceg | `sha256:f9ea07385de8ea51df98f99ad159c7fadbd588668823743603f912cc8db11c6f` | `sha256:b402ba243d31b27074ae15c0c42f9fb5b48a93807bbad985279e310a1ceb81a8` | 1265 | 1310 | 19492 | 56 |
| gate | `sha256:1e29d8a7afd946141ee98085c4315fab239643c45f640b2c76dc6e4b3eccf096` | `sha256:dadd3bf0cd2a78202a67760552888de83999b1bb52847e4da566207d517a9cf4` | 698 | 709 | 3021 | 35 |
| eie | `sha256:97e1d1d1af430ba78d3962d6fa7ab47384932d20af44b81b5aa606b40b19c0c0` | `sha256:d44cbeccf92d4c806f109edbdbc56017f45f77729545f7c07184622b6c5d4016` | 1184 | 1232 | 9144 | 141 |
| topology | `sha256:8453e247b7ae4abf566ee3e1bf38893bb909a313a3ea45e295ad40d9afbfab75` | `sha256:dd772863072df7db7d984c370c044b51b6c1a240b2c2ff5bbc4b8a7220960db9` | 602 | 659 | 3059 | 23 |
| meta | `sha256:3ee228d8dfd6d24cc850a9500450fab6ce92463fac3dde1d9701fa88b5f4e18e` | `sha256:5d9ae0644ea06b57a6ca85264df8701c2b7b6f7e6690e0e653b23b6bbd86e594` | 1210 | 1321 | 5722 | 255 |

Full hashes for every bundle file are in [`repository-model-bundles.SHA256SUMS`](repository-model-bundles.SHA256SUMS).

## Topology Packet SHA256SUMS

These are the run-3 values, and run 4 produced the identical file. A copy is in [`topology-packet.SHA256SUMS`](topology-packet.SHA256SUMS).

```text
989f6a1886c9aa5554edf06ada460d5b30b095ca9cb443d395209d83a687291b  ./manifest.json
1df2a9ab5e8de288fa48fa8549594cf363f4018681554dc3cc95b15e0591495b  ./packet.json
616498eed7e091b652d7dff6df6e551d6f92f93f9202546554b1ed0c6e489238  ./payload/artifact-records.json
37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570  ./payload/candidate-clusters.json
37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570  ./payload/candidate-relations.json
989d8a7a6e0dd075ce4718238a63dc2fbc453acc39a5f57731f4e4fafc11d877  ./payload/capability-records.json
e77be6a5312251336499407f4af5c0981b591962625d975671b7d8ca51dfda9b  ./payload/conflicts.json
37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570  ./payload/corpus-records.json
b7a8ed6e9155433c51bce45fc220bef17ae159c5d1416687122086e2650a0d37  ./payload/diagnostics.json
b4e11e5fb8b15212b9e56068811ffc6fc7cc25ca5ff39d0e906750b4b763d477  ./payload/edge-records.json
f95f0f2dee64579ce6d1bc0ca6579040a3245c35081fa2db52608ce459c258ef  ./payload/evidence.json
b35fba7f26bc619e24c0391628f3b2aebc299f8cef948e25ba03dd17a6a79de3  ./payload/flow-records.json
4585acf4cf43edeb01d05783e1975c3b365e7ed1b37ac613161fa3febd6fe4e0  ./payload/graph-records.json
42c7c804775c847f96e23a1f7bcd8d16a979f3372ea85488efeff460a84f2e5a  ./payload/impact-indexes.json
9178c90bca01fd34f9c37175086f6ebfcf6ba4b261309c382ba944ff8362825f  ./payload/maturity.json
37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570  ./payload/readiness-evidence.json
1e0b2a31f58684b6daf1760308cc1d5e82248da799c88124a0bc8df83d3a2957  ./payload/repository-records.json
4fdab9d93ad377636a4d35aba7be257bdd788d78fbca2b278e364f6d3c0c5693  ./payload/risks.json
37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570  ./payload/root-records.json
420ba30536d3fade24d6351a9edd260d771ea6a4e7374f8bc88dd36e080643fb  ./payload/semantic-claims.json
37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570  ./payload/topology-reasoning-candidates.json
f51195895651b4c1e6ef8e408b6c48791115ef8e137d5981fd58d024024d8d67  ./payload/unknowns.json
78235723b7c543901adafb8b7277b2fc83fed98c6e535f6ec179340745d5f67d  ./receipts/validation-receipt.json
```

## Payload domain counts

| Domain | Records | Domain | Records |
|---|---|---|---|
| artifact-records | 4959 | impact-indexes | 5 |
| candidate-clusters | 0 | maturity | 5 |
| candidate-relations | 0 | readiness-evidence | 0 |
| capability-records | 37 | repository-records | 5 |
| conflicts | 32 | risks | 6 |
| corpus-records | 0 | root-records | 0 |
| diagnostics | 3484 | semantic-claims | 38008 |
| edge-records | 10041 | topology-reasoning-candidates | 0 |
| evidence | 45669 | unknowns | 3175 |
| flow-records | 61 | graph-records | 15100 |

Edge types: CONTAINS 9918, DEPENDS_ON 61, EXPOSES 35, SUPERSEDES 11, REFERENCES 8, BLOCKED_BY 4, IMPLEMENTS 2, GOVERNED_BY 2. No edge joins two repositories, and every repository record has empty `upstream_repository_ids`, `downstream_repository_ids` and `unresolved_dependencies`.

## Repository records

`record_sha256` is the canonical-JSON digest of the record as it appears in the packet (see the extract manifest).

| Repository | `primary_role` | Artifacts | Completeness | `record_sha256` (prefix) |
|---|---|---|---|---|
| Cognitive.Engine.Graphs | unknown | 1265 | partial | `sha256:7e4d7dbe634de09b` |
| Constellation.Gate | topology | 698 | partial | `sha256:220fae51eed57856` |
| Enrichment.Inference.Engine | unknown | 1184 | partial | `sha256:74633dc50f2dfb3f` |
| l9-constellation-topology | topology | 602 | partial | `sha256:0160990da3c2422e` |
| l9-meta-injector | unknown | 1210 | partial | `sha256:fc568a9dbcc7736b` |

CEG's record has 11 `adr_refs` (ADR-103 to ADR-112, ADR-DEC-001), 7 `governance_refs`, 22 workflows, 3 languages and 1 package manager. It has no owner, entrypoint or capability ids, and its one risk is `ownership_gap` ("No repository owner is declared or observed"). Maturity band: `mature`.

## CEG edge records (non-CONTAINS)

There are 26 edges. Every one starts at CEG or at a CEG artifact, and none ends in another repository.

| Type | Target | Assertion object | Source location |
|---|---|---|---|
| DEPENDS_ON ×16 | `package:{apscheduler, asyncpg, constellation-node-sdk, fastapi, httpx, neo4j, numpy, openai, prometheus-client, pydantic, pydantic-settings, python-multipart, pyyaml, structlog, types-pyyaml, uvicorn}` | package name | `pyproject.toml:10–25` |
| DEPENDS_ON | work-reference (unresolved) | Neo4j Enterprise Edition 5.7+ (relationship property uniqueness constraints) | `docs/FEATURE_GATES.md:2025` |
| DEPENDS_ON | work-reference (unresolved) | GMP-92 (Wire Learning Engine) | `agents/cursor/prompts/gmp_examples/GMP-Action-Add-Learning-API-Routes.md:7` |
| BLOCKED_BY | work-reference (unresolved) | Provider SDK selection (not yet finalized for production) | `DEFERRED.md:46` |
| BLOCKED_BY | work-reference (unresolved) | Requires the contract author … to make the mapping decisions | `DEFERRED.md:75` |
| BLOCKED_BY | work-reference (unresolved) | Explicit Founder approval to delete (files marked, not removed) | `DEFERRED.md:94` |
| BLOCKED_BY | work-reference (unresolved) | Founder decision on fusion semantics | `DEFERRED.md:120` |
| EXPOSES ×3 | `capability:http-route:*` | none | `tests/unit/test_chassis_auth_middleware.py:61,65,69` |
| EXPOSES | `capability:http-route:*` | none | `chassis/chassis_app.py:566` |

The full records, with evidence content hashes, are in [`extract/edge-records.jsonl`](extract/edge-records.jsonl). The 2530 CEG CONTAINS edges are summarized in [`extract/contains-summary.jsonl`](extract/contains-summary.jsonl).

## Extract

[`extract/`](extract/) is produced by [`extract.py`](extract.py) and covers the five repository records and 123 non-CONTAINS edges, each kept whole with `record_sha256` and resolved evidence source locations. The 9918 CONTAINS edges are summarized per repository by count, an id-list digest and a record-digest digest. `artifact_ids` lists are reduced to a count and a digest. [`extract/MANIFEST.jsonl`](extract/MANIFEST.jsonl) lists the per-record digests, the source packet `semantic_hash`, the source payload file hashes and the extract file hashes:

| File | sha256 |
|---|---|
| `repository-records.jsonl` | `64dffba8491984213eb50a9881e440d966db17bd4c0cf7095534283f7dea6dfc` |
| `edge-records.jsonl` | `a546a4b238a4920132b87dba845b7e54122338279b3a7e04e5a868d1dda28c1c` |
| `contains-summary.jsonl` | `9640309a3da85f85df7d94f32e27ade96d9d85478584a3e0c6b1428d18248f48` |

[`tests/unit/test_s2c_extract.py`](../../../../../tests/unit/test_s2c_extract.py) covers `extract.py` on a synthetic bundle: subject filtering, CONTAINS summarization, `record_sha256` re-derivation, determinism across two runs and missing-subject rejection. The CTO added that one file to the lane's write paths in answer to Codex P1.

To verify, recompile from the input SHAs with `compile.sh`, run `extract.py` on the result and diff the output against this directory. Any single record can be checked with its `record_sha256` against `payload/{repository,edge}-records.json` of any recompiled packet.

## Replay

| Check | Run 3 | Run 4 (independent) |
|---|---|---|
| Topology `semantic_hash` | `b8162bac…e8d9` | `b8162bac…e8d9` |
| `SHA256SUMS` (23 files) | — | identical |
| Repository Model bundles (5) | — | identical (`diff -r`) |
| Extract | — | identical (`diff -r`) |
| `impact` (both, resolution-aware) | — | identical (`cmp`) |
| `l9-topology verify-determinism` (run 3 inputs) | `semantic_hash_equal: true`, `payload_hashes_equal: true`, `artifact_hash_equal: false`, status `passed` | — |

Runs 1 and 2 were diagnostic runs and are superseded. They are reported under F2.

## Arm-ii baseline material for S4

This section holds Topology output only. CEG was not evaluated in this lane. All outputs come from the run-3 packet.

| File | Command | Content |
|---|---|---|
| [`arm-ii/impact-resolution-aware.jsonl`](arm-ii/impact-resolution-aware.jsonl) | `impact --entity repo:Quantum-L9/Cognitive.Engine.Graphs --direction both --resolution-aware` | Full output: 16 affected packages, 0 repositories, 0 capabilities, 0 unresolved edges. |
| [`arm-ii/impact-both.summary.jsonl`](arm-ii/impact-both.summary.jsonl) | `impact --entity repo:Quantum-L9/Cognitive.Engine.Graphs --direction both` | Summary plus sha256 of the 443 010-byte full output: 1291 affected entities (1265 artifacts, 16 packages, 6 work-references, 4 capabilities), 0 repositories, 4 held relations, 0 cycles. |
| [`arm-ii/claims-ceg-repository.jsonl`](arm-ii/claims-ceg-repository.jsonl) | `query-claims --subject repo:Quantum-L9/Cognitive.Engine.Graphs --limit 1000` | All 19 repository-subject claims: 16 `package.dependency`, plus `package.server`, `package.framework` and `package.name`. |
| [`arm-ii/claims-ceg-conflicted.summary.jsonl`](arm-ii/claims-ceg-conflicted.summary.jsonl) | `query-claims --conflict conflicted` (17 pages of 1000), filtered to CEG-owned subjects | 5227 of the packet's 16445 conflicted claims are CEG's: 47 `confirmed` (all `document.title`, included in full) and 5180 `possible`, all `unsupported-predicate` (5056 `source.import.absolute`, 63 `workflow.uses_action`, 40 `workflow.job`, 19 `workflow.job_needs`, 2 `workflow.uses_reusable_workflow`). |

Every extract and arm-ii file is JSON Lines. Line 1 is the `_l9_meta` header (contract C-18), and each later line holds one record or one section. One line per record keeps the evidence reviewable under the repository's PR size policy, and it keeps the files byte-stable, because no formatter rewrites `.jsonl`. Each arm-ii file's first record line names the command and the sha256 of the raw tool stdout:

- `impact-resolution-aware`: the output is kept verbatim on one line; raw stdout is `sha256:8ccff017279bdad11be99b7363dc2bcae576895bb7c15d11316a379fe836ce73` (2906 bytes).
- `claims-ceg-repository`: the output is split into an `envelope` line (the output without `result.claims`) plus one line per claim, in output order; raw stdout is `sha256:6fc21a53f600e2bae0dd565abb64c6b79c947bfa2138fee9f7b5b641aa7c85eb` (29449 bytes).

What arm ii can answer from Topology alone, at this snapshot:

- CEG's declared package surface, with file and line.
- Its open deferrals as unresolved BLOCKED_BY work-references.
- 4 HTTP-route exposures, of which 3 come from a test file (F4).
- The conflicted document titles.

What it cannot answer: any CEG↔Gate, CEG↔EIE, CEG↔Topology or CEG↔Meta relationship (F1).

## Validation

`make validate` passed (exit 0) on this branch after `make setup`. The first run failed only because the local `.venv` lacked the `uv` module, an environment defect that `make setup` repairs.

## Findings

These are reported, not repaired. No finding was hidden or worked around.

- **F1: compiled evidence names no immediate repository dependency of CEG.** The shared five-repository compile has zero repository-to-repository edges, and CEG's record has empty upstream, downstream and unresolved dependency lists. The only cross-repository coupling it shows is the shared external package `package:constellation-node-sdk`, a dependency of CEG, Gate and EIE. CEG's `pyproject.toml:84` resolves that package to `Quantum-L9/Gate_SDK` @ tag `v1`, which is outside the campaign repository set. CEG source mentions Gate and EIE (for example `engine/handlers.py` and `scripts/validate_sdk_pin.py`), but the producer emits no assertion for those mentions. This is the same class as the prior qualification's `MISSING_PRODUCER_ASSERTION`. Raised to the CTO as a question.
- **F2: Repository Model `semantic_hash` depends on ignored working-tree contents, not only on `--revision`.** The CEG packet compiled from a checkout that held one ignored directory (`.l9/coding-agent-mode/`, written by this session's mode activation) hashed to `sha256:e647d0a3…`. The pristine checkout hashed to `sha256:f9ea0738…`. The only payload difference is the `paths-omitted` diagnostic count (2 versus 1). Meta and Topology subjects compiled with `node_modules/` or `.venv/` present also hashed differently from pristine (meta `f627079d…` versus `3ee228d8…`, topology `f671d326…` versus `8453e247…`). So a packet that claims `git:<sha>` is not a function of that revision alone. `compile.sh` therefore refuses non-pristine subjects. The owner is l9-meta-injector.
- **F3: `verify-determinism` reports `artifact_hash_equal: false` while `semantic_hash` and every payload hash are equal.** Two separate compile processes (runs 3 and 4) produced byte-identical bundles, so the unequal artifact hash appears only inside the tool's own in-process double compile. Cause: UNKNOWN. The owner is l9-constellation-topology.
- **F4: 3 of CEG's 4 `EXPOSES` http-route edges come from `tests/unit/test_chassis_auth_middleware.py`.** A test fixture is read as an exposed capability. Arm ii should not count those as CEG's served surface.
- **F5: version label.** The packet's `producer.version` is 2.0.0, while the topology `pyproject.toml` at `1adca2d` says 3.0.0.
- **F6: `primary_role` is `unknown` for CEG, EIE and Meta, and `topology` for Gate and Topology.** The roles are producer-inferred and partial, so arm ii should not treat them as declared roles.

Option A semantics apply: this snapshot claims no currentness, completeness or retirement.
