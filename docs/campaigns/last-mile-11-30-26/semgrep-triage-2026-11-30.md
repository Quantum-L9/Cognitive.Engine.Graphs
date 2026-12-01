<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, semgrep, triage]
owner: engine-team
status: active
/L9_META -->

# Semgrep triage (2026-11-30, read-only, decision D13): 91 pre-existing central findings on CEG main d10d88b

**Verdict: 91 of 91 = (b) test-fixture false positive. 0 real defects, 0 ignore-file gaps. The fix is Core-side, not CEG-side.**

## Source and reproduction

Source: not CEG's own CI semgrep (`ci-quality.yml:86`, `semgrep scan --config .semgrep/`, semgrep 1.186.0 → 0 findings on d10d88b), and not the governance gate's `run_pr_security.sh` semgrep (p/secrets + `.semgrep/l9-pr.yml`, changed files only). It is the ci-parity lane **`semgrep-l9`** = Core's SDK gate `l9-ci semgrep run --required` + `gate evaluate` on the whole tree, Core actions @20261b6. Reproduced with `ops/ci_parity/run.py --gate HEAD --base HEAD~1 --lanes semgrep-l9` on CEG d10d88b → `preexisting=91 blocking=0` ("91 of them would block if new").

Why not an ignore-file gap: CEG's `.semgrepignore` already restates Semgrep's default list incl. `tests/`. The central required run bypasses it by design — SDK `l9_ci/rulesets/semgrep/scan-scope.yaml` v1.1.0: the SDK resolves `git ls-files` and passes each file explicitly, so neither `.semgrepignore` nor the default list applies; test paths are IN scope (CTO decision 2026-11-20); "Waiving one is a central waiver/baseline ledger entry with owner, reason and expiry, never a consumer `.semgrepignore` or inline `nosemgrep`". The SDK provider also notes required central runs disable inline suppressions. (Constellation.Gate PR #38's case was the repo's own scan, not this one.)

## Findings

| rule (Core SDK `l9.*` unless noted) | count | class | files | why false positive |
|---|---|---|---|---|
| routing.gateclient-bypass-execute | 45 | b | tests/unit/test_chassis_auth_middleware.py (19), test_node_app.py (16), test_api_error_handling.py (5), test_chassis_app.py (5) | in-process `TestClient`/ASGI posts to the node's own `/v1/execute` ingress — the boundary under test (auth, tenant, forged-claim probes), not node-to-node dispatch |
| baseline.python.hardcoded-credential | 20 | b | tests/unit/test_settings.py (3), test_wave3_capabilities.py (3), test_chassis_auth_middleware.py (3), tests/contracts/test_chassis_parity.py (3), test_traversal, invariants/test_trust_boundary, test_domain_pack_shape, architecture/test_seam_gate_only, invariants/test_configuration, test_domains_root_required, test_health_api, test_graph_driver_database_binding (1 each) | dummy `Settings(neo4j_password="test-pw", …)` fixtures, incl. tests that prod rejects weak secrets |
| baseline.python.sql-string-format | 7 | b | tests/integration/test_packet_store_pg.py:90,102,191,197,198,243,253 | CREATE/DROP DATABASE/ROLE DDL with uuid-generated identifiers; identifiers cannot be bound parameters |
| routing.httpx-direct-node-dispatch | 6 | b | tests/unit/test_chassis_app.py (5), test_chassis_auth_middleware.py:231 | same lines as above — ASGI client against the app under test |
| transport.raw-execute-dict-contract | 5 | b | tests/unit/test_chassis_app.py:174,195,209,236,263 | deliberately malformed bodies (`{"bad":"data"}`) testing that ingress rejects them |
| routing.hardcoded-peer-node-url | 5 | b | tests/integration/test_gate_client.py:31,39,48; tests/unit/test_shell_scripts_parse.py:112; tests/e2e/constellation_odoo/scripts/odoo_driver.py:551 | monkeypatched `GATE_URL`; an asserted stdout string; e2e probe A5 that deliberately points at EIE to prove direct worker bypass is impossible |
| baseline.python.group-or-other-writable-file-mode | 2 | b | tests/unit/test_tool_safe_child_output.py:145,161 | `chmod(0o333)` builds an unreadable dir for the safe-child-output test |
| python.lang.security…insecure-hash-algorithm-sha1 (registry) | 1 | b | tests/unit/test_score_numeric_lifecycle.py:157 | git blob id check, `usedforsecurity=False` |

## Proposed fix per class

- (a) real defects: 0 — nothing.
- (c) ignore-file gaps: 0 — no `.semgrepignore` change (it would have no effect).
- (b) false positives: Core/SDK-owned, outside the CEG campaign repo set. Options:
  1. Central waivers in Core `.github/actions/resolve-governance/finding-waivers.yaml` (`l9.finding-waivers/v1`, currently `"waivers": []`), each with owner, reason, expiry — cheapest per finding, 91 entries.
  2. **Recommended:** narrow the four routing/transport rules (gateclient-bypass-execute, httpx-direct-node-dispatch, raw-execute-dict-contract, hardcoded-peer-node-url) in the SDK rulesets to exclude `TestClient`/ASGI self-ingress and `monkeypatch.setenv` — they target runtime/orchestrator code; clears 59/91 at the root. Waive the remaining 32 centrally (route 1) with owner, reason, expiry: the 30 baseline-rule hits plus the two hardcoded-peer-node-url hits that are neither self-ingress nor `monkeypatch.setenv` (the asserted stdout string at `tests/unit/test_shell_scripts_parse.py:112` and the deliberate e2e bypass probe at `tests/e2e/constellation_odoo/scripts/odoo_driver.py:551`). Correction 2026-12-01: the original triage said 61 cleared / 30 waived; review on PR #608 found those two hits are not covered by the narrowing.
  3. Rewrite CEG tests to dodge the rules — not recommended: degrades trust-boundary tests.

Risk if left: these are baselined (non-blocking) today, but any NEW CEG test that posts to `/v1/execute` will block ("would block if new"), so this recurs on the next ingress test PR.

Master decision 2026-11-30: accepted; no CEG change; recorded as a cross-campaign item for the Core/SDK owner.
