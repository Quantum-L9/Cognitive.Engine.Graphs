<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [evolution, roadmap, domain-neutral, dogfooding, successor]
owner: engine-team
status: active
/L9_META -->

# CEG evolution — domain-neutral successor roadmap (proposed 2026-12-04)

**Status:** Proposed. This document is the successor framing for [README.md](README.md) and
M1–M6. Those documents are preserved unchanged as the historical framing. Until the operator
admits this successor, the README remains the recorded roadmap.

## Destination

> CEG becomes L9's domain-neutral relational intelligence engine. It maintains
> evidence-qualified operational world models, evaluates relationships and contextual actions,
> identifies consequential uncertainties, collaborates with EIE, and supports independently
> governed decision loops across arbitrary authorized domains.
>
> RevOps is one reference application. L9 is another. Neither sets the limits of the engine.

The question CEG answers is general:

> Given an objective, a known world state, applicable constraints and available evidence, what
> conclusions, opportunities or interventions does the graph support?

The commercial question ("which action for this customer in this context") is one application
of it.

## Revised milestone forms

| Form | Prior framing | Successor framing | Change |
|---|---|---|---|
| M1 | Native graph foundation | Native graph foundation | preserved |
| M2 | Adaptive evidence and graph reasoning | Adaptive evidence and graph reasoning, including organizational evidence | extended |
| M3 | Contextual action intelligence | Contextual action intelligence, demonstrated in a non-commercial domain | extended |
| M4 | Complete RevOps enablement | **Generic decision-loop enablement.** RevOps and L9 are independent, parallel reference implementations. | reframed |
| M5 | Intelligence across business domains | Intelligence across arbitrary authorized domains | generalized |
| M6 | Collaborative RevOps platform | Collaborative, multi-domain intelligence platform with isolated tenants and domains | generalized |

```mermaid
flowchart TD
    F["M1–M3 shared foundation: graph · evidence · contextual evaluation"]
    F --> R["RevOps reference: commercial decisions (M4-RevOps)"]
    F --> L["L9 reference: repository intelligence, CTO improvement (M4-L9)"]
    R --> P["M5–M6: same engine, different world models, evidence and objectives"]
    L --> P
```

L9 activation runs **in parallel** with RevOps and does not wait for it. Each reference
application keeps its own readiness claim. The generic engine keeps a third.

## What stays fixed

- **ADR-112 domain neutrality.** No L9 organizational or RevOps commercial logic in `engine/`. Each domain is a pack.
- **Ownership.** Quantum Match stays scoring-first. EIE owns acquisition, enrichment, inference workflow and research budgets; CEG owns relational evaluation and graph consequences. Planner, GAR, CTO, source-system, execution and independent assurance boundaries are unchanged.
- **Transport.** TransportPacket is the only wire format, and Gate the only router.
- **History.** Completed campaigns (M3 CEG-ACTION-GRAPH-REALIZATION; M2 CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE) and the sealed CTO pack are not reopened.
- **Open obligations keep their owners.** GAP-4, M2-L9 and A20/A21 stay carried with their existing owners.

## Readiness principle

Snapshot intelligence comes before continuous maintenance. Get useful intelligence out of CEG
from a validated snapshot first. Make it continuously current only after leverage over direct
agent investigation has been measured and shown. A favorable evaluation is not authorization,
correlation is not causation, and a green test is not a strategic improvement.

## Successor campaign

[CEG-DOMAIN-NEUTRAL-DOGFOOD](../campaigns/ceg-domain-neutral-dogfood-12-04-26/START_HERE.md)
holds the evidence census, dependency order, acceptance matrix, evaluation protocol, cross-owner
ownership decision, and the smallest executable successor (first lane: S1, the L9 reference
domain pack).
