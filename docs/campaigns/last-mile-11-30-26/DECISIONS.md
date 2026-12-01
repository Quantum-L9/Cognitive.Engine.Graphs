<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, campaign-pack, decisions]
owner: engine-team
status: active
/L9_META -->

# Decisions acted on

Source: CTO decision ledger, answers relayed by the master; the master ledger is authoritative.

```text
OPERATOR DECISIONS (verbatim from decisions.json; binding on this lane; a superseded decision is omitted):
D1 [2026-11-30T21:01:57Z] Feedback #462: weight-recalculation policy for learned_weight_auto_apply_enabled
  Answer: A — candidate_only - keep default false; recalculations stay unapplied DimensionWeightChange records; record decision + CI receipt and close
  Note: operator 2026-11-30 via master; applying a candidate is unbuilt
D2 [2026-11-30T22:23:10Z] RBAC: admit the Gate #38 caller-policy matrix as the owner route policy for every advertised CEG action (admin admitted at ingress guarded by admin:write, enrich refused) and close rbac-policy.yaml once #38 is on Gate main
  Answer: A — close on Gate#37 items 1-3; root-registration binding (item 4) stays must_not_claim, release_ready stays false
  Note: operator 2026-11-30 via master; #38 matrix admitted as route policy (admin admitted at ingress guarded by admin:write; enrich refused); L-RBAC-2 after #38 merges
D4 [2026-11-30T21:01:57Z] OTel #441: build CEG trace-root continuity (remove uuid4 fallbacks) now and pin it as a hard regression test, leaving the gap open only on span emission (org telemetry node)
  Answer: A — yes, behind a new flag defaulting on
  Note: operator 2026-11-30 via master
D5 [2026-11-30T20:58:28Z] Closure PRs all edit tests/contracts/test_known_gaps.py: serialize closure PRs one at a time after build lanes
  Answer: A — serialize
  Note: master CTO ANSWER 2026-11-30
D6 [2026-11-30T20:58:28Z] Eval #440: build the measure-mode eval runner + benchmark runner now; owner signs thresholds after the first measured run. CI placement? (integration tests run only in nightly deep-plan since #588)
  Answer: A — both in nightly deep-plan; closure receipt is a deep-plan run id
  Note: master CTO ANSWER 2026-11-30
  Supersedes: D3
D7 [2026-11-30T21:22:03Z] Two-writer provenance: an absent *_provenance companion counts as enriched. With Odoo as a writer that omits it, Odoo values become 'enriched' and EIE can overwrite them. Which rule?
  Answer: A — Odoo writer contract must always send <field>_provenance: observed; admission refuses an Odoo row without it (CEG lane: sync admission check + test)
  Note: master 2026-11-30 21:21Z, realization of operator D1 (both writers; Odoo observed, EIE enriched)
D9 [2026-11-30T21:22:03Z] L5: how does a sync name its writer?
  Answer: A — batch-level line_provenance field required under the flag; every item must carry the same provenance, mixed or absent is refused; Gate binds caller->allowed provenance (cross-CTO)
  Note: master 2026-11-30 21:21Z, realization of operator D1 (both writers; Odoo observed, EIE enriched)
D10 [2026-11-30T21:22:03Z] L5: unlabelled legacy lines
  Answer: A — treat as observed under the flag for both delete and value precedence (EIE can neither delete nor overwrite them; Odoo's first labelled sync replaces or removes them)
  Note: master 2026-11-30 21:21Z, realization of operator D1 (both writers; Odoo observed, EIE enriched)
D11 [2026-11-30T21:22:03Z] L5: sync_version is one node-level counter shared by both writers, so the writer with the lower sequence has every row refused as stale
  Answer: A — per-writer version property (sync_version_observed / sync_version_enriched) under the flag
  Note: master 2026-11-30 21:21Z, realization of operator D1 (both writers; Odoo observed, EIE enriched)
D12 [2026-11-30T21:22:03Z] L5 line identity
  Answer: A — line_id = bare decimal string of Odoo plasticos.material.profile.id, both writers
  Note: operator decision relayed by master 2026-11-30
D13 [2026-11-30T21:22:04Z] Semgrep: 91 pre-existing findings on CEG main
  Answer: A — read-only triage lane: classify each as real defect / fixture false positive / ignore-file gap, propose fix per class; no code change
  Note: master 2026-11-30
D14 [2026-11-30T22:23:11Z] L-L5 build
  Answer: A — approved as designed: writer-scoped stale-line delete, per-writer sync_version, F-L5-1/2/3 fixes, l9.ceg.sync-ack/v1 per FROZEN two-writer contract v1, witnesses W1-W6 incl. concurrent, behind its flag
  Note: operator 2026-11-30 via master
D8 [2026-11-30T22:23:21Z] init_schema at boot
  Answer: A — run init_schema at boot behind a flag defaulting on
  Note: operator 2026-11-30 via master; boot.py change approved for exactly init_schema at boot
D15 [2026-11-30T23:51:10Z] A1.1 default writer map
  Answer: A — engine default {} ; deployment sets SYNC_WRITER_NODE_PROVENANCE
  Note: master 2026-11-30 23:51Z (A1.1)
D16 [2026-11-30T23:51:10Z] A1.1 enriched row with observed companion
  Answer: A — refuse whole row with line_provenance_mismatch
  Note: master 2026-11-30 23:51Z (A1.1)
D17 [2026-11-30T23:51:10Z] A1.1 activation watermark
  Answer: A — seed sync_version_observed from legacy sync_version; enriched starts absent
  Note: master 2026-11-30 23:51Z (A1.1)
```

