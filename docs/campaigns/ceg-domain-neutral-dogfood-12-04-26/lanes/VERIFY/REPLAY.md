<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, first-proof, replay, verifier]
owner: engine-team
status: active
/L9_META -->

# VERIFY — independent replay of S2 and S3

**Principle.** The verifier trusts recorded **inputs**: SHAs, source packets and the request
record. It trusts no lane **output**: batches, manifest, read-back or evaluation rows. Each
output is recomputed in a fresh environment and compared byte for byte, or by canonical digest.
A mismatch is evidence. It is classified (rules/95) and reported to the CTO. Nothing is
adjusted to match.

**Canonical digest.** `sha256` of the canonical JSON form: UTF-8, keys sorted, no insignificant
whitespace, numbers in shortest round-trip form. Any list whose order is not semantically
meaningful is sorted by a stated key first. CEG's own canonical JSON digest
(`engine/sync/idea_portfolio.py:251-256`) is the reference form. If S2's manifest uses another
form, the verifier recomputes in that form **and** this one, and records both.

## 1. Inputs the verifier takes from the lanes

Only these are taken, and each is checked before use:

| Input | Check |
|---|---|
| Subject repository list and SHAs (S2) | Each SHA resolves in its repository. The list matches the §1 rule in FIRST-PROOF (consumed or consuming through a declared contract). The verifier compares it to its own list ([QUESTIONS.md](QUESTIONS.md) Q1) and reports differences. |
| Meta-Injector and Topology tool SHAs, and the exact command lines | The SHAs resolve. The commands are the ones in SUCCESSOR-CAMPAIGN S2. |
| The lowering mapping code and the S1 pack, at the S2 PR head | Read after the pre-registration merges. Pinned by commit. |
| Curated-fact source records | Each `evidence_ref` resolves to a campaign record on `main` at a pinned commit. |
| S3 caller-side reproduction record | Request bodies, flags, effective weights, `get_domain` `served_revision`, tenant, Neo4j image digest. |

## 2. Replay of S2 materialization (content, not counts)

Run on a clean scratch directory outside every repository, with no lane artifact on disk.

1. **Recompile.** For each subject, run
   `npm run repository-model -- <repo> --name <name> --revision git:<sha> --out <scratch>`
   at the recorded Meta SHA. Then run `l9-topology compile-packet --input-bundle <rmp> …` at
   the recorded Topology SHA.
   - Compare each packet's `semantic_hash` and the `SHA256SUMS` with the manifest.
   - A difference stops the replay. Classify it: nondeterministic compile (environment or
     flake), wrong input SHA (lane defect), or tool change.
2. **Re-lower.** Run the committed lowering mapping on the recompiled packets. Compare every
   batch's canonical digest with the manifest's batch digests.
   - Then check, row by row, **without** using the mapping. This is an independent reading of
     the packet:
     - every `repository-records` and `edge-records` entry in the packet appears in exactly one
       lowered row, and vice versa;
     - each edge row carries `evidence_ref`, `source_ref`, `assertion_status` and `polarity`;
     - batches have ≤ 500 rows (`engine/sync/generator.py:1088-1100`).
   - Curated rows: each carries `evidence_ref` to its record and is marked `curated`. Its fact
     content matches the cited record line, which the verifier reads.
   - A compiled row marked `curated`, or the reverse, fails the check.
3. **Re-materialize.** Use a fresh testcontainers Neo4j Enterprise ≥ 5.7 at the recorded image
   digest. In order: `init_schema`, node `sync`, relationship `sync`, with the lane's pack
   active in a test pack root and the verifier's own copy of the recomputed batches.
4. **Read back the content.** Use one read-only Cypher, outside the engine, per label and per
   relationship type, filtered on `_tenant`.
   - Export every node and edge with all stored properties. Exclude `_`-prefixed engine
     bookkeeping, and list the excluded keys.
   - Compute one canonical digest per label and per type, plus an overall digest.
   - **Pass condition:** every per-label and per-type digest equals the digest of the
     corresponding expected content, as derived from the verifier's recomputed batches. Counts
     are reported but are not sufficient.
5. **Idempotence.** Replay the relationship `sync` once more. Every edge digest is unchanged and
   no edge is added. The `ON CREATE SET` semantics of `relationship_merge_query`
   (`engine/sync/generator.py:1409-1426`) predict this. Replay the node `sync` too and report
   any difference.
6. **Compare with the lane.** Compare the verifier's digests with the S2 manifest's read-back.
   Report agreement or the exact differing labels and types.

## 3. Replay of S3 evaluation

1. **Environment.** Use the database from §2.3–§2.5: the verifier's own materialization, never
   the lane's. Set flags exactly as recorded: the four AG-04R flags on, every other setting at
   its default, checked against `engine/config/settings.py` at the recorded CEG SHA.
2. **Coordinates first (GAP-4 limitation).**
   - Call `get_domain` and compare `served_revision` with the record before and after each
     request batch. A difference invalidates that batch.
   - Recompute effective weights from the served spec and the request overrides. Never take them
     from `scoring_meta.weights_used` (`engine/handlers.py:1826-1829`).
3. **Re-run each recorded request**: both directions, base snapshot, and each witness variant
   W1–W7.
   - Witness variants are rebuilt by the verifier from the base batches plus the documented
     delta. Delta-free rebuilds are run as controls.
   - Compare rows on eligibility, failed gates, score, rank, dimension values, knownness,
     weighted contributions, evidence refs and missing evidence. Exclude only `query_id` and
     `execution_time_ms` (`engine/handlers.py:1984-1990`).
4. **Score by hand from source.** For at least the base snapshot, in both directions:
   - compute each candidate's eligibility and score by hand from the pack's gate, traversal and
     scoring declarations and the read-back content;
   - this does not use `match`. It checks the engine, not only the replay;
   - any disagreement is classified as a pack defect, an engine defect or a verifier error
     before it is reported.
5. **Judge against the pre-registration.**
   - Check B1–B7 and W1–W7 against [PREREG.md](PREREG.md) §2. Each is pass, fail, or
     "pre-registration premise differs". The last applies when the snapshot manifest shows
     evidence that differs from PREREG §1.1, and is reported with that evidence.
   - Order agreement with the baseline (PREREG §1.2) is reported, never required.
   - An outcome is unjustified only as FIRST-PROOF §4 defines it.
6. **W2 traversal check.** From the pack's traversal patterns, confirm that the changed fact is
   reachable from no candidate within `*1..N`.
7. **W6.** Use at least two insertion orders, generated by the verifier with a recorded seed.

## 4. Output

The verifier's S3 verification record lists:

- every input SHA and digest it used;
- its recomputed manifest;
- per-check pass or fail with the observed values;
- the GAP-4 and M2-L9 limitations (FIRST-PROOF §6);
- the verifier's tool-call, token and wall-time cost.

It does not restate lane claims it did not reproduce.
