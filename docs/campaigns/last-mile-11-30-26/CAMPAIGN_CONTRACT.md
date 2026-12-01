<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, campaign-pack, contract]
owner: engine-team
status: active
/L9_META -->

# Campaign contract (CEG part)

**Objective:** close the six architectural known gaps held as strict expected failures in `tests/contracts/test_known_gaps.py`, each by native proof (CI receipt + real tests) or report it blocked on one named input; plus the CEG half of slice L5 (two writers on buyer lines) and master-approved remediations (A8 P22, F08, init_schema at boot, setup defect, deep-plan pin).

**Baseline:** CEG main d10d88b (2026-11-30). Gate main c5664f0 / PR #38 head 4fe3fdb7 (Gate scope ended at #38 merge 1de18c4b).

**Non-goals:** no deployment, production or C1 access, no secrets; never close a gap by editing the xfail list, a contract flag or a register alone; no Gate_SDK work; no cross-repo writes outside the campaign set; RevOps action graph (next campaign).

**Constraints:** L9 laws — TransportPacket only on the wire, Gate the only routing authority, engine imports no FastAPI, feature flags gate behaviour change, make check / make test green; a failing test is evidence (repair, never skip/weaken); Unknown is never PASS; AGENTS.md Ask-First items (schema.py, boot.py, handler signatures, new handlers) need explicit approval.

**Done criteria:** each of the six gaps closed with a CI receipt and real tests on CEG main, or reported blocked with the one named input; no strict xfail removed without proof; every PR ready-to-merge with proof on a head containing then-current main; merges only by the master (this session's permission check refuses merges by design).

**Gap status:**

- feedback/convergence-loop CLOSED (#594).
- auth/rbac-policy CLOSED (#621, merged 796af807).
- observability/otel-traces OPEN — blocked on the org telemetry node (span emission); CEG trace continuity done (#597).
- eval/eval-pipeline, eval/benchmarks OPEN — blocked on owner threshold sign-off after the first measured nightly deep-plan run (runners merged #595/#596; deep-plan wiring lane L-EVAL-CI specified in lanes/l-eval-ci.md, not yet dispatched).
- observability/slo-definitions OPEN — blocked on the org telemetry node + staging measurements.
