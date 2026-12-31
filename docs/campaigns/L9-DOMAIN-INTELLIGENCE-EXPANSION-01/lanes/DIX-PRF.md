<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, lane, proof]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-PRF: pre-registration of a new proof

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01. Assigned by the CTO, session_01X2K62JtcqZC7UMbuju7jiS, on 2026-12-31.

Brief-SHA256: f8520069c3c089f872eb4f1e0d6564c7fa812db7c7c0bc69ccf7907d93496b85

The CTO supplied this digest. I did not recompute it. This lane measures nothing and changes only `../proof/**` and this
file. The result is [`../proof/PREREG.md`](../proof/PREREG.md), status PROPOSED.

| Id | Acceptance criterion | Section of PREREG |
|---|---|---|
| AC-1 | One hypothesis, what refutes it, arms, runs, metrics, thresholds, each explained against the earlier trial | 1, 2, 4, 5 |
| AC-2, AC-3 | New questions, each with its decision; key from source, reachable by every arm, public only, reach counted | 3 |
| AC-4, AC-6 | One deterministic scoring rule, tried on invented answers kept apart; build cost metered from the start | 5 |
| AC-5 | Custody of a public key, and blinding of names and values | 6 |
| AC-7 | PROPOSED; freeze, admission and the master's word come first, each on its own | top |
| AC-8 | My own expectation, and what a negative result stops | 7 |

CI does not collect `docs/`. Run both by hand; DIR holds a clone, with tags, of each repository in `CORPUS.jsonl`:

```bash
python3 -I docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/proof/key_check.py --corpus DIR
pytest docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/proof/trial
```

- Before writing the questions I had read the earlier trial, the evidence in Cursor-Governance #2501, and pack `l9-ops`
  0.9.0 with its lowering. I read no branch, diff or message of another lane.
- The first draft asked for savings on seven of eight questions. It became six before any run or audit, because the graph
  holds nothing for two of them. The first audit (head `0ed4ca30`) then led to the wording of H-X, the charge to arm A, the
  handling of bad paths, and the order rule in PREREG. No threshold, question or key item moved.
- This lane proposes no label or edge type, and imports no helper from `tools/lower_topology_packets.py`.
- UNKNOWN: whether packets for the 20 commits exist, and whether a harness reports tokens for each model request. Both are
  entry conditions. L9 memory is UNKNOWN too: the connector refused its sign-in.