Superseded: D3 by D6. D9's "batch-level" wording superseded by master decision 2026-11-30 22:22Z: line_provenance is a ROW property declared in the domain spec (not a TransportPacket field).

## Other master/operator decisions acted on

- M1 (2026-11-30 ~21:25Z) L-P22, L-F08, L-PIN approved; L-P22/L-F08 serial.
- M2 (~22:22Z) integration proof = throwaway "DO NOT MERGE" PR on the merged tree, closed after read; L-SETUP approved; semgrep triage accepted, no CEG change.
- M3 (~23:00Z, ~23:20Z) proof form accepted: a head containing current main with its own Analyze (central Core) run; merges performed by the master on the operator's standing "merge when green"; merge order relaxed (~23:51Z): master merges in the order proofs arrive.
- M4 (~22:45Z) Gate decision DG2 = C (A1 writer attestation via provenance.original_source_node; CEG owns node→line_provenance map).
- M5 (~23:20Z) policy: EIE's PlasticOS spec sets syncobserved: false on every governed Facility property; EIE rows carry only enriched companions.
- M6 (~23:20Z) obligation_key direction option A, design only, until Gate and EIE dedup answers are forwarded.
- M7 (~23:41Z) L10 beyond-crm-fields-01 added, design only, hold.
- M8 (~23:45Z–00:32Z) viability rule: operator tiers 12,000 lbs→200 mi; 20,000→300; 40,000→full score to 300, hard limit 500; weight-only keys; tunable from CRM by System Admin only; query.viability v2 shape stands; CEG lane on hold until GO.
- M9 (~23:51Z) L-GATE-CFG held pending explicit operator approval (protected deploy files).
- M10 (2026-12-01 ~00:44Z) operator ruling: campaign pack published in-repo; no lane without its spec here.
- M-XCONF (master 2026-12-01T17:03Z, CTO NOTICE interface-change, clarification of frozen A2 (b), no wire change): the X_confidence companion EIE sends on converge v1 (EIE #459) is EIE's consensus field score — agreement on the winning value weighted by each provider reply's normalised overall confidence, bounded 0-1, UNCALIBRATED; not a provider-stated per-field probability. CEG check 2026-12-01: no gate, scoring dimension or traversal in CEG or the PlasticOS design pack reads X_confidence for a declared field (see OPEN_QUESTIONS/none).
- M-XCONF-2 (master 2026-12-01T18:31Z): option A, CEG side, no wire change. It is the missing half of A2 (b) 'Confidence moves with its value': whenever an enriched write changes or re-writes X and carries no X_confidence, CEG removes the stored X_confidence (declared: X_confidence; captured: xenr_X_confidence). A value kept by precedence, or an omitted X, leaves its confidence untouched. Options B (explicit clear marker, a wire change) and C (document the limit) are rejected.
- M9 — Answer: DEPLOY (operator 2026-12-01 via master). CEG engine defaults stay OFF for the two-writer path; the production deployment sets the flags and the writer map (odoo-plasticos-sync -> observed, enrichment-engine -> enriched). CEG deliverables: deploy-checklist-two-writer.md kept current with #630 and l-obl-order, and the startup refusal for half-configurations (#630). No default flips; no ruling on unmapped writers under an empty map. Authorises no deploy or production configuration change: that remains the operator's own action.
- M-P22 (master 2026-12-01T18:32Z, via CEG CTO): l-p22-provenance-marker accepted as a product defect; option A or C decided by the witness fact in lanes/l-p22-provenance-marker.md (cross-writer stale-line removal possible with precedence on and writer-scoped off ⇒ C, else A). Option B is not decided by CEG; the operator decides from deploy-checklist-two-writer.md.
- M16 — Answer: BOTH (operator 2026-12-01 via master). The deploy order is fixed (CEG two-writer flags and writer map first, then EIE, then Odoo-to-graph sync live last), and CEG gains the guard l-unlive-contract-refusal: flag `sync_unlive_contract_refusal_enabled`, default ON; with `sync_provenance_precedence_enabled` off it refuses the whole sync batch, before any write, when a row carries an enriched marker (`TwoWriterContractNotLiveError`). Built by A1. Recorded in deploy-checklist-two-writer.md.
  - Correction (2026-12-01, additive): "The deploy order is fixed (CEG two-writer flags and writer map first ...)" above is superseded. The recommended order is option A (EIE #455 + L5-GUARD on a CEG already running l-unlive-contract-refusal, then CEG's four flags + writer map, then Odoo sync to shadow, then live), with option B (CEG flags first) and its cost; see "Deploy order (M16)" in deploy-checklist-two-writer.md. It is a recommendation, not a deploy instruction; the operator executes deploys.

## L10 decisions (operator 2026-12-01 via master; L10 GO for the CEG capture lane after #604)

- D18 L10 storage = prefixed `xenr_<name>` on the same node/edge.
- D19 additive ack v1.1 with `extension_property_rejected`.
- D20 admin `extensions_report` read subaction now.
- D21 bounds 32 keys/row, 4 KiB/value, `^[a-z][a-z0-9_]{0,63}$`, scalars or lists of scalars.
- D22 automatic flag-gated promotion when a reviewed pack declares the key, captured values keep the enriched label.
- D23 graphonly field on PropertySpec (`graphonly: bool = False`; domain-spec declaration, not a wire member; master 2026-12-01 09:4xZ; see lanes/l-l10-capture.md).
- M11: operator requirement "EIE and CEG interoperability must be on by default" (see interop-default-on-2026-12-01.md, added by PR #609).

## l-obl-key decisions (master 2026-12-01T16:40Z; D26–D36 CEG CTO and master 2026-12-01T17:05Z–17:52Z)

```text
D24 [2026-12-01T16:42:03Z] l-obl-key #622 Q1: obligation key derivation so a reverted findings set (A->B->A) never reuses an earlier key
  Answer: A — reuse stored pending_key on byte-identical canonical outputs, else sha256(canonical bytes || previous SENT key)
  Note: master CTO ANSWER 2026-12-01T16:40Z; condition 1 replaced: key is a pure function of (canonical outbound bytes, key of the last emission CEG SENT for that obligation); equal to stored pending bytes => stored pending key reused unchanged; else sha256(canonical bytes || previous sent key), empty previous key on first emission. Condition 2 stands. No wire change; D rejected. Acceptance (a)-(d) tests first.
D25 [2026-12-01T16:42:05Z] l-obl-key #622 Q2: graph_inference_content_key_enabled default
  Answer: ON — default True in this PR (spec, M11)
  Note: master CTO ANSWER 2026-12-01T16:40Z; remove off-pinning test and 'awaits a cross-CTO decision' comment; FEATURE_GATES.md and .claude/rules/feature-flags.md state default True and that the first emission per obligation after deploy re-keys once (deploy note in ready line)
D26 [2026-12-01T16:59:45Z] l-obl-key #622 Q3: D25 default-on breaks two out-of-lane unit tests asserting the flag-off provenance format
  Answer: A — widen lane paths by tests/unit/test_graph_inference_trigger.py and tests/unit/test_graph_inference_handlers.py; update those assertions to the default-on form (flag-off form stays covered by test_flag_off_sends_todays_bytes_under_todays_key)
  Note: CEG CTO 2026-12-01T17:05Z; test defect (encodes old default), assertion-only change, no other open lane owns those files
D27 [2026-12-01T16:59:49Z] l-obl-key #622 Q4: decide() returns same_findings when findings return to the accepted set while a later emission (B) is outstanding unconfirmed/partial, so the revert is never sent (pre-existing since #599)
  Answer: A — return same_findings only when no later emission is outstanding (pending_findings_digest absent or equal to accepted digest), else emit (new chained key per D24); gated by graph_inference_content_key_enabled
  Note: CEG CTO 2026-12-01T17:05Z; fix in #622 behind graph_inference_content_key_enabled (default on per D25) so flag off keeps #599 behaviour; tests first incl. flag-off unchanged; master informed, may override
D28 l-obl-key #622 Q5 — Answer: A — flag on: outstanding = last_sent_key set and != accepted_key (survives no_findings); legacy rows keep pending-digest test; flag off unchanged.
  Note: CEG CTO 2026-12-01T17:27Z; refines D27's outstanding test, lane-local, no stored-field or wire change.
D29 l-obl-key #622 Q6 — Answer: C — not in #622; record as finding, answer+resolve thread pointing to a tracking issue; fix direction escalated to master.
  Note: Master ruling 2026-12-01T17:31Z: production is one container running 4 uvicorn workers (docker-compose.prod.yml:22, Dockerfile.prod:52,:67), so in-process serialization does not close it; new lane l-obl-order (A2, cross-process) specified, dispatch after #622 merges and master approval; receiver-side sequence (B, wire change) is a next-campaign candidate for the operator.
D30 l-obl-order O2 — Answer: A — lease TTL = delivery timeout + margin (spec states the number from settings); takeover keeps the same wire idempotency key (no rotation), so a duplicate send after takeover is deduplicated by Gate/EIE.
  Note: CEG CTO 2026-12-01T17:52Z; rotating would defeat receiver idempotency, the only protection against a duplicate after a crashed sender.
D31 l-obl-key R1 — Answer: A — also reuse last_sent_key on last-sent-bytes equality (stored last_sent_outputs digest).
  Note: master 2026-12-01T17:50Z. Rule in precedence order: (1) bytes equal stored pending bytes -> stored pending key; (2) bytes equal last sent bytes -> last_sent_key; (3) otherwise sha256(canonical bytes || last_sent_key), empty on first emission. last_sent_outputs digest stored beside last_sent_key, written in the same statement that records the send. Tests first: A sent unconfirmed, B pending never sent, back to A -> key_A, no second intake; A -> B(sent) -> A -> new key distinct from key_A and key_B; digest survives process restart and a no-findings write; flag off unchanged byte for byte. Spec states new stored fields; none on the wire.
D32 l-obl-key R4 — Answer: YES — only new emissions (changed content or no stored pending key); identical resend of pre-deploy pending/unconfirmed keeps stored key.
  Note: master 2026-12-01T17:50Z; acceptance test; sentence in deploy note.
D33 l-obl-order O1 — Answer: A — default ON in lane PR, conditional.
  Note: master 2026-12-01T17:50Z; lane l-obl-order APPROVED as specified (spec at 55e9de8e). Default ON only if the multi-process test reproduces the defect with flag off and proves ordered non-overlapping sends with it on, on the PR head, and the auditor confirms both halves ran; if reproduction cannot be made deterministic, ship default OFF and return to master. 'Does NOT guarantee' (crash-after-send, network reordering after send) also in PR body. Dispatch after #622 merges.
D34 L-EVAL-CI EC1/EC2 — Answer: A — second job in deep-plan.yml gated on mode=apply and admission job, no continue-on-error; setup/execution failure fails the run (Core retries the sha); measured values never fail (measure-only, thresholds unsigned); run-name byte-identical; cancel-in-progress stays false.
  Note: master 2026-12-01T17:51Z relaying l9-ci-core CTO (l9-ci-core docs/nightly-deep-consumer-contract.md DC:48,50,51,53-55,62-64; tools/nightly_apply.py NA:229). Core judges run conclusion only and reads only display_title/head_sha/conclusion; no wall-time ceiling from Core. Spec states the measured-value vs setup-failure distinction; tests prove both. If the first nightly turns the deep run red for a reason outside CEG -> CTO-QUESTION, never continue-on-error.
  Correction (l9-ci-core CTO via master 2026-12-01T18:35Z; tools/nightly_apply.py:230-231): 'Core retries the sha' is imprecise. Core skips failed applies and takes the newest SUCCESSFUL apply under the contract; a failing measure job leaves the last good sha recorded and CEG is re-dispatched because its head differs. D34 otherwise unchanged.
D35 L-EVAL-CI #626 gitleaks — Answer: B — merge #626 as is (squash); literal is the throwaway Neo4j service-container password already used by the existing deep-plan job on main, not a credential.
  Note: CEG CTO 2026-12-01T18:15Z; same literal at deep-plan.yml test-deep job on main; non-required checks; avoids PR churn.
D36 l-obl-key #622 size policy — Answer: C — no restructure; non-required check, as for the L10 stack (#616/#618 merged with it red).
  Note: CEG CTO 2026-12-01T18:15Z.
  Correction (records, 2026-12-01): #618 itself closed unmerged; its history landed in the #614 squash (f7855471), which with #616 is the L10 precedent for merging with the non-required size check red.
D37 l-p22-provenance-marker #630 option C placement — Answer: C in engine/boot.py, beside the init_schema loop, for exactly this check and nothing else in the lifecycle
  Note: master 2026-12-01T18:51Z, verbatim conditions: (1) a pure helper in engine/config/settings.py, which boot.py only calls; no reordering of startup, no new I/O. (2) Refuse ONLY in the half-configuration (the deleting writer path enabled, sync_writer_scoped_line_delete_enabled off, at least one loaded domain declares line_provenance); shipped defaults boot unchanged; tests: default Settings plus a line_provenance domain boots, the half-configuration refuses naming the flag and the domains. (3) Reviewer focus names exactly which production configurations now refuse to start; if the deployed one does (docker-compose.prod.yml sets neither flag), CTO-BLOCKER instead of a ready line. (4) No flag default changes; the 5 resync-identity tests get the writer-scoped flag in their fixture, assertions unchanged. (5) Loader withholding rejected. Built on #630 (same branch).
```
