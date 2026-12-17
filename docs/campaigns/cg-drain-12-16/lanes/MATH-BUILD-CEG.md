<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, lane, joint-selection]
owner: engine-team
status: active
/L9_META -->

# MATH-BUILD-CEG lane brief (verbatim, as relayed by MATH-CTO in CTO ASSIGN MATH-BUILD-CEG)

Brief-Kind: builder

## LANE
MATH-BUILD-CEG is the optional SciPy MILP joint-selection provider in Quantum-L9/Cognitive.Engine.Graphs. Campaign cg-drain-12-16, mandate MATH-BUILD. Your CTO is MATH-CTO, session_0144YsS2roWXhmsZfoXx43Eu.

### Authority
The Founder typed in the master CTO's session (session_0144YsS2LFjbsxeV43XGghwv) at 2026-12-17 1:15 PM EST: "Revisit scipy development here authorized. I wanna build it out and use numpy and scipy". This authorizes development. It does not make SciPy a production default.

Lane repository: Quantum-L9/Cognitive.Engine.Graphs. Attach it with push. CEG merges belong to the master CTO, on green.

### Coordination (hard)
- CEG NUMPY (session_0144YsS36Y14cAv6sHh2gBsD) owns #776, #773 and #774, and they merge first. Never edit their branches.
- Base on fetched origin/main. CEG main moved to c2093da0 at 18:06Z; check whether #773 (898141fa) and #774 (49050e1e) are now ancestors.
  - If #774 is not merged and you need its kernels (KS, Pareto, batched NDCG), you may stack on #774's head 49050e1e with L9_TASK_BASE_AUTHORIZED stated. Otherwise base on main.
- Reuse those NumPy kernels. Never duplicate them.
- Leave KGE parked (CEG-KGE-PARK). Do not touch engine/kge/compound_e3d.py or its latent scipy import.
- Never edit generated files.
- Read the open dependency PRs (#768, #738) before you touch uv.lock. Regenerate the lock only through the repo's normal process (uv lock). Never hand-edit it.
- Read CEG AGENTS.md and follow it.

### Prior evidence
The offline harness already qualified in CG #2194 (docs/campaigns/cg-drain-12-16/evidence/MATH-QS/, head 17f0caf). It covers the model, validation, the independent checker, the status mapping (including SciPy 1.18.1's status-2/model-error and status-4/node-limit quirks), the known-only policy, ties and the conditional frontier. Port its semantics; do not re-derive them.

### Work, as two sequential PRs in this lane

**PR-1: provider, solver and fallback.**
1. Add a declared optional extra in pyproject.toml (for example `[project.optional-dependencies] solver = ["scipy>=…"]`), locked through uv. The core install must not import scipy, and no module-level scipy import may exist outside the provider.
2. Add an optional-provider seam, with joint selection off by default. It runs only when explicitly requested or configured, through a settings flag defaulting to False, following engine/config/settings.py conventions.
3. Leave the request and response contracts and public schemas unchanged. Joint-selection output and its diagnostics go to an additive side channel that the existing contract already permits, or to logs or receipts. If no such channel exists, write a CTO-QUESTION before changing any schema.
4. The MILP joint selection must:
   - use binary x and y;
   - include all three conjunction inequalities;
   - validate input before solving;
   - verify the result with an independent checker;
   - never coerce a failure to an empty success.
5. Fall back deterministically to the current default method when:
   - SciPy is absent;
   - the solve times out;
   - the problem is infeasible;
   - the solver errors;
   - the checker rejects the result.

   Each fallback records a machine-readable reason (for example `scipy_absent`, `time_limit`, `infeasible`, `solver_error`, `checker_rejected`).
6. Tests must cover:
   - default behaviour byte-identical with the flag off;
   - the core suite passing without scipy installed (simulate absence);
   - every fallback reason;
   - checker agreement;
   - the pack-04 adversarial cases.

**PR-2: witness and benchmarks**, stacked on PR-1 or on main after PR-1 merges.
1. Run a real consumer witness inside CEG: a match request through the handler path, with the provider enabled, against the default on identical inputs. Use the existing test fixtures or a sanitized fixture. Record selected IDs, objective, resource use, latency and the decision delta.
2. Write hard and adversarial benchmark instances, not just easy synthetic ones:
   - dense interactions;
   - tight multi-budget knapsacks;
   - many near-ties;
   - negative-interaction traps;
   - prerequisite chains;
   - instances that do not solve at the root node.
3. Report MILP against the default honestly, including losses on latency, timeouts and fallbacks. Keep measured and modeled numbers separate.

### Limits
- One bounded change per PR. Stay at or under about 400 changed lines of non-generated code per PR where practical.
- Do not change default ranking, Cypher retrieval, fallbacks of the default path, or public schemas.

## SPEC
Spec file: docs/campaigns/cg-drain-12-16/lanes/MATH-BUILD-CEG.md, which is this brief. Include it in PR-1 under the repo's docs path when CEG has one; otherwise reference it in the PR body.
- scipy appears only as an optional extra in pyproject.toml, with uv.lock regenerated by uv, and no scipy import is reachable from the default code path. A test imports the engine with scipy made unimportable and passes.
- With the joint-selection flag off (the default), match output is byte-identical to main on the existing fixtures. Tested.
- With the flag on, MILP joint selection returns a checker-verified selection. The fallbacks `scipy_absent`, `time_limit`, `infeasible`, `solver_error` and `checker_rejected` each have a test, and each returns the default method's result plus a recorded reason.
- The pack-04 adversarial cases pass: complement B+C=25, negative-interaction A+C=16, prerequisite C wins with forced-A infeasible, ties both preserved, all-negative gives the empty set, and the unknown-X boundaries.
- No duplication of the NumPy kernels from #773/#774; they are reused by import.
- A consumer witness test runs a match request with the provider enabled and the default on identical inputs, and records selected IDs, objective, latency and delta.
- The adversarial benchmark set includes at least one instance not solved at the root node, plus a results table showing MILP against the default, including every loss.
- CI green on each PR head, with every check fixed at its root cause (FIX-FIRST).

## PUBLISH
For each PR: commit, run l4_local.py authorize-release, then PR_REMEDIATE=1 make pr. Subscribe to the PR and own it to green. Write CTO-STATUS: ready-to-merge <pr> <head> for each. Never merge.

## MEMORY
At start, try memory_hydrate with namespaces quantum-l9 and cursor-governance and task "cg-drain-12-16 MATH-BUILD CEG optional scipy provider". If it is absent or errors, write memory UNKNOWN.
