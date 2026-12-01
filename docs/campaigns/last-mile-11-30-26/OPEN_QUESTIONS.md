<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, campaign-pack, open-questions]
owner: engine-team
status: active
/L9_META -->

# Open questions

- Viability V1–V3, V5, V6, V8–V12 (see viability-rule-2026-11-30.md) — operator via master.
- L10 capture vs declared-only, storage form, ack reason, read route, bounds, promotion (l10-capture-2026-11-30.md) — operator.
- obligation_key option A — waits on Gate and EIE dedup semantics (obligation-key-2026-11-30.md).
- L-GATE-CFG — needs Gate's key id for node `graph` and operator provisioning of the ed25519 private key; protected deploy files (l-gate-cfg-proposal.md).
- L-EVAL-CI (deep-plan wiring of release_eval/release_benchmark) — not yet specified for dispatch.
- Semgrep 91 false positives — Core/SDK owner (semgrep-triage-2026-11-30.md).
- Environment friction (reported to master for the governance CTO): campaign check-in line argument order; first-publication gate reads the repository from session cwd.
- Finding — l9-ci-core: Dependabot PRs (#589, #590) fail Analyze (central Core) in checkout-external: job 141987731309 log line 26 'Secret source: Dependabot', line 375 L9_EXTERNAL_READ_TOKEN empty, line 379 403 cloning cryptoxdog/IB-Odoo_19. Owner: l9-ci-core; no CEG change; #589/#590 not merged.
