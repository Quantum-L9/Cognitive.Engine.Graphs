<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, handoff]
owner: engine-team
status: active
/L9_META -->

# CEG-DOMAIN-NEUTRAL-DOGFOOD: handoff (2026-12-05, 14:45 UTC)

**State:** CEG main is at `d5493ec`. The proof is complete with a negative result. The campaign waits on operator decision **D19**. Every coding agent is idle. The only open campaign PR is #703, which is **parked**.

A next CTO adopts the existing pool (see [§7](#7-adopting-this-campaign)) and starts nothing until D19 is answered.

## 1. Outcome

| Step | Record | Result |
|---|---|---|
| S1: L9 reference pack | #670 | `l9-org` pack admitted, zero `engine/` diff |
| S2: frozen snapshot | #669, #671, [lanes/S2](lanes/S2/) | content read-back matched the manifest |
| S3: graph evaluation | #672, [lanes/S3/RESULT.md](lanes/S3/RESULT.md) | merged with witness W1(b) recorded NOT MET (D9 = A) |
| S4: first measurement | #674, [lanes/VERIFY/S4-RESULT.md](lanes/VERIFY/S4-RESULT.md) | no demonstrated leverage |
| S4-R: re-measurement after repairs R1–R4 (D18 = A) | #683 (prereg), #695 (result), [lanes/VERIFY/S4R-RESULT.md](lanes/VERIFY/S4R-RESULT.md) | **no demonstrated leverage; H-R refuted**. 14-question medians i 0.927, ii 0.984, iii 0.927, iv 0.940. Tokens iii/i were 0.98× against the ≤ 0.70× required. M1–M3 hold. |

**Consequences.** By S4R-PREREG §5, this was the last measurement on question set Q. Track C and Track E stay stopped for L9, and S5 is not admitted.

## 2. What shipped (domain-general CEG capability)

Every behavior change is behind a flag, and each flag is listed in `docs/FEATURE_GATES.md`.

- **Match intelligence.** All default off; how to turn them on is in [`docs/runbooks/match-intelligence-profile.md`](../../runbooks/match-intelligence-profile.md) ("Activation plan").

  | Area | PRs |
  |---|---|
  | Evaluation coordinates | #684 |
  | Knownness coverage and abstention | #687 |
  | Edge evidence refs | #686, #690, #692 |
  | Explanation catalog | #693, #694 |
  | Gate-exclusion diagnostics and blocking nodes | #685, #715 |
  | Outcome binding | #700 |
  | Unattached-outcome signal | #705 |
  | Contract envelope | #704, #707 |
  | Subgraph read (not deployed) | #706 |

  - **Benchmark:** [`docs/benchmarks/match-intelligence-2026-12-05.md`](../../benchmarks/match-intelligence-2026-12-05.md).
  - **Set 1** (seven additive flags) is ready now.
  - **Set 2** is conditional:
    - dimension evidence edges;
    - abstention, which changes ranking;
    - relationship withdrawal;
    - diagnostics, per tenant after a pass-ratio check.
  - **Subgraph read** is held until it is deployed.
- **Relationship-evidence withdrawal contract v1, CEG side.**
  - Writers: #666, merged as `2760b2f` after EIE #548, with joint acceptance recorded under D17 = B.
  - Readers that skip withdrawn edges: #712, #713.
  - Activation: #716, #720.
  - Order: CEG flags first, then EIE.
- **Spec supply chain (#400).**
  - WS-A is done: A4–A7 already on main, A8 in #718. A1–A3 are protected Docker/compose items owned by the operator.
  - WS-B is done: the schema version ledger in #711 and #714.
  - F4 is done: served revision in #484, `schema_version` in #719.
- **Hygiene (#642 nightly scan).**
  - Four new broad excepts narrowed, behind a dated `FEATURE_GATES.md` note, because the ratchet makes a flag impossible: #726.
  - `tools/` and `chassis/` excepts narrowed, and the ggshield image allowlisted: #722.
  - Engine excepts narrowed: #724.
  - Every remaining `except Exception` in `engine/` and `chassis/` carries a `# broad-except retained (#642)` marker and a row in [`docs/contracts/BROAD_EXCEPT_BOUNDARIES.md`](../../contracts/BROAD_EXCEPT_BOUNDARIES.md): #727–#729, #732–#734. The one exception is `engine/graph/circuit_breaker.py:255` (see §5).
  - Owner-only tool outputs and no dev secret literals: #723.
  - Secrets-scan classifier: #725.
  - Auth logs never carry token text: #730.
  - Contract-example placeholders: #731.
- **Closed as completed on 2026-12-05,** each with an evidence comment at `d5493ec`: #462, #503, #504, #513, #536, #537, #550, #624. #624 was fixed by #631, which orders deliveries per obligation across processes.

The full list of merged PRs for the campaign is #660–#734, except #703.

## 3. Decision ledger

The live ledger is `.l9/cto-mode/decisions.json` in the CTO workspace. It is **not committed**; this table is its durable copy.

| ID | Question | Answer |
|---|---|---|
| D1 | Admit the successor (merge #667) | A: admitted |
| D2 | Independent verifier | A: dedicated VERIFY agent, read-only on S1/S2 |
| D3 | Record the M2B evidence-integrity lanes (#664, #665) | A: fold into this campaign |
| D4 | World-model ownership (Topology ADR-0041/0021) | A: CEG keeps current-state facts and their lifecycle; Memory keeps decisions and lessons; routed to the owners |
| D5 | GAP-4 coordinates lane in parallel with S1 | B: after S4 |
| D6 | Pool model | A: same model as the CTO |
| D7 | #666 merge timing | A: hold merge-ready, merge after S4 |
| D8 | EIE D19 claim in #666 | B: not ruled; claim removed |
| D9 | S3 witness W1(b) not met | A: merge S3 with W1 recorded NOT MET |
| D10 | EIE D16 joint conflict carrier | B: never ruled; claim removed |
| D11 | EIE D15 joint retraction contract | A: ruled |
| D12 | EIE D17 | B: never ruled |
| D13C | EIE D18 | B: never ruled |
| D14 | Accept SCE work order #94 | A: yes, after S4 |
| D15 | SCE D-1: CEG canonical product id and version family | **Open.** Compiler work was handed to the SCE CTO; it belongs to that owner. |
| D16 | SCE D-3: `final_conformance_required: true` | **Open.** Same owner as D15. |
| D17 | Who records EIE's joint acceptance of withdrawal contract v1 | B: an EIE owner named by the operator (the EIE CTO) |
| D18 | Admit S4-R | A: admitted as pre-registered |
| D19 | What CEG capacity does after S4-R's negative result | **Open.** See below. |

**D19 options.**
- **A (CTO recommendation):** close the campaign on the negative result, and redirect the pool to domain-general CEG work.
- **B:** a new pre-registered L9 hypothesis.
- **C:** pause.

## 4. Open: CEG-only work, ready if D19 = A

About half a day for 2–3 agents:

1. **A combined activation-profile proof.**
   - Set 1 and Set 2 flags on together, against real Neo4j.
   - Each flag is tested alone today, but no test runs them together.
2. **A health signal for the obligation recovery loop.**
   - Since #726, a programming error stops it with an ERROR log ("recovery loop stopped").
   - No health or readiness detail reports that today.
3. **`circuit_breaker.py:255`.** Decide whether exceptions that do not come from Neo4j are recorded as neutral (they neither trip the breaker nor hold a HALF_OPEN slot). This can sit behind a default-off flag, because the site is not ratchet-blocked.

## 5. Open: needs an owner or the operator (not CEG lanes)

| Item | Owner |
|---|---|
| Turn on activation Set 1, then Set 2 per tenant (env vars and a restart, per the runbook) | Operator (deploy) |
| Expose `subgraph` (`L9_ALLOWED_ACTIONS` plus Gate advertisement, and a grant per tenant) | Operator, Gate |
| Neo4j Enterprise 5.7+ for relationship-evidence sync; Gate ed25519 key ids; two-writer go-live (M16); remote score per tenant | Operator (see `.claude/rules/system-state.md` "Pending Operator Actions") |
| #400 remainder: D2/D3/D6, E1–E3, D-4 (`engine/intake/`), receipt mode, compiler/EIE/Gate parts | Operator, SCE, EIE, Gate |
| #440 release eval thresholds | Engine-team owner (baselines are measured: run 47493435435) |
| #441 tracing, and the SLO targets | Org telemetry node, SRE owner |
| #642 workflow findings: `missing-workflow-permissions`, `unpinned-tag`, the DSN literal in `deep-plan.yml` | CI owner |
| Whether the nightly ratchet now passes | **Unknown** until the next Core nightly after `d5493ec` |
| Three GitGuardian incidents | Security owner (raised by VERIFY, 2026-12-05) |
| KGE and HopRAG | Parked by operator decision (2026-11-14) |

**#703 (S5-OUT, `lane/s5-out`, `29ef8d8`) is parked and must not be merged.**
- **Why parked:** S5 was never admitted.
- **When it closes:** after D19 is answered.
- **Findings recorded against it:** `l9-org-s5` has no `match:read` grant, and `_untenanted` has an `assert` side effect.

## 6. How the campaign ran

- **Merge rule:**
  - AUDIT PASS, required "Analyze (central Core)" green, and `mergeable_state` neither `blocked` nor `behind`, all at the same head.
  - Merges go only through `stack_safe_merge.py --run`.
  - A stacked PR merges bottom-up, with a merge commit.
- **Ask-First approvals the CTO gave, by scope:**
  - `boot.py` markers only (#733).
  - outcome-feedback contract-example literals (#731).
  - admin `get_domain` / `list_domains` `schema_version` (#719).
  - `GraphDriver.query_failures()` (#726).
- **Broad-except ruling (c):** narrow a site only when a test proves its behavior is byte-identical. Otherwise keep the catch, add the marker, and add a ledger row. A flag whose off position still catches everything was rejected, because it hides the finding without changing behavior.
- **Lessons:**
  - Two lanes appending to one file (`BROAD_EXCEPT_BOUNDARIES.md`) collided twice. Give each lane its own file, or sequence the lanes.
  - Check every agent's `need_input` status at every check-in. A question unanswered for 20 minutes or more stalled a lane four times.
  - Coding-agent sessions can be refused `PR_OVERLAP=ignore` and issue closing by permission policy. Route around it by sequencing work, never by a workaround.

## 7. Adopting this campaign

- **Pool.** Reuse it; do not relaunch. Each agent reports only in its own transcript.

  | Role | Session |
  |---|---|
  | Builder | `session_017xwbxxxXmmWyHkZNZTD1TV` |
  | ADOPT | `session_017xwbxxp71HM25Xa1fWmYv6` |
  | GAP-4 | `session_017xwbxwuernjfdNBjJ8WWoJ` |
  | AUDIT | `session_017xwbxuVdRbRv8s7xga1WSd` |
  | VERIFY (independent; authors no repairs) | `session_017xwbxvcPzbbMoNdQ2rStQB` |

- **Other CTOs.**

  | CTO | Session | Note |
  |---|---|---|
  | EIE | `session_017xwbxytQWLeJ4JTAqPtu8n` | |
  | Meta+Topology | `session_017xwbxwmVDcGKExN7pZXGzK` | CEG pins stay at topology `1adca2d` and meta `540e13f` |
  | SCE | `session_017xwbxwpLNTFf6chDHG7LEV` | Owns the compiler work order, D15 and D16 |

- **State to adopt:**
  - `.l9/cto-mode/campaign.json` and `decisions.json` in the CTO workspace: `cto_claims.py adopt`, then `cto_campaign.py decide pending`.
  - This file.
  - [START_HERE.md](START_HERE.md) for the original plan.
- **Memory writes stay OFF** for this campaign.
