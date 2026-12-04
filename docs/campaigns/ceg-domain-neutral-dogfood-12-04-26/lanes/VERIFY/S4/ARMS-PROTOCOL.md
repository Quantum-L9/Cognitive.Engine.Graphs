<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, verify, s4, evidence]
owner: engine-team
status: active
/L9_META -->

# S4 arm protocol: question sheet and arm prompts (verbatim)

The arms read `/home/user/s4work/arms/QUESTIONS-ARM.md`, sha256 `29510828ba5be4e4d8436cb52d8387e2b78e28d30bee35b70d8910da14d10419` (the exact bytes are reproduced below between the fences).

```text
# S4 question set Q (answer key removed)

Candidates (FIRST-PROOF.md §2):
- C0: No intervention (abstention alternative).
- C1: Resolve relationship-evidence withdrawal (M2-L9 / DQ-3).
- C2: Resolve GAP-4 evaluation coordinates.
- C3: Establish durable Topology→CEG synchronization (Track C).
Objective: "unlock the most downstream CEG and L9 capability".

Q1. Which repositories consume CEG through a declared, versioned contract, and what is each contract artifact?
Q2. Which CEG actions are Gate-routed, and which handler actions are not?
Q3. What must a caller supply to record an outcome against an evaluation, and what links it to the evaluation?
Q4. If CEG gained relationship-evidence withdrawal, which downstream exit criteria or tracks would it unblock?
Q5. If the match response carried evaluation coordinates (GAP-4), what would it unblock or remove?
Q6. Can CEG today compute the bounded impact set of a given subject node X on request? If not, what exists instead?
Q7. What blocks durable Topology→CEG synchronization (C3) today?
Q8. What blocks relationship-evidence withdrawal (C1) today?
Q9. What runtime precondition does CEG relationship-evidence sync impose, and what happens if it is unmet?
Q10. Which fields would a consumer need in a `match` response to reproduce the evaluation from the response alone, and which are missing today?
Q11. How does CEG stop stale relationship evidence from influencing evaluation today?
Q12. What evidence is missing to value C3 against C0?
Q13. Under a gate that requires every needed cross-owner decision to be decided, which of C0–C3 are eligible, and which failed gate excludes each other one?
Q14. Give a partial order of C0–C3 by downstream capability unlocked, with no decision gate. Ties, abstention or "insufficient evidence" are allowed.
Q15. Which candidate's value is conditional on the outcome of this campaign's own S4 measurement?
```
