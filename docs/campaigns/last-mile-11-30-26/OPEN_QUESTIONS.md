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
- l-obl-key Q1 (key chaining so A->B->A never reuses a key) and Q2 (graph_inference_content_key_enabled default) — ANSWERED by master 2026-12-01T16:40Z as D24 and D25 (DECISIONS.md); not open. Gate and EIE dedup facts: lanes/l-obl-key.md.
- l-obl-key #622 Q3 (test assertions encoding the old flag default) and Q4 (decide() returns same_findings on a revert while a later emission is outstanding) — ANSWERED by CEG CTO 2026-12-01T17:05Z as D26 and D27 (DECISIONS.md); not open.
- l-obl-key #622 Q5 (outstanding test) and Q6 (delivery ordering) — ANSWERED as D28 and D29 (DECISIONS.md); Q6 fix is lane l-obl-order (lanes/l-obl-order.md), awaiting master approval; receiver-side sequence (wire change) is a next-campaign candidate for the operator.
- l-obl-order O1 (default of graph_inference_delivery_ordering_enabled) — ANSWERED by D33: ON in the lane PR only if the multi-process proof holds on the PR head and the auditor confirms both halves; else OFF and back to master.
- l-obl-order O2 (lease TTL, wire key on takeover) — ANSWERED by D30: delivery timeout + margin; the key is not rotated.
- l-obl-order tracking issue: #624.
- l-obl-key R1 (key when an unconfirmed A returns after an unsent pending B) — ANSWERED by D31.
- l-obl-key R2 (ADDRESSED by D29: cross-process ordering is lane l-obl-order; raised by review of PR #623): acceptance (c) puts the previous-key read and the pending-key write in one transaction but does not order the send. On main, deliver() (engine/feedback/graph_inference_trigger.py) checks pending_key, then awaits emit_graph_inference_result, then records the disposition; deliveries run as independent tasks (schedule_deliveries), so a send already in flight under an older key can reach EIE after the newer one. Should (c) also require that no delivery is emitted after a newer pending key has been written, and name how (e.g. a compare-and-set claim on pending_key before emit, or per-obligation serialization of sends)?
- l-obl-key R3 (ADDRESSED by D28: with the flag on, outstanding = last_sent_key set and != accepted_key, not digest equality; raised by review of PR #623): D27 detects an outstanding emission by digest (pending_findings_digest absent or equal to the accepted digest). A staged revert to the accepted content A, after B was sent and is unconfirmed, also has a pending digest equal to A's; if that send fails, the next resync can return same_findings, mark the obligation accepted and clear the pending key, so A is never resent while the receiver may stay on B. Should D27 judge "outstanding" from the obligation's outstanding-emission state (an unconfirmed/partial or staged-unsent emission exists) rather than digest equality, so a staged emission is sent or retried under its key before the obligation becomes accepted?
- l-obl-key R4 (D25 deploy re-key vs an identical pending resend) — ANSWERED by D32.
- l-obl-key R5 (CLOSED by #622, main 4b010654): the revision-dependent part is excluded from both the key input and the wire. With `graph_inference_content_key_enabled` (default ON, D25) each finding's `provenance` is `ceg:graph:<label>:<id>/rules@<rule_revision[:16]>`, without the evidence revision (engine/feedback/graph_inference_trigger.py `_evaluation_row`, :564-568), and the key is computed over those canonical bytes (`chained_content_key`, D24/D31), so an evidence_revision change with unchanged findings keeps the bytes and the key (acceptance (b)). Flag off restores the revision-bound provenance and key byte for byte. Pre-deploy pending keys: D32 (`_LEGACY_PROVENANCE` comparison drops the revision from stored bytes).
- l-obl-order: a paused sender past the lease can send after a takeover (review of PR #625); recorded as a stated non-guarantee in lanes/l-obl-order.md, which narrows the approved spec. Confirm, or require fencing.
- l-p22-provenance-marker: product defect ACCEPTED by the master (M-P22); witness FACT established: cross-writer stale-line removal happens both ways (engine/sync/generator.py:555-562), so A is rejected and C applies. Placement answered by D37 (engine/boot.py, beside the init_schema loop). Boot check scope answered by the CTO: served domains only, no loader method. OPEN (CTO → master): the writer-scoped fixture alone leaves every resync row refused `line_provenance_absent`; approve adding `"line_provenance": "observed"` to the test's `_facts()` row helper (lanes/l-p22-provenance-marker.md, "Finding while building C", point 3). Also OPEN (CTO): whether `line_provenance` declared beside a storable `line` (a value companion, not the writer marker) counts as "declares line_provenance" for D37; #630 refuses it at boot by name, sync admission accepts it (CodeRabbit thread on #630; recommendation: keep #630 as is and record that the companion form is no two-writer declaration). Option B is the operator's (deploy-checklist-two-writer.md). Still asked of the master: the Constellation.Gate seam's flag set (the Gate CTO says the seam 40/40 and docker 22/22 rails run with none of the two-writer settings, so they prove Gate's side only).
- L-GATE-CFG — needs Gate's key id for node `graph` and operator provisioning of the ed25519 private key; protected deploy files (l-gate-cfg-proposal.md).
- L-EVAL-CI EC1 (ceg-deep/v1 constraints) and EC2 (measure-step failure vs Sonar) — ANSWERED by D34; lane dispatched (owner A2).
- Semgrep 91 false positives — Core/SDK owner (semgrep-triage-2026-11-30.md).
- Environment friction (reported to master for the governance CTO): campaign check-in line argument order; first-publication gate reads the repository from session cwd.
- Finding — l9-ci-core: Dependabot PRs (#589, #590) fail Analyze (central Core) in checkout-external: job 141987731309 log line 26 'Secret source: Dependabot', line 375 L9_EXTERNAL_READ_TOKEN empty, line 379 403 cloning cryptoxdog/IB-Odoo_19. Owner: l9-ci-core; no CEG change; #589/#590 not merged.
