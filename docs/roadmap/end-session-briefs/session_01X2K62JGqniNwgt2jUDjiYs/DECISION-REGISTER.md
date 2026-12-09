<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [roadmap, end-session-brief, eie-ceg-conv, decision-register]
owner: engine-team
status: active
/L9_META -->

# EIE × CEG decision register (2026-12-08)

> Corrections of 2026-12-09 (CEG main `19423dc`, EIE main `2238de1`, read from GitHub). Statements that `main` has since made false carry an inline **Update 2026-12-09** note; the original 2026-12-08 text is kept beside it.

Every unresolved item is in exactly one of sections A–D. Sources: GitHub REST reads at live heads on 2026-12-08
(EIE main `3763140`, CEG main `d5493ec`), EIE `docs/campaigns/eie-domain-neutral-dogfood-12-04-26/DECISIONS.md` and
`SUCCESSOR-ACQUISITION-COMPILATION.md` (#564), CEG #735 `HANDOFF.md`, EIE #535 `BLOCKERS.md`, and the master
CTO's EIE-CEG-CONV brief. An item whose detail was not re-read this session is marked *not re-verified*.

## A. Settled by existing architecture (do not ask the operator)

| Item | Settled by | Owner who applies it |
|---|---|---|
| D19 | Operator decision 2026-12-08: D19 = A (`D19-CLOSURE.md`) | CEG + EIE CTO successors |
| EIE and CEG are the last dogfooded repositories; no further domain-neutral dogfooding campaign elsewhere | Operator decision 2026-12-08, verbatim: "https://github.com/Quantum-L9/Enrichment.Inference.Engine and https://github.com/Quantum-L9/Cognitive.Engine.Graphs are last ones to get dog fooded based on the results. Note that" | master CTO and every CTO successor |
| #703 (S5) disposition | D19 = A: S5 is not admitted and the experiment is closed | CEG CTO successor (close it with its findings). **Update 2026-12-09:** closed unmerged 2026-12-08T22:15:54Z. |
| Q-CEG2D: whether CEG adopts the two-native-derivatives direction | Brief direction, 2026-12-08: one authoritative SemanticSpec yields a native CEG DomainSpec and a native EIE cartridge, each engine keeps its own contract and validator, and both carry common source identity and provenance. Also EIE SUCCESSOR §7/§9. CEG adopts it; #400 F3 is re-scoped to it. | CEG CTO successor |
| Q-COMPILER: compiler capacity for the six SUCCESSOR §9 items | Authority separation: the Semantic Compiler owns deterministic semantic lowering, and compiler gaps route to CTO-COMPILER; no local semantic authority | CTO-COMPILER (via master) |
| #400 WS-C (compiler work) | Same authority separation | CTO-COMPILER |
| Who declares tenant domain meaning (first half of Q-D1D2) | Architecture rule: domain-specific meaning lives in domain specs and source systems, never hardcoded in an engine. The tenant or domain owner declares the SemanticSpec. | domain owner, compiled by CTO-COMPILER |
| #280 E1–E7 | SUCCESSOR §7: E1–E3 are valid SemanticSpec drafts; E4–E7 are re-scoped to the cartridge derivative | EIE CTO successor |
| Withdrawal deploy order | #548 contract: CEG flags first, then `L9_RELATIONSHIP_WITHDRAWAL_ENABLED` | release owner when activating |
| The negative S4-R result | D19 = A: preserved, with no scoring change or weakened acceptance | all |

## B. Implementation defects (remediation obligations)

| # | Priority | Defect | Evidence | Owner |
|---|---|---|---|---|
| B1 | **P0** | CEG main full-suite regression: `tests/integration/action_graph/test_consumer_contract_real_graph.py:450` `test_a20` asserts the pre-#707 contract (`entity_ref` required). Main's Deep plan has been red for 3 days (12-06/07/08 @ `d5493ec`). PR CI runs only `-m unit`, so PRs do not see it. | Deep plan: 1 failed, 8394 passed; #707 `b0295b9` | CEG CTO successor (handoff lane 2). **Update 2026-12-09:** fixed by #749 (`7f43cd0`); Deep plan not yet re-run at a later head. |
| B2 | **P0** | EIE #566 RV-5 rejects a faithful withdrawal: 2 failing tests (`test_audit_the_fake_rail_passes_every_verdict_on_consistent_evidence`, `test_audit_rv5_passes_when_only_the_version_advanced`). Branch `agent/eie/n19-retraction-rail` @ `e42c50b69c`; merge main first. | #566 Test Suite: 2 failed / 5682 passed | EIE CTO successor (handoff lane 1). **Update 2026-12-09:** fixed by EIE #570 (`e1af76a`). |
| B3 | P1 | The legacy `engine/gates/types/all_gates.py:290` `ExclusionGate` ignores withdrawal; its reachability is unknown, and no guard covers new withdrawn-edge readers | CEG recon | CEG CTO successor (lane 3). **Update 2026-12-09:** #745 adds the guard and records `ExclusionGate` as unreachable at runtime. |
| B4 | P1 | A stopped obligation recovery loop is invisible: `handle_health` / `chassis/health.py` never read `inference_recovery_task` | `engine/feedback/obligation_recovery.py:236-262` | CEG CTO successor (lane 4). **Update 2026-12-09:** #742 and #748 merged. |
| B5 | P1 | The combined activation profile omits the envelope flag and the withdrawal pair; the conflicting-evidence flag is absent from the profile runbook and witness | `tests/integration/test_match_intelligence_profile.py:52-64` | CEG CTO successor (lane 5). **Update 2026-12-09:** #743 merged; the witness `tests/integration/test_match_intelligence_profile.py` now sets `match_consumer_conflicting_evidence_enabled` (absent before #743), and `docs/runbooks/match-intelligence-profile.md` describes it. |
| B6 | P2 | `circuit_breaker.py:255` broad catch lacks a #642 marker and ledger row | `BROAD_EXCEPT_BOUNDARIES.md` | CEG CTO successor (lane 7). **Update 2026-12-09:** #747 merged. |
| B7 | P2 | EIE broad excepts (D26 / Q-SECTRIAGE): `tools/audit_engine.py:288`, `chassis/middleware.py:32`, and the D26-named `perplexity_client.py:36` (ambiguous between `app/services/` and `odoo_modules/…`) | EIE recon | EIE CTO successor; the perplexity path must be disambiguated first. **Update 2026-12-09:** EIE #572 changed `tools/audit_engine.py` and `chassis/middleware.py`; `perplexity_client.py` was not touched. |
| B8 | P2 | EIE #567 / #568 dependabot red: their base is older than #569 (stale test path) | Test Suite: `file or directory not found: tests/integration/test_consensus_enrichment.py` | dependabot rebase, triggered by the repo owner |
| B9 | P2 | EIE #488 red on CodeQL only; the alert is unreadable (see D3). A weak-hash rule on `hashlib.sha256(key)` at `app/core/auth.py:65` is suspected but unverified. | #488 @ `948dbcc9ed` | EIE CTO successor once the alert is readable. A change to the stored hash format needs owner sign-off. |
| B10 | P2 | EIE IV row 1 proof gap: no Gate-rail receipt for `enrich` / `enrich-and-sync` after #532 | #535 IV | EIE CTO successor, after B2 (same file) and OD-9 |

## C. Genuine unresolved architectural decisions

| # | Question | Options | Recommendation | Evidence | Decision owner |
|---|---|---|---|---|---|
| C1 | **Q-R1VOCAB**: who owns the repo→repo dependency vocabulary (declared, implemented and witness relations) for the first positive L9 inference? | (a) declared in the authoritative SemanticSpec and compiled into both derivatives; (b) an EIE-local cartridge vocabulary; (c) a CEG DomainSpec vocabulary | (a): it avoids local semantic authority | EIE `DECISIONS.md`; SUCCESSOR §6 | operator, with CTO-COMPILER as vocabulary implementer |
| C2 | **Q-CRITERIA**: the R1 compatibility criteria | (a) declared in the domain spec as rule data; (b) engine-coded | (a): no domain meaning hardcoded in an engine | SUCCESSOR §6 | operator / domain owner |
| C3 | **Q-D1D2** (second half): how the tenant SemanticSpec derivative is delivered | (a) a Gate action; (b) a mounted volume | (a): Gate is the external transport | EIE `DECISIONS.md` | operator / architecture owner |
| C4 | **Q-SECTRIAGE**: whether to assign a builder to the 14 gitleaks alerts (the broad excepts are already B7) | (a) assign after the security owner triages; (b) defer | (a) | EIE `DECISIONS.md`; alerts unreadable (403) | security owner / operator |
| C5 | **OD-8**: E6 prerequisites (E6 and E7 unadmitted) | admit / amend / defer | Defer until C1–C2 are settled | EIE #535 | operator |
| C6 | **OD-9**: whether to admit, amend or close #535 (the III–IV pack) | admit / amend / close | Amend to D19 = A and to the current state, then admit as reference only | #535 `3529aac9cc` | operator |
| C7 | **OD-10**: whether to retire IV rows 22, 26, 27 and 28, and the delivery semantics for row 9 | retire / keep; row 9 options per #535 | Retire after an import inventory proves them unused | #535 IV; rows 23–25 already DONE. **Update 2026-12-09:** the import inventory landed as EIE #574 (`docs/evidence/iv-e-import-inventory.md`); the decision is still the operator's. | operator |
| C8 | **#400 D-4**: whether to retire `engine/intake/`, which nothing reaches and which emits YAML the loader cannot load | retire / keep labelled | Retire after an evidence-only unreachability guard (lane 8) lands. **Update 2026-12-09:** the guard landed as #744; the decision is still the operator's. | CEG recon | operator |
| C9 | **#400 E1–E3, D2, D3, D6**: the open DomainSpec supply-chain items (*not re-verified this session*) | as listed in #400 | Review against the two-derivatives direction (A) before deciding | CEG #400 | operator / CEG architecture owner |
| C10 | **Breaker semantics**: should Python programming errors count as Neo4j breaker failures (process-wide, across tenants)? | (a) keep current behaviour; (b) neutral for non-Neo4j, non-OSError errors, behind a flag | Decide on evidence from the characterization test (lane 6). **Update 2026-12-09:** #741 landed: a `TypeError` counts as a breaker failure and repeated ones open the shared breaker for a second tenant. | `engine/graph/driver.py:54-73`, `circuit_breaker.py:255` | CEG engine owner |
| C11 | **#440 release-evaluation thresholds** | baseline-derived / fixed targets | Derive them from baseline run 47493435435, then ratchet | `tools/release_eval.py`; xfails in `tests/contracts/test_known_gaps.py:61-66` | engine-team owner |
| C12 | **P-11 / P-12** (CEG answers that gate EIE G3/UP-9, the PlasticOS-mapped observed-association proof) | per #535 `BLOCKERS.md` (*not re-verified*) | The CEG successor answers from current main | #535 `BLOCKERS.md` | CEG CTO successor / CEG architecture owner |
| C13 | **#280 E8–E9**: whether to admit the retirement of divergent spec paths | admit / defer | Admit after C3 is settled | #280; no admission record found | operator |
| C14 | **D15 / D16** (SCE D-1 / D-3): CEG's canonical product id and version family; whether to set `final_conformance_required: true` | per SCE | none (SCE-owned) | #735 ledger | SCE CTO (CTO-COMPILER) |
| C15 | **P-1 … P-13** production blockers (*not re-verified*) | per #535 `BLOCKERS.md` | Owners are already recorded there | #535 | the owners named in #535 |

## D. External infrastructure and deployment dependencies

| # | Dependency | Owner |
|---|---|---|
| D1 | The CEG `codeql-actions` alert count went from 11 to 12 (#642 ratchet, 12-05 → 12-08); `Analyze (central Core)` is red on #736, #737 and #738 | CI owner |
| D2 | PR CI is blind to `tests/integration` (only `-m unit`), which let B1 through | CI owner |
| D3 | The code-scanning and secret-scanning alert APIs return 403 to this surface (#488 CodeQL, 14 EIE gitleaks alerts, 3 GitGuardian incidents) | security owner / GitHub admin |
| D4 | Deploy flag order: CEG withdrawal flags before EIE `L9_RELATIONSHIP_WITHDRAWAL_ENABLED`; no production activation under the halt | release owner |
| D5 | #441 SLOs and tracing | SRE / org telemetry owner |
| D6 | PEC host capacity: on 4 vCPU / 15 GB, `HOST_RESOURCE_FLOOR` holds the effective ceiling at about 4–5 containers, not 8 | CG-CTO / infrastructure |
| D7 | `pec_fill.compute` counts a lane that continues an open PR as overlapping that PR, so continuity-transfer lanes are never READY | CG-CTO (Cursor-Governance) |
| D8 | The `pec-container` `python_packages` schema refuses PEP 508 markers and git URLs (stripped markers installed `pywin32`; Gate_SDK needs a requirements-file route); `WORKERS=<n>` is refused | CG-CTO |
| D9 | An `/lcto-pec` sub-CTO cannot launch its auditor (`LCTO_PEC_SUB_CTO_LAUNCHES_NO_SESSION`). It cannot write `docs/campaigns/` without a committed `cto-grants.json`. It cannot run `git remote set-url`, `checkout` or `switch`. | CG-CTO / master |
| D10 | EIE's private dependency `constellation-node-sdk` (Quantum-L9/Gate_SDK) needs GitHub read access (`SDK_TOKEN` in CI) | CI owner |
| D12 | SonarCloud org line quota: 50k plan, ~190k–278k lines in use (master's figures, not re-verified). Routed once to the shared CI owner as Quantum-L9/l9-ci-core#472. Repositories do not change their own scanning config. | shared CI owner (l9-ci-core) |
| D11 | The EIE contracts suite needs `L9_CEG_NATIVE_REPO` / `L9_CEG_NATIVE_PYTHON` at the CEG SHA pinned in `tests/contracts/ceg_revision.py` | EIE CTO successor / CI owner |
