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

## Acceptance criteria

| Id | Criterion | Where in PREREG |
|---|---|---|
| AC-1 | One hypothesis, what refutes it, arms, runs, metrics, thresholds, each explained against the earlier trial | 1, 2, 4, 5 |
| AC-2 | New questions, each with the decision it stands for | 3 |
| AC-3 | Key from source, reachable by every arm, public only; graph-only and never-graph questions counted and justified | 3, `key_check.py` |
| AC-4 | One deterministic scoring rule with one reading, tried on invented answers kept apart | 5, `score.py`, `trial/` |
| AC-5 | Custody of a public key, and blinding of names and values | 6 |
| AC-6 | Build cost metered from the start, and how it counts | 5 |
| AC-7 | PROPOSED; freeze, admission and the master's word come first, each on its own | top |
| AC-8 | My own expectation, and what a negative result stops | 7 |

## Check it again

```bash
# DIR holds a full clone, with tags, of each repository in CORPUS.jsonl
python3 -I docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/proof/key_check.py --corpus DIR
pytest docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/proof/trial
```

Both pass on 2026-12-31. CI does not collect `docs/`, so the auditor should run both. I found the key items by searching
the checkouts, then wrote each question's rule as code. I wrote both, so a wrong reading of a question would be in both.
That is what the auditor should look for.

## What I knew, and what is open

- Before writing the questions I had read the earlier trial, the evidence in Cursor-Governance #2501, and pack `l9-ops`
  0.9.0 with its lowering. I knew the ids of the other lanes and the title of one open pull request on that pack. I read no
  branch, diff or message of another lane.
- The first draft asked for savings on seven of eight questions. It became six before any run, freeze or audit, because
  the graph holds nothing for two of them.
- This lane proposes no label or edge type, and imports no helper from `tools/lower_topology_packets.py`.
- Packets for exactly the 20 pinned commits may not exist, and whether a harness that reports tokens for each model
  request is at hand is UNKNOWN. Both are entry conditions.
- L9 memory: UNKNOWN. The connector refused its sign-in in this session.
