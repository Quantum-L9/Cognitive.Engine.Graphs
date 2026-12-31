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

The CTO supplied this digest. I did not recompute it.

## Objective

A new, falsifiable hypothesis about where CEG gives engineering leverage, with a new question set, an answer key and
a decision rule, all fixed before any arm runs. **This lane measures nothing.** The result is
[`../proof/PREREG.md`](../proof/PREREG.md), status PROPOSED.

## Write paths

`docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/proof/**` and this file. No pack, adapter, engine or test outside
`proof/` changes.

## Acceptance criteria

| Id | Criterion | Where |
|---|---|---|
| AC-1 | One hypothesis, what refutes it, arms, runs, metrics and thresholds, each explained against the earlier trial | PREREG sections 1, 2, 4, 5 |
| AC-2 | New questions, none of Q1 to Q15 reused or reworded, each with the decision it stands for | PREREG section 3, `QUESTIONS.jsonl` |
| AC-3 | Every key item from source with repository, file, line and commit; reachable by every arm; questions only the graph, or never the graph, can answer are counted and justified; public repositories only | PREREG section 3, `KEY.jsonl`, `key_check.py` |
| AC-4 | One deterministic scoring rule with one reading, tried on invented answers kept apart | PREREG section 5, `score.py`, `trial/` |
| AC-5 | Custody: who sees the key and when, how arms are kept from a public key, how blinding covers names and values | PREREG section 6 |
| AC-6 | Build cost metered from the start, and how it counts | PREREG section 5, "Cost of building" |
| AC-7 | Status PROPOSED; freeze, admission and the master's word are separate and all come first | PREREG, top |
| AC-8 | My own expectation, and what a negative result stops | PREREG section 7 |

## Check it again

```bash
# DIR holds a full clone, with tags, of each repository in CORPUS.jsonl
python3 -I docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/proof/key_check.py --corpus DIR
pytest docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/proof/trial
```

Run on 2026-12-31: the first finds all 57 items on their lines, and nothing in source that the key lacks. The second
passes. CI does not collect `docs/`, so both are run by hand. The auditor should run both.

How the key was made: I found the items by searching the checkouts, then wrote each question's rule as code. The rules
and my findings agree. I wrote both, so a wrong reading of a question would be in both. That is what the auditor should
look for.

## Decisions in this lane

- **The key is committed in plain text.** A digest alone would keep it from the builder of the graph, but the auditor
  could not check it and it would exist only in this session. PREREG section 6 says how arms and builder are kept from
  it.
- **Two of the eight questions that count have nothing in the graph.** Without them the set would be picked to suit it.
- **Six of eight, not seven.** The draft asked for savings on seven questions. With those two, that could be lost before
  the start. Changed before any run, freeze or audit.
- **Wall time decides nothing.** It did in the earlier rule, where it never changed a verdict.
- **Nothing for the ontology.** This lane proposes no label or edge type, and imports no helper from
  `tools/lower_topology_packets.py`.

## What I knew when I wrote the questions

- The earlier trial in full, and the evidence in Cursor-Governance #2501.
- The ids of the other lanes, and the title of one open pull request on the `l9-ops` pack. I read no branch, diff or
  message of another lane.
- Pack `l9-ops` 0.9.0 and its lowering, from source. I asked no graph.

## Open

- Packets for exactly the 20 pinned commits may not exist. That is an entry condition: without them no arm runs.
- The runs need a harness that reports tokens for each model request. Whether one is at hand is UNKNOWN.
- L9 memory: UNKNOWN. The connector refused its sign-in in this session.
