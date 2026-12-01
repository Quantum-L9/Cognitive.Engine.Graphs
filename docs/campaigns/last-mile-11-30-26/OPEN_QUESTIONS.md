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
- l-obl-order O1 (OPEN, master): default of graph_inference_delivery_ordering_enabled — off until proven, or on by M11.
- l-obl-order O2 (OPEN, CTO): claim lease TTL, and whether a takeover after a possible send rotates the wire key.
- l-obl-order tracking issue: number pending from A1.
- l-obl-key R1 (OPEN, raised by review of PR #623, for master): under D24, A sent and unconfirmed, then B written as pending but never sent, then content back to A gives sha256(A || key_A), not key_A, because A's bytes differ from the stored pending bytes (B). Gate has seen key_A and EIE may already have queued A's targets, so this path can duplicate intake; today's retry_pending reuses the stored key for unconfirmed obligations. Should the rule reuse the last sent key when the canonical bytes equal the last sent bytes and that emission is unconfirmed? If so, add acceptance: A sent unconfirmed, B pending unsent, back to A ⇒ key_A, no second intake.
- l-obl-key R2 (ADDRESSED by D29: cross-process ordering is lane l-obl-order; raised by review of PR #623): acceptance (c) puts the previous-key read and the pending-key write in one transaction but does not order the send. On main, deliver() (engine/feedback/graph_inference_trigger.py) checks pending_key, then awaits emit_graph_inference_result, then records the disposition; deliveries run as independent tasks (schedule_deliveries), so a send already in flight under an older key can reach EIE after the newer one. Should (c) also require that no delivery is emitted after a newer pending key has been written, and name how (e.g. a compare-and-set claim on pending_key before emit, or per-obligation serialization of sends)?
- l-obl-key R3 (ADDRESSED by D28: with the flag on, outstanding = last_sent_key set and != accepted_key, not digest equality; raised by review of PR #623): D27 detects an outstanding emission by digest (pending_findings_digest absent or equal to the accepted digest). A staged revert to the accepted content A, after B was sent and is unconfirmed, also has a pending digest equal to A's; if that send fails, the next resync can return same_findings, mark the obligation accepted and clear the pending key, so A is never resent while the receiver may stay on B. Should D27 judge "outstanding" from the obligation's outstanding-emission state (an unconfirmed/partial or staged-unsent emission exists) rather than digest equality, so a staged emission is sent or retried under its key before the obligation becomes accepted?
- l-obl-key R4 (OPEN, raised by review of PR #623, for master): D24 reuses the stored pending key for byte-identical outputs, while D25's deploy note says the first emission per obligation after deploy re-keys once. For an obligation sent before deploy and still unconfirmed, a post-deploy identical resend under a new key would bypass Gate's cached result and could create new EIE intake targets. Confirm that the one-time re-key applies only to new emissions (changed content or no stored pending key) and that an identical resend of a pending obligation keeps its stored key.
- L-GATE-CFG — needs Gate's key id for node `graph` and operator provisioning of the ed25519 private key; protected deploy files (l-gate-cfg-proposal.md).
- L-EVAL-CI — SPECIFIED (lanes/l-eval-ci.md); dispatch by CTO ASSIGN after the spec merges. Its open questions:
  - EC1: does l9-ci-core `docs/nightly-deep-consumer-contract.md` (the `ceg-deep/v1` deep contract, owned by l9-ci-core, not readable from this campaign's repository set) constrain the steps, runtime (90-minute job timeout) or artifact set of the `Deep plan` apply job? Owner: l9-ci-core via master.
  - EC2: a measure-step setup failure (exit 2) fails the `Deep plan` job, and sonar.yml only consumes a `success` deep run, so an eval or benchmark setup failure would also withhold Sonar coverage for that SHA. Accept (Unknown is never PASS), or isolate the measure steps in a second job? Owner: CTO/master.
- Semgrep 91 false positives — Core/SDK owner (semgrep-triage-2026-11-30.md).
- Environment friction (reported to master for the governance CTO): campaign check-in line argument order; first-publication gate reads the repository from session cwd.
- Finding — l9-ci-core: Dependabot PRs (#589, #590) fail Analyze (central Core) in checkout-external: job 141987731309 log line 26 'Secret source: Dependabot', line 375 L9_EXTERNAL_READ_TOKEN empty, line 379 403 cloning cryptoxdog/IB-Odoo_19. Owner: l9-ci-core; no CEG change; #589/#590 not merged.
