<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, proof, decision]
owner: engine-team
status: active
/L9_META -->

# The pre-registered comparison is not run

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01. Lane: DIX-PROOF-NOTE.

## Decision

The comparison that [PREREG](../proof/PREREG.md) describes is not run. The master CTO decided this on 2026-12-31 in Eastern time, which is 2027-01-01 UTC, before any arm had run. The operator can overrule it.

## What holds

- The earlier result, no demonstrated leverage, stands.
- Nobody claims that the graph saves an agent work on finding references.
- Facts about current state in CEG are not affected.

## Why

The packets for the 20 repositories were prepared and checked. That one step costs 2,433,564 tokens. Spread over 300 questions, as PREREG asks, it is 8,112 for each.

The count is the sum over all requests of the step, without other work and without the session's fixed start. PREREG section 5 leaves the fixed start out of a run, so it is left out here too. The auditor decided that from the text.

In the [earlier trial](../../ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4R-RESULT.md), arm i, which only read the repositories, spent 15,459 tokens for each question. If it spends as much again, this much is left for the graph's own run and every later build step together:

| To win | Left for each question | Also needed |
|---|---|---|
| by cost | at most 2,709 tokens | correctness at most 0.05 lower |
| by quality | at most 8,120 tokens | correctness at least 0.10 higher |

These are not all the conditions. PREREG section 1 lists the others, among them fewer tokens on at least 6 of the 8 questions by cost, and higher correctness on at least 3 of the 8 by quality.

The graph itself, its loading, its check and the tools to ask it were still to be built.

[The auditor's answer](https://github.com/Quantum-L9/Cognitive.Engine.Graphs/pull/968#issuecomment-8269429399): the outcome is not certain, but a win is unlikely.

A loss would not have taken back a claim, because nobody makes it today. It would also have stopped the work that PREREG section 7 names, whose only reason is that saving. The master CTO has decided the same without a run: a lane of this campaign that exists only for that saving stops. None is open.

## What stays

- The nine frozen files in `proof/` are unchanged, and the status there stays PROPOSED.
- No amendment was adopted.
- Another attempt needs what PREREG names for one: a new hypothesis, new questions and a new key.

This note says nothing about uses of the graph that were not measured.
