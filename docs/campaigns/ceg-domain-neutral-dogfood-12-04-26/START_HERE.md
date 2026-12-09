<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, start-here, gmp-phase-0]
owner: engine-team
status: active
/L9_META -->

# CEG-DOMAIN-NEUTRAL-DOGFOOD — start here

**Status:** GMP Phase 0 output, proposed and awaiting operator admission (OD-1). Docs only. No
engine code, test, flag, pack or other repository was changed.

**Mandate.** CEG becomes L9's domain-neutral relational intelligence engine. RevOps and L9
are independent reference applications of the same generic mechanisms. The first L9 subject is
CEG itself, so that CEG demonstrably helps L9 improve CEG. That leverage is measured against
direct agent investigation and is not assumed.

**Baseline:** CEG `main` `7e7911e`. Architect mode active, `.github` `acbd296b`, seven
admitted projections. The sealed pack
`../ceg-action-graph-realization-12-02-26/pack/ceg-revops-cto-pack-v2.zip` is unchanged
(`sha256sum -c`: OK).

## Reading order

| Document | Contents |
|---|---|
| [CENSUS.md](CENSUS.md) | Record reconciliation, capability census, projection lifecycle, cross-owner state |
| [DEPENDENCY-ORDER.md](DEPENDENCY-ORDER.md) | Tracks A–E, the six-obligation map, remaining operator decisions |
| [SUCCESSOR-CAMPAIGN.md](SUCCESSOR-CAMPAIGN.md) | Lanes S0–S5. **First executable lane: S1.** |
| [FIRST-PROOF.md](FIRST-PROOF.md) | Pre-registered evaluation protocol, witnesses, limitations, flywheel measurement |
| [ACCEPTANCE-MATRIX.md](ACCEPTANCE-MATRIX.md) | RevOps vs L9 witnesses, anti-renaming rule, three separate readiness claims |
| [DECISION-WORLD-MODEL-OWNERSHIP.md](DECISION-WORLD-MODEL-OWNERSHIP.md) | Cross-owner decision on Topology ADR-0041 / ADR-0021 downstream ownership |
| [../../evolution/SUCCESSOR-DOMAIN-NEUTRAL.md](../../evolution/SUCCESSOR-DOMAIN-NEUTRAL.md) | Revised capability roadmap (successor to M1–M6 framing) |

## Discovery lanes

D1–D6 were read-only, ran on 2026-12-04, and changed nothing:

| Lane | Scope |
|---|---|
| D1 | record reconciliation |
| D2 | capability map |
| D3 | projection lifecycle |
| D4 | agent views |
| D5 | cross-owner |
| D6 | Topology ADR-0041 / ADR-0021 |

Their findings are consolidated with citations in CENSUS.md. Claims that were inferred rather
than verified are marked there.

## Status (2026-12-05, appended)

The campaign ran S1 through S4-R. S4-R found **no demonstrated leverage** (#695), so S5 is not admitted. The campaign now waits on operator decision D19, and the pool is idle.

The current state, the decision ledger, open items and how to adopt the pool are in [HANDOFF.md](HANDOFF.md). Read it before this file's original plan, which stays above unchanged.
