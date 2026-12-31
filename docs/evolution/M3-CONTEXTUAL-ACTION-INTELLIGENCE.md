<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [evolution, action-graph, acceptance]
owner: engine-team
status: active
/L9_META -->

# M3 — Contextual action intelligence

[Evolution roadmap](README.md) · [Source index](SOURCE-INDEX.md)

## Purpose and form

CEG evaluates **Action × Entity × Context** through its existing native graph machinery. A consumer can distinguish action instances, understand which are graph-eligible, compare declared utility or priorities, identify unknowns, select an explicit abstention alternative and reproduce the evaluation.

This was the accepted development objective `CEG-ACTION-GRAPH-REALIZATION`, preserved from the CTO pack; that campaign closed on 3 December 2026 (see [Outcome](#outcome-ceg-action-graph-realization-closed-2026-12-03)). M3 is not a new public action handler, second ranking service or authorization for CEG to execute the chosen business action. A graph candidate's eligibility is distinct from the consuming workflow's action permission.

## Baseline and status

**Status: campaign closed 2026-12-03; the outcome and its exact limits are recorded under [Outcome](#outcome-ceg-action-graph-realization-closed-2026-12-03).** The rest of this paragraph is the pre-campaign baseline, kept as written. CEG main at `1e2df8830a0d557f3dcf914e1103acbfefdf1a52` contains native candidate directions, traversal, gates, additive scoring, arbitration, supported sync, stable identities and knownness machinery. The donor's Action Graph asks whether those mechanisms can realize contextual action evaluation. Source inspection does not answer the runtime question by itself. [S03](SOURCE-INDEX.md#s03), [S13](SOURCE-INDEX.md#s13)

The original experimental YAML `ceg-action-proof-spec.yaml` is `0.1.0-proposed`, 4,787 bytes, SHA-256 `2d28b032442873672e6ea54fa3a5372f783b37ca8de5b9c53c92b21a6479b3ec`. Its Action/CommercialContext/`FOR_CONTEXT` model is a starting fixture, not an admitted production pack. It has node endpoints but does not yet establish the relationship producer, separate target-entity/parameter identity, evidence-bearing result or a passing real graph run. The prior handoff and attachment coordinates are recorded under [S16](SOURCE-INDEX.md#s16).

## CEG responsibilities

| Work package | Required outcome |
|---|---|
| AG-01 — Native representation and materialization | Stable action instance identity, explicit target/context binding and supported node/relationship writes. |
| AG-02 — Eligibility and context | Correct hard gates, terms, null/optional-path handling, wrong-context refusal, path multiplicity and tenant isolation. |
| AG-03 — Graph-sensitive evaluation | A related graph change alters ranking among eligible actions; unknown is not zero; numeric limits, abstention and deterministic top-N are correct. |
| AG-04 — Honest consumer evidence | Actual emitted identity, score/knownness meaning, required evidence/reasons, reproducibility, affected regression and combined-delivery proof. |

Start with one coherent AG-01–AG-03 experiment. A configuration-and-test result with no generic engine change is a valid success. Modify generic code only when a concrete failing witness demonstrates an in-scope necessity. The four work packages do not prescribe four PRs.

The synthetic utility is a bounded demonstration: incremental probability × value at stake − execution cost − expected downside, with a declared monotone score transform. It does not identify real causal uplift or a universal financial formula. Business value, horizon, units and costs remain supplied by their domain owners. Zero utility can tie explicit abstention under the fixture's stable tie rule; it must not be described as proven positive benefit.

## EIE and cross-owner dependencies

M3 can use fixed, admitted synthetic evidence. It need not wait for all of [M2](M2-ADAPTIVE-GRAPH-INTELLIGENCE.md). If its chosen witness relies on live EIE acquisition or return feedback, the necessary producer, native pair, transport and persistence proofs become named dependencies of that witness.

EIE's active egress is `packet_router.py` with side-effect coordination and durable graph intents; `graph_sync_client.py` is staged. A source-owned materializer must actually create the required relationships. The future RevOps consumer owns the action catalog, proposal semantics, policy, approval, decision snapshot and effect execution. [S05](SOURCE-INDEX.md#s05), [S06](SOURCE-INDEX.md#s06), [S14](SOURCE-INDEX.md#s14)

## Entry conditions

- Bind the exact current CEG source, native artifact bytes, required flags and isolated graph environment.
- Resolve supported candidate, target/context and relationship representations through the current native loader and sync owners.
- Define expected rankings independently of generated query output. Keep tenant, query, time and evidence assumptions explicit.
- Inspect the repository's actual validation/fixture infrastructure before selecting commands. The roadmap supplies acceptance expectations, not unverified shell recipes.

## Outcome: CEG-ACTION-GRAPH-REALIZATION closed 2026-12-03

Recorded by lane M2-L0 of [CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE](../campaigns/ceg-m2-adaptive-graph-intelligence-12-03-26/lanes/M2-L0/SPEC.md) as an administrative carryforward. No M3 test was re-run or re-asserted for this record. The evidence is the merged lane documents under [`docs/campaigns/ceg-action-graph-realization-12-02-26/lanes/`](../campaigns/ceg-action-graph-realization-12-02-26/lanes/).

| PR | Merge commit on `main` | Scope | Evidence |
|---|---|---|---|
| #649 | `2b80183ac20648ea318e9933a785626dfc91c65e` | AG-SLICE-1: native admission, sync-materialized action graph, real-Neo4j evaluation (A01–A16) | [AG-SLICE-1/EVIDENCE.md](../campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-SLICE-1/EVIDENCE.md), [GAPS.md](../campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-SLICE-1/GAPS.md) |
| #650 | `48ca09b7adddc8c406196b7fedbfba4f90c6f671` | CI-NIGHTLY-CEG: CEG nightly on `main` (make-v2 phases, Semgrep, Deep slot judge) | the nightly workflow merged in #650 |
| #651 | `03bc6bfbcf1ce93fe64c42da285c847976ebfcf0` | AG-04: A17–A22 witnesses, consumer map and gap register on a real Neo4j | [AG-04/EVIDENCE.md](../campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/EVIDENCE.md), [CONSUMER-MAP.md](../campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/CONSUMER-MAP.md), [GAPS.md](../campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/GAPS.md) |
| #652 | `84bd422d45d01b86fc92034ccacf92307a766346` | SYNTH-LP: synthneutral Station declares the two-writer row marker `line_provenance` | [SYNTH-LP/SPEC.md](../campaigns/ceg-action-graph-realization-12-02-26/lanes/SYNTH-LP/SPEC.md) |
| #653 | `e2f4513b8c2479d49c75818660755ae9ad889bfc` | AG-04R: GAP-1, GAP-2, GAP-3 and GAP-5 repaired behind default-off flags; DomainSpec schema 1.4.0 → 1.5.0 | [AG-04R/EVIDENCE.md](../campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04R/EVIDENCE.md) |

**Combined-revision receipt.** The campaign CTO's combined-revision integration receipt on `main` `e2f4513b8c2479d49c75818660755ae9ad889bfc` has verdict **pass**: static setup, `make validate` and `make check`, plus 337 targeted tests on a real Neo4j. The CTO holds the receipt; it is not a file in this repository. This record cites it and does not reproduce it.

**Not claimed.**

- **A18** (honest explanation) is demonstrated only with the four AG-04R flags on: `match_consumer_knownness_missing_evidence_enabled`, `match_consumer_evidence_refs_enabled`, `match_gate_exclusion_diagnostics_enabled` and `match_consumer_weighted_contribution_enabled`. All four default off. With the shipped defaults the AG-04 dispositions stand: GAP-1, GAP-2, GAP-3 and GAP-5 are present.
- **A20** is demonstrated at the handler only. The Gate leg was not exercised, so there is no real Gate-to-consumer evidence for it.
- **A21**'s Odoo leg is not covered. `tests/integration/test_match_handler.py::test_plasticos_source_identity_is_selectable_only_for_a_partner` needs the sibling Odoo checkout (an environment defect recorded in [AG-04/EVIDENCE.md](../campaigns/ceg-action-graph-realization-12-02-26/lanes/AG-04/EVIDENCE.md)); that leg is owned by the nightly deep plan merged in #650. Since 2026-12-31 (CEG-PUBLIC-TESTS) that test needs no other checkout and asserts CEG's own response; the consumer's side is proved in the consumer's repository.
- **GAP-4** (request correlation and evaluation coordinates) is not repaired. It is carried as a downstream consumer-contract obligation in [M4](M4-REVOPS-ENABLEMENT.md#downstream-consumer-contract-obligations-carried-from-m3).
- **No production activation.** No flag was turned on outside tests and nothing was deployed. The fixture is synthetic; no commercial, causal or calibrated claim follows from it.

## Exit evidence — original A01–A22 preserved

Every mandatory row must be demonstrated or supported by exact already-satisfied evidence. A justified inapplicability must preserve the accepted objective. An explicitly blocked mandatory CEG row prevents campaign completion; it is not a pass.

| ID | Required witness | Pass condition |
|---|---|---|
| A01 | Native configuration admission | Exact bytes pass the current complete native loader checks with required safety guards enabled; no ignored donor fields or bypass flags. YAML parsing alone is insufficient. |
| A02 | Action-instance separation | Two actions on one entity and the same action type on two entities remain independently identifiable and rankable. |
| A03 | Target/context identity | Every candidate binds to the intended target and context; materially different parameters cannot accidentally overwrite one instance. |
| A04 | Supported materialization | Actual supported sync creates required nodes and edges; replay does not duplicate candidates/relations. Missing endpoints and stale/update cases follow the declared native contract. |
| A05 | Tenant ownership | The pack identity, request tenant and graph database agree; another tenant's context/evidence cannot satisfy the request. |
| A06 | Terms gate | Required but unconfirmed/missing terms exclude the dependent offer; a no-terms action remains eligible when its other gates pass. |
| A07 | Gate dominance | An unavailable, suppressed or otherwise hard-failing candidate cannot regain rank through a high score or top-N behavior. |
| A08 | Wrong-context decoy | A high-value unrelated context cannot improve a requested-context candidate, even when another matching relation makes an EXISTS gate true. |
| A09 | Missing relationship | A missing required relationship fails; an optional relationship preserves unknowns and cannot bypass a material gate. |
| A10 | Multiple paths | Duplicate paths do not duplicate output or borrow inapplicable context. Document best-path selection versus any separately required evidence aggregation. |
| A11 | Graph sensitivity | Changing one declared related fact/relationship changes or reverses ranking among eligible candidates in the independently expected direction while their own scalar inputs stay fixed. Eligibility sensitivity alone does not close this row. |
| A12 | Known zero versus unknown | An observed zero remains known; a missing material utility operand is unknown and cannot pass a hard knownness constraint as a zero. |
| A13 | Invalid numeric inputs | Null/non-finite/out-of-domain inputs do not acquire a valid score by fallback or clamp; refusal/unknown behavior is explicit. |
| A14 | Abstention | With only negative-utility actions, explicit abstention is preferred. Zero-utility ties follow the declared deterministic policy and are not misrepresented as positive benefit. |
| A15 | Score semantics | Within the declared synthetic range, native score order matches utility order; raw dimension values, weighted contributions and probability interpretations are not conflated. |
| A16 | Stable top-N | Same frozen inputs produce the same distinct action IDs/order, including ties and different insertion/path order; eligibility and hard arbitration precede the cut. |
| A17 | Usable identity/result | A consumer resolves each returned row to the exact action, target and context using actual emitted data. Namespaced references are tested where the contract requires them. |
| A18 | Honest explanation | Score/knownness/missing-evidence data reflects its actual source. Required evidence refs and rejection reasons are demonstrated; otherwise this row remains blocked. Empty lists are not asserted as proof. |
| A19 | Evaluation reproducibility | Record spec hash/version, frozen graph/fixture identity, query, parameters, effective flags/weights, relevant time and source/prediction references. Rank reproduction succeeds without fresh inference. |
| A20 | Request/transport seam | Demonstrate what survives admission, lowering and result emission. Trace packet/correlation identity through any Gate leg actually tested; do not claim a real Gate proof from a mocked client. |
| A21 | Existing behavior | Affected native schemas, sync paths, entity-match directions, tenant boundaries and safety contracts retain their required behavior. Required current-head gates pass. |
| A22 | Combined delivery | The final combined revision, native pack, graph witnesses and consumer map satisfy the whole campaign; independently green intermediate PRs are insufficient. |

Evidence must bind the final combined revision, native pack/input digests, real graph observations, effective configuration and exact consumer result. Compiler strings, mocks or a successful test command prove only their demonstrated scope. In particular, a recording Gate double is not real Gate-to-consumer evidence.

## Failure witnesses

The minimum discriminating cases include a high-value wrong-context decoy, two distinct actions sharing an entity, the same action type on two entities, an optional relationship with missing data, a known zero, a duplicate path, negative utility versus abstention, and a relationship-driven rank reversal with candidate scalar fields held fixed. These directly test whether the native mechanism realizes the accepted meaning.

Required evidence/rejection reasons must be present in actual output. Empty evidence lists and unseen excluded candidates cannot be reported as a complete explanation. Frozen input replay must not call fresh inference or substitute current weights/specs.

## Boundaries and unresolved decisions

The campaign excludes full RevOps/Mack implementation, outbound communication, CRM/Odoo adapters, production deployment, economic policy inside CEG, new tensor infrastructure, cross-tenant priors and general autonomous ontology discovery. Existing Quantum Match remains scoring-first and domain-neutral. [S12](SOURCE-INDEX.md#s12)

The full real consumer, dataset, baseline and outcome thresholds belong to [M4](M4-REVOPS-ENABLEMENT.md). Cross-domain/fleet expansion belongs to M5/M6. Their future requirements do not silently modify the 22 rows above. A necessary out-of-scope contract change is a named dependency or separate architecture decision, not permission to widen this campaign.

## Next useful proof

The closed campaign recorded under [Outcome](#outcome-ceg-action-graph-realization-closed-2026-12-03) carried out the proof below. The open item left from it is GAP-4, at its consumer-contract owner. Original wording:

Demonstrate native admission → supported nodes and edges → isolated real graph evaluation → correct rank change for one contextual action case. Record a minimal source-bound gap only where the witness fails. Then close consumer trace and combined regression evidence under AG-04.
