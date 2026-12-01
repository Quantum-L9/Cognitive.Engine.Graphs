<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, handoff]
owner: engine-team
status: active
/L9_META -->

# CEG CTO end-session brief and handoff: LAST-MILE-MATCHING-2026-11-30

Written 2026-12-01 ~23:45Z by the CEG CTO (session `session_013kCcgPNSU367e6rbpkdiEM`), under master
CTO directive WIND-DOWN (operator 23:37Z: "No new assignments. Wind down the swarm … full handoffs to
git until memory is up"). Canonical memory was DOWN, so no memory write was made and nothing went to
`memory-bank/`. This file plus the campaign pack beside it is the whole handoff. It is enough for a
cold CTO with no transcript.

CEG `main` at hand-off: `18f416fef2c0be1403380e70f6b6c79f1a625d46`. There is no open campaign PR.

## 1. Goal and outcome

**Goal.** This CTO session resumed campaign LAST-MILE-MATCHING-2026-11-30 for
Quantum-L9/Cognitive.Engine.Graphs. Its scopes were ceg-known-gaps-01, L5 (two-writer contract), the
L10 capture follow-ups, and the M16 guard added mid-session. Merges were made by the master on ready
lines; this CTO never merged.

**What landed** (all squash-merged by the master):

| PR | Lane | Merge commit | Merged at (UTC) |
|---|---|---|---|
| #616 | l-l10-capture engine (stack 1/4) | 27869b20291f | 2026-12-01 17:04 |
| #621 | l-rbac-2 (rbac-policy known gap, D2 = A) | 796af807413a | 17:07 |
| #614 | l-l10-capture integration witnesses (stack 4/4, carried 2–3) | f7855471ca57 | 17:29 |
| #627 | auditor test for #626 (one Neo4j service per runner) | 1eb45ed4adcb | 18:36 |
| #622 | l-obl-key, content-derived obligation key (D24–D32) | 4b010654a9c1 | 19:14 |
| #629 | l-a2-conf-stale witness (M-XCONF-2) | 8e90ef0d09e3 | 20:15 |
| #636 | l-eval-ci, deep-plan measure job (D6/D34/D39; replaces #626) | cdb210ab9b66 | 21:23 |
| #634 | l-enrich-guard | 6c1f58eba947 | 21:24 |
| #631 | l-obl-order, per-obligation delivery ordering, default ON (D33/D38) | 7505b3b09dbc | 21:24 |
| #635 | l-line-takeover-witness | efa6b16c7c78 | 21:24 |
| #632 | docs: M9, deploy order, lane specs, l-p22 boot scope | 39dc2ee607a1 | 21:27 |
| #630 | l-p22-provenance-marker, boot refusal of the half-configuration (D37) | d5ab51d78ab3 | 21:53 |
| #637 | l-flagsoff-witness, plasticos flag matrix + p1/p2 probes | cbe1f95c0c02 | 22:21 |
| #638 | l-semgrep-ceg (31 → 2 blocking, accepted by the l9-ci-core re-scan) | 73bce660f124 | 22:21 |
| #639 | l-unlive-contract-refusal (M16 guard) | 4bbd5bfccdae | 23:06 |
| #640 | l-system-state, `.claude/rules/system-state.md` brought to live state | 18f416fef2c0 | 23:35 |

**Closed unmerged, on purpose:**

| PR | Why |
|---|---|
| #617, #618 | L10 stack 2/4 and 3/4, carried by #614 (the single-#614 path). |
| #619 | Auditor finding PR, closed after its finding was taken into the lane. |
| #626 | Blocked by the org-required `org-ci.yml` gitleaks job (D39). Replaced by #636. |
| #633 | Lane specs, folded into #632. |

Correction to the verbatim ledger in §9: the D36 note there says "#616/#618 merged". GitHub shows
#618 closed **unmerged**. Its content landed through #614 (the single-#614 path), so that wording is a
historical error in the ledger.

**What did not land:** see §4 (held or not started) and §6 (findings).

## 2. Behaviour now on main that an operator or a peer CTO must know

**Startup refusals.** CEG refuses to boot in these configurations:

| Configuration | Error |
|---|---|
| `SYNC_PROVENANCE_PRECEDENCE_ENABLED=true` with `SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED=false`, while a served domain declares `line_provenance` (plasticos does) | `LineProvenanceConfigurationError` (#630; `engine/boot.py`, `engine/config/settings.py` `line_provenance_configuration_defect`) |
| Writer-scoped on without precedence and its required companions | Settings validator, at import (`engine/config/settings.py`) |
| Extension capture on without writer-scoped | Settings validator |
| A writer-map value outside observed/enriched, or a blank or padded node id | Settings validator |

The settings validators run before the boot check, so Gate TW8 still sees the capture-requires message.

**Runtime refusal, per batch (#639).** It applies when `sync_provenance_precedence_enabled` is off and
`sync_unlive_contract_refusal_enabled` is on (the default). If any row carries `line_provenance`, any
`<X>_provenance`, or a line item `provenance` exactly equal to `"enriched"`:

- the whole batch is refused before admission, the D-13 namespace check, compliance and any graph write;
- the error is `TwoWriterContractNotLiveError`;
- the SDK failure packet carries `payload["error"] == "TwoWriterContractNotLiveError"`.

The name is **frozen**: it is a contract with EIE's L5-GUARD carve-out, and tests pin it. The class must
never carry a `problem` attribute.

**Shipped defaults boot.** Observed and unmarked rows are written exactly as before. The full two-writer
configuration (all four flags set) also boots, and the guard is inert there.

**Delivery ordering.** `graph_inference_delivery_ordering_enabled` defaults ON (#631, D38). It only acts
where graph inference is enabled, and graph inference is off by default.

**Obligation key.** `graph_inference_content_key_enabled` defaults ON (#622, D25). After a deploy, the
first new emission per obligation re-keys once: changed content, or no stored pending key. An identical
resend of a pre-deploy pending or unconfirmed obligation keeps its stored key, so a retry is not
re-keyed (D32).

## 3. Pool record (final)

| Agent | Session | Last lane | PRs | Final state | Archived |
|---|---|---|---|---|---|
| A1 | `session_013kCcgKr7VaCs1wow7ji63w` | l-unlive-contract-refusal | #622, #629, #631, #639 | stood-down, nothing unpushed | yes |
| A2 | `session_013kCcgNCn1rtEsfUaKxPypw` | l-flagsoff-witness | #614, #637 (L10 stack) | stood-down | **no** (see below) |
| A3 | `session_013kCcgKAKayo3xPmLeEbW9q` | l-system-state | #630, #632, #636, #640 | stood-down, nothing unpushed | yes |
| A4 | `session_013kCcgNKCy8r8H9JDW5D5p1` | l-semgrep-ceg | #638 | stood-down, nothing unpushed | yes |
| AUD | `session_013kCcgPggaaDBr5K8B1yYgF` | l-audit (impartial auditor) | #627, #619 | stood-down, clone clean | yes |

A2 is not archived because it reports one unpushed local commit, `e851d602` on
`feat/l-l10-capture-b-tool`, for #617. #617 was closed unmerged; the push was denied while #617 was
frozen. A2 reports that e851d602 is a clean merge of `main` into that branch with no hand edits.
Its only payload is main's own commits, so discarding it loses nothing. Master decision, 23:37Z:
**keep** the session unarchived so that the operator decides whether to discard the commit.

**Peer sessions:**

| Role | Session |
|---|---|
| Master CTO | `session_013kCcgLQDJ5e32dDYgTPMLB` |
| EIE CTO | `session_013kCcgMPzvCf8kfAwN9P4Ah` |
| Gate CTO | `session_013kCcgNrpVp4d21sTZnN3J9` |
| l9-ci-core CTO | `session_013kCcgMJhgAbGdAQ3qtoDwH` |

## 4. Open PRs; lanes held or not started

**Open PRs.** Dependabot #590 (python-minor-patch) and #589 (actions-minor-patch) are OPEN. Both are left
alone by operator instruction; both fail Analyze and are about 91 commits behind main. There are no
other open PRs.

**Held or not started.** None of these may be dispatched without a master GATE.

| Item | Spec | State | Exact next action |
|---|---|---|---|
| 2 Semgrep hits `l9.routing.hardcoded-peer-node-url`: `tests/e2e/constellation_odoo/scripts/odoo_driver.py:551`, `tests/unit/test_shell_scripts_parse.py:112` | `semgrep-triage-2026-11-30.md`; the waiver lane lives in l9-ci-core (lane L6) | HELD under l9-ci-core L6 (central waivers) | Wait for the l9-ci-core L6 decision. If L6 declines to waive, open a CEG tests-only lane to remove the hardcoded URLs. Re-scan basis: SDK 7de738e9, Core cf7b7eba, semgrep 1.186.0 |
| l-viability (freight-versus-weight viability, M8, V1–V12) | `lanes/l-viability.md`, `viability-rule-2026-11-30.md` | HOLD | Master GATE plus operator GO on the tier list, then dispatch per the lane spec |
| L-GATE-CFG (ed25519 response signing + `GATE_REGISTRATION_ENABLED=false` in prod compose) | `l-gate-cfg-proposal.md` | HELD: protected deploy files; operator approval required (M9 of 2026-11-30) | Operator APPROVE on the exact compose diff. No agent edits Docker/compose without it |
| Eval/bench thresholds (known gaps eval/eval-pipeline, eval/benchmarks) | `lanes/l-eval-ci.md`, `EVIDENCE.md`, D6 | OPEN, measure mode only | After tonight's first deep-plan apply (§7), record its run id in `EVIDENCE.md`; the owner signs thresholds; then a closure lane edits `tests/contracts/test_known_gaps.py` (D5: one closure PR at a time) |
| otel/SLO (known gap observability/otel-traces) | `lanes/l-trace.md` (D4); SLO spec: UNKNOWN, none found in the pack | HELD | Master GATE. l-trace's CEG part is specified; span emission and org telemetry are not |
| Neo4j Enterprise 5.7+ in production | `.claude/rules/system-state.md` Pending Operator Actions | Operator action | Operator upgrades the production Neo4j. Until then, relationship evidence sync fails closed |
| KGE / HopRAG | `docs/PARKED_SUBSYSTEMS.md` | PARKED (CEG-KGE-PARK, 2026-11-14) | A new operator decision recorded there, then `PARKED_SUBSYSTEMS_ENABLED=True` |

## 5. Decisions

- **D1–D37 and M1–M16** are recorded, with question, answer, who and time, in
  [`../DECISIONS.md`](../DECISIONS.md). That file is canonical.
- **D24–D40 and M9 (DEPLOY)**: the machine ledger is reproduced verbatim in §9. **D38–D40 are only in
  that ledger**, not in `DECISIONS.md`:
  - **D38** (2026-12-01 20:14Z, CEG CTO): #631 default ON. The D33 condition was met; the auditor ran
    both multi-process halves.
  - **D39** (20:21Z, CEG CTO): D35 was wrong. gitleaks in the org-required `org-ci.yml` blocks #626. A
    clean replacement PR (#636) generates the throwaway Neo4j password at job start.
  - **D40** (20:47Z, CEG CTO): non-required GitGuardian and Quality Gate reds on #636 are accepted. The
    ready line waits for mergeable_state clean or unstable.
- **M16** (operator 2026-12-01 via master): BOTH guards, CEG's flag default ON. The original deploy-order
  sentence is superseded by option A (§6). Both points are recorded in `DECISIONS.md` (additive
  correction note).
- **Answers given this session, not in either ledger:**
  - The #630 companion form is "option A: boot check as is".
  - #630's before/after test counts are accepted as PR comment 7325729299.
  - l-semgrep-ceg false positives: "(A) read `Settings.model_fields['neo4j_password'].default`".
  - "Ready line the moment CI is green and the audit passes. A head that moved only by a pure merge of
    main needs no re-audit; prove it with `git merge-tree`." This is the master's cycle-time directive,
    21:22Z.

## 6. Pending operator items, findings and hazards

**Pending operator items** (none executed by agents; the operator executes deploys):

1. **Two-writer go-live (M16), recommended order: option A.** Valid only once both guards are merged and
   deployed: CEG #639 (done) and EIE #455 + L5-GUARD.
   1. EIE #455 + L5-GUARD, on a CEG already running the guard.
   2. CEG's four flags (`SYNC_PROVENANCE_PRECEDENCE_ENABLED`, `SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED`,
      `SYNC_WRITER_NODE_PROVENANCE={"odoo-plasticos-sync":"observed","enrichment-engine":"enriched"}`,
      `SYNC_ENRICHED_EXTENSION_CAPTURE_ENABLED`).
   3. Odoo sync to shadow, then live.

   Option B (CEG flags first) gets every pre-#455 EIE enrichment refused `line_provenance_absent`. EIE
   marks that `failed_terminal` after one attempt, so the enrichments are dropped and need a
   re-convergence run. See [`../deploy-checklist-two-writer.md`](../deploy-checklist-two-writer.md).
2. **`L9_GATE_SIGNING_KEY_IDS`** in staging/prod, after Gate moves to ed25519 signing (GATE-KEY-01). CEG
   refuses to start in staging/prod until it is set.
3. **Eval/bench threshold sign-off** by the owner, after the first measured deep-plan run.
4. **Neo4j Enterprise 5.7+** in production.
5. **Remote score** for an approved tenant (`REMOTE_SCORE_ENABLED`): reviewed spec plus Gate consumer
   policy.

**Open findings and hazards:**

- **Flags-off residual.** A pre-#455 EIE row has no enriched marker, so the guard does not refuse it. On
  a flags-off CEG it is still accepted last-write-wins, can overwrite Odoo's observed values, and its
  keyed line delete has no provenance filter. Option A's ordering closes this, not code. Witnessed by
  `tests/integration/test_plasticos_flag_matrix_witness.py::test_flags_off_enriched_row_overwrites_observed_values_and_deletes_observed_lines_today`,
  now pinned flag-off, with the after form beside it.
- **Gate rails turn red by design.** Seam a1 (`test_bidirectional_seam.py:135-152`) and the docker rail
  `flows/eie_to_ceg` (`scripts/eie_egress_probe.py:36`) turn red in the default configuration once EIE
  ships #455 and CEG runs the guard. The Gate CTO is taking the test-intent change to the master.
- **The Gate four-cell acceptance run against CEG main is NOT RUN this session.** The master cancelled it
  for wind-down. Any CEG work it surfaces is unscoped.
- **EIE retry behaviour.** Until EIE's L5-GUARD carve-out ships, EIE classifies any sync failure packet
  as RETRYABLE: 8 attempts, 2 s doubling, capped at 300 s. The source is an EIE CTO code-read; there is
  no runtime proof.
- **Auditor note N18** (non-blocking): the `_sync` helper in
  `tests/integration/test_sync_provenance_precedence.py` binds the writer from `rows[0]`. That is
  correct for every current call; a future multi-writer batch in that file would need it changed.
- **`.l9/cto-mode/decisions.json` lacks M16.** M16 is recorded in `DECISIONS.md` and in the pool record
  (A1, `decisions: ["M16"]`).

## 7. Tonight's #636 deep-plan measure job

`.github/workflows/deep-plan.yml` gained the job `Release measure` (#636). It is gated on the `admit` job
and on mode `apply`, and the workflow is `workflow_dispatch` only. That makes it NOT RUN until the
scheduled nightly apply that l9-ci-core dispatches.

**The first run should show:**

- `Release measure` green beside `deep`;
- two artifacts, `ceg-release-eval` (`release_eval_receipt.json`) and `ceg-release-benchmark`
  (`release_benchmark_receipt.json`), each `"mode": "measure"` with `thresholds: null`. The benchmark
  receipt records `GITHUB_RUN_ID`, the sha and the workflow.

No metric value can fail the run.

**What the result means.** A red is a setup or execution failure (D34): runner exit 2, no receipt, or a
missing artifact. In that case Core keeps the last good SHA, and a CEG lane must fix the job. A green
gives the run id for `EVIDENCE.md` and the owner's threshold sign-off. The known gaps eval/eval-pipeline
and eval/benchmarks stay OPEN until the sign-off and a closure lane.

## 8. How a cold CTO resumes

1. Read [`../START_HERE.md`](../START_HERE.md), [`../LANES.md`](../LANES.md),
   [`../DECISIONS.md`](../DECISIONS.md) and this file.
2. Confirm main and the open PRs with `gh api repos/Quantum-L9/Cognitive.Engine.Graphs/pulls?state=open`.
3. Run nothing from §4 without a master GATE. Read the Gate four-cell result and tonight's deep-plan
   apply first.

## 9. Machine ledgers, verbatim

`.l9/cto-mode/` is local and untracked. These are the files as they stood at hand-off. They contain no
secrets: the only credential-like words in them describe throwaway CI Neo4j passwords, not values.

### `.l9/cto-mode/campaign.json`

```json
{
  "campaign": "LAST-MILE-MATCHING-2026-11-30",
  "checkin": {
    "cadence_min": 10,
    "last_digest": "sha256:f41be3dcdf7e6c546edd737f9e06cb8b8c1b07050464d46e402a17a7888d0b6b",
    "last_tick_at": "2026-12-01T21:18:58Z"
  },
  "cto_session": "session_013kCcgPNSU367e6rbpkdiEM",
  "grants_permission": false,
  "pool": [
    {
      "agent": "A1",
      "decisions": [
        "M16"
      ],
      "lane": "l-unlive-contract-refusal",
      "prs": [
        639
      ],
      "session": "session_013kCcgKr7VaCs1wow7ji63w",
      "state": "stood-down"
    },
    {
      "agent": "A2",
      "lane": "l-flagsoff-witness",
      "prs": [],
      "session": "session_013kCcgNCn1rtEsfUaKxPypw",
      "state": "stood-down"
    },
    {
      "agent": "A3",
      "lane": "l-system-state",
      "prs": [
        640
      ],
      "session": "session_013kCcgKAKayo3xPmLeEbW9q",
      "state": "stood-down"
    },
    {
      "agent": "AUD",
      "lane": "l-audit",
      "prs": [],
      "session": "session_013kCcgPggaaDBr5K8B1yYgF",
      "state": "stood-down"
    },
    {
      "agent": "A4",
      "lane": "l-semgrep-ceg",
      "prs": [],
      "session": "session_013kCcgNKCy8r8H9JDW5D5p1",
      "state": "stood-down"
    }
  ],
  "repos": [
    "Quantum-L9/Cognitive.Engine.Graphs"
  ],
  "schema": "l9.cto-campaign/v1",
  "train": null,
  "updated_at": "2026-12-01T23:37:56Z"
}
```

### `.l9/cto-mode/decisions.json`

```json
{
  "decisions": [
    {
      "answer": "A",
      "answered_at": "2026-12-01T16:42:03Z",
      "asked_at": "2026-12-01T16:42:01Z",
      "id": "D24",
      "note": "master CTO ANSWER 2026-12-01T16:40Z; condition 1 replaced: key is a pure function of (canonical outbound bytes, key of the last emission CEG SENT for that obligation); equal to stored pending bytes => stored pending key reused unchanged; else sha256(canonical bytes || previous sent key), empty previous key on first emission. Condition 2 stands. No wire change; D rejected. Acceptance (a)-(d) tests first.",
      "options": [
        {
          "key": "A",
          "text": "reuse stored pending_key on byte-identical canonical outputs, else sha256(canonical bytes || previous SENT key)"
        },
        {
          "key": "B",
          "text": "chain accepted_key only"
        },
        {
          "key": "C",
          "text": "per-obligation emission epoch in preimage"
        },
        {
          "key": "D",
          "text": "wire supersedes field"
        },
        {
          "key": "E",
          "text": "document limitation"
        }
      ],
      "question": "l-obl-key #622 Q1: obligation key derivation so a reverted findings set (A->B->A) never reuses an earlier key",
      "recommended": "A",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "ON",
      "answered_at": "2026-12-01T16:42:05Z",
      "asked_at": "2026-12-01T16:42:04Z",
      "id": "D25",
      "note": "master CTO ANSWER 2026-12-01T16:40Z; remove off-pinning test and 'awaits a cross-CTO decision' comment; FEATURE_GATES.md and .claude/rules/feature-flags.md state default True and that the first emission per obligation after deploy re-keys once (deploy note in ready line)",
      "options": [
        {
          "key": "ON",
          "text": "default True in this PR (spec, M11)"
        },
        {
          "key": "OFF",
          "text": "keep False, activation as operator act"
        }
      ],
      "question": "l-obl-key #622 Q2: graph_inference_content_key_enabled default",
      "recommended": "ON",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "A",
      "answered_at": "2026-12-01T16:59:45Z",
      "asked_at": "2026-12-01T16:59:42Z",
      "id": "D26",
      "note": "CEG CTO 2026-12-01T17:05Z; test defect (encodes old default), assertion-only change, no other open lane owns those files",
      "options": [
        {
          "key": "A",
          "text": "widen lane paths by tests/unit/test_graph_inference_trigger.py and tests/unit/test_graph_inference_handlers.py; update those assertions to the default-on form (flag-off form stays covered by test_flag_off_sends_todays_bytes_under_todays_key)"
        },
        {
          "key": "B",
          "text": "same widening, pin flag off inside those two tests"
        }
      ],
      "question": "l-obl-key #622 Q3: D25 default-on breaks two out-of-lane unit tests asserting the flag-off provenance format",
      "recommended": "A",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "A",
      "answered_at": "2026-12-01T16:59:49Z",
      "asked_at": "2026-12-01T16:59:47Z",
      "id": "D27",
      "note": "CEG CTO 2026-12-01T17:05Z; fix in #622 behind graph_inference_content_key_enabled (default on per D25) so flag off keeps #599 behaviour; tests first incl. flag-off unchanged; master informed, may override",
      "options": [
        {
          "key": "A",
          "text": "return same_findings only when no later emission is outstanding (pending_findings_digest absent or equal to accepted digest), else emit (new chained key per D24); gated by graph_inference_content_key_enabled"
        },
        {
          "key": "B",
          "text": "separate lane"
        },
        {
          "key": "C",
          "text": "known limitation"
        }
      ],
      "question": "l-obl-key #622 Q4: decide() returns same_findings when findings return to the accepted set while a later emission (B) is outstanding unconfirmed/partial, so the revert is never sent (pre-existing since #599)",
      "recommended": "A",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "A",
      "answered_at": "2026-12-01T17:24:52Z",
      "asked_at": "2026-12-01T17:24:49Z",
      "id": "D28",
      "note": "CEG CTO 2026-12-01T17:27Z; refines D27's outstanding test, lane-local, no stored-field or wire change",
      "options": [
        {
          "key": "A",
          "text": "flag on: outstanding = last_sent_key set and != accepted_key (survives no_findings); legacy rows keep pending-digest test; flag off unchanged"
        },
        {
          "key": "B",
          "text": "stop clearing pending fields on no_findings under flag"
        },
        {
          "key": "C",
          "text": "corrective emission on no_findings (EIE retraction contract)"
        }
      ],
      "question": "l-obl-key #622 Q5: a no_findings evaluation clears pending_findings_digest, hiding an outstanding emission from D27 (CodeRabbit 4757974446)",
      "recommended": "A",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "C",
      "answered_at": "2026-12-01T17:24:57Z",
      "asked_at": "2026-12-01T17:24:54Z",
      "id": "D29",
      "note": "CEG CTO 2026-12-01T17:27Z; ordering gap is not from the key chain; fix needs engine/state.py (out of lane) or a wire sequence (cross-repo) -> CTO-QUESTION to master",
      "options": [
        {
          "key": "A",
          "text": "fix inside #622"
        },
        {
          "key": "C",
          "text": "not in #622; record as finding, answer+resolve thread pointing to a tracking issue; fix direction escalated to master"
        }
      ],
      "question": "l-obl-key #622 Q6: per-obligation deliveries can reach EIE out of order (independent tasks per delivery; pre-existing since #599, flag on or off; CodeRabbit 4758052478)",
      "recommended": "C",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "A",
      "answered_at": "2026-12-01T17:49:29Z",
      "asked_at": "2026-12-01T17:49:27Z",
      "id": "D30",
      "note": "CEG CTO 2026-12-01T17:52Z; rotating would defeat receiver idempotency, the only protection against a duplicate after a crashed sender",
      "options": [
        {
          "key": "A",
          "text": "lease TTL = delivery timeout + margin (spec states the number from settings); takeover keeps the same wire idempotency key (no rotation), so a duplicate send after takeover is deduplicated by Gate/EIE"
        },
        {
          "key": "B",
          "text": "rotate key on takeover"
        }
      ],
      "question": "l-obl-order O2: claim lease TTL, and whether a takeover after a possible send rotates the wire key",
      "recommended": "A",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "A",
      "answered_at": "2026-12-01T17:50:43Z",
      "asked_at": "2026-12-01T17:50:41Z",
      "id": "D31",
      "note": "master 2026-12-01T17:50Z. Rule in precedence order: (1) bytes equal stored pending bytes -> stored pending key; (2) bytes equal last sent bytes -> last_sent_key; (3) otherwise sha256(canonical bytes || last_sent_key), empty on first emission. last_sent_outputs digest stored beside last_sent_key, written in the same statement that records the send. Tests first: A sent unconfirmed, B pending never sent, back to A -> key_A, no second intake; A -> B(sent) -> A -> new key distinct from key_A and key_B; digest survives process restart and a no-findings write; flag off unchanged byte for byte. Spec states new stored fields; none on the wire.",
      "options": [
        {
          "key": "A",
          "text": "also reuse last_sent_key on last-sent-bytes equality (stored last_sent_outputs digest)"
        },
        {
          "key": "B",
          "text": "keep D24, accept duplicate intake"
        }
      ],
      "question": "l-obl-key R1: content returns to the last SENT bytes while a different pending was never sent",
      "recommended": "A",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "YES",
      "answered_at": "2026-12-01T17:50:48Z",
      "asked_at": "2026-12-01T17:50:45Z",
      "id": "D32",
      "note": "master 2026-12-01T17:50Z; acceptance test; sentence in deploy note",
      "options": [
        {
          "key": "YES",
          "text": "only new emissions (changed content or no stored pending key); identical resend of pre-deploy pending/unconfirmed keeps stored key"
        },
        {
          "key": "NO",
          "text": "all emissions re-key"
        }
      ],
      "question": "l-obl-key R4: scope of D25 one-time re-key after deploy",
      "recommended": "YES",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "A",
      "answered_at": "2026-12-01T17:50:52Z",
      "asked_at": "2026-12-01T17:50:50Z",
      "id": "D33",
      "note": "master 2026-12-01T17:50Z; lane l-obl-order APPROVED as specified (spec at 55e9de8e). Default ON only if the multi-process test reproduces the defect with flag off and proves ordered non-overlapping sends with it on, on the PR head, and the auditor confirms both halves ran; if reproduction cannot be made deterministic, ship default OFF and return to master. 'Does NOT guarantee' (crash-after-send, network reordering after send) also in PR body. Dispatch after #622 merges.",
      "options": [
        {
          "key": "A",
          "text": "default ON in lane PR, conditional"
        },
        {
          "key": "B",
          "text": "off until proven"
        }
      ],
      "question": "l-obl-order O1: graph_inference_delivery_ordering_enabled default",
      "recommended": "A",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "A",
      "answered_at": "2026-12-01T17:51:57Z",
      "asked_at": "2026-12-01T17:51:54Z",
      "id": "D34",
      "note": "master 2026-12-01T17:51Z relaying l9-ci-core CTO (l9-ci-core docs/nightly-deep-consumer-contract.md DC:48,50,51,53-55,62-64; tools/nightly_apply.py NA:229). Core judges run conclusion only and reads only display_title/head_sha/conclusion; no wall-time ceiling from Core. Spec states the measured-value vs setup-failure distinction; tests prove both. If the first nightly turns the deep run red for a reason outside CEG -> CTO-QUESTION, never continue-on-error.",
      "options": [
        {
          "key": "A",
          "text": "second job in deep-plan.yml gated on mode=apply and admission job, no continue-on-error; setup/execution failure fails the run (Core retries the sha); measured values never fail (measure-only, thresholds unsigned); run-name byte-identical; cancel-in-progress stays false"
        },
        {
          "key": "B",
          "text": "advisory job with continue-on-error"
        }
      ],
      "question": "L-EVAL-CI EC1/EC2: deep-plan placement and failure semantics of release eval/benchmark measure steps",
      "recommended": "A",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "B",
      "answered_at": "2026-12-01T18:12:22Z",
      "asked_at": "2026-12-01T18:12:20Z",
      "id": "D35",
      "note": "CEG CTO 2026-12-01T18:15Z; same literal at deep-plan.yml test-deep job on main; non-required checks; avoids PR churn; A2 discards feat/l-eval-ci-r2 unpublished",
      "options": [
        {
          "key": "A",
          "text": "republish as clean replacement PR, close #626"
        },
        {
          "key": "B",
          "text": "merge #626 as is (squash); literal is the throwaway Neo4j service-container password already used by the existing deep-plan job on main, not a credential"
        }
      ],
      "question": "L-EVAL-CI #626: gitleaks/Security Scanning (non-required) flag the CI service-container literal l9-test-password in branch history commit 4da4241",
      "recommended": "B",
      "state": "superseded",
      "superseded_by": "D39",
      "supersedes": null
    },
    {
      "answer": "C",
      "answered_at": "2026-12-01T18:12:27Z",
      "asked_at": "2026-12-01T18:12:25Z",
      "id": "D36",
      "note": "CEG CTO 2026-12-01T18:15Z; precedent #616/#618/#614 merged by master with size policy red; compaction would churn an about-to-be-audited head",
      "options": [
        {
          "key": "A",
          "text": "compact ~110 lines"
        },
        {
          "key": "B",
          "text": "split into stacked child"
        },
        {
          "key": "C",
          "text": "no restructure; non-required check, as for the L10 stack (#616/#618 merged with it red)"
        }
      ],
      "question": "l-obl-key #622: Enforce PR Policies (non-required) fails on reviewable size (+1107 > 1000) after D31/D32 tests",
      "recommended": "C",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "C",
      "answered_at": "2026-12-01T18:51:57Z",
      "asked_at": "2026-12-01T18:51:55Z",
      "id": "D37",
      "note": "master 2026-12-01T18:51Z: engine/boot.py APPROVED for exactly this check. Conditions: (1) pure helper in engine/config/settings.py; boot.py only calls it beside the init_schema loop, no reordering, no new I/O; (2) refuses ONLY in the proven-unsafe half-configuration; shipped defaults + line_provenance domain still boot (test), half-config refuses naming flag and domains (test); (3) PR body reviewer focus lists which production configurations now refuse; if the deployed configuration is one -> CTO-BLOCKER, operator decision; (4) no flag default changes; the 5 resync-identity tests get the flag in the fixture, assertions unchanged; (5) loader withholding rejected. #630 witness ships with or ahead of the fix (CTO call: with the fix).",
      "options": [
        {
          "key": "C",
          "text": "fail at startup via pure settings helper called from engine/boot.py beside init_schema loop"
        },
        {
          "key": "L",
          "text": "loader admission withholds domain"
        }
      ],
      "question": "l-p22-provenance-marker: precedence ON + writer-scoped OFF + domain declaring line_provenance (witness #630: cross-writer delete possible)",
      "recommended": "C",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "DEPLOY",
      "answered_at": "2026-12-01T19:44:27Z",
      "asked_at": "2026-12-01T19:44:25Z",
      "id": "M9",
      "note": "operator 2026-12-01 via master. Writer map odoo-plasticos-sync->observed, enrichment-engine->enriched set by the deployment. CEG deliverables: (1) deploy-checklist-two-writer.md kept current with #630 and l-obl-order; (2) the startup refusal for half-configurations (#630). No default flips; no ruling on unmapped writers under an empty map. Authorises no deploy or production config change (operator's own action). Checklist gains a final section 'what the operator sets, in order' with env var, value and the startup refusal each wrong combination produces.",
      "options": [
        {
          "key": "DEPLOY",
          "text": "engine defaults stay OFF; the production deployment sets the flags and the writer map"
        },
        {
          "key": "DEFAULT",
          "text": "flip engine defaults on"
        }
      ],
      "question": "How the two-writer path becomes live in production",
      "recommended": "DEPLOY",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "A",
      "answered_at": "2026-12-01T20:14:23Z",
      "asked_at": "2026-12-01T20:14:21Z",
      "id": "D38",
      "note": "CEG CTO 2026-12-01T20:15Z; D33 condition met (auditor ran both multi-process halves at 2e32a636); widening limited to test fakes' fixture/assertion lines; re-audit at the final head confirms both halves again",
      "options": [
        {
          "key": "A",
          "text": "widen lane by those fake files, assertion/fixture lines only (as D26); ship default ON"
        },
        {
          "key": "B",
          "text": "ship OFF, return to master"
        }
      ],
      "question": "l-obl-order #631: default-on (D33, both witness halves confirmed by auditor at 2e32a636) breaks unit test fakes outside lane paths",
      "recommended": "A",
      "state": "answered",
      "supersedes": null
    },
    {
      "answer": "A",
      "answered_at": "2026-12-01T20:21:13Z",
      "asked_at": "2026-12-01T20:21:11Z",
      "id": "D39",
      "note": "CEG CTO 2026-12-01T20:25Z; D35 was wrong: gitleaks runs inside the org-required workflow (ruleset 21895545 'workflows' org-ci.yml), so #626 is blocked; scan scope is the PR commit range 58ea7226..head, so only a clean history clears it; never bypass",
      "options": [
        {
          "key": "A",
          "text": "clean replacement PR from current main: new measure job generates its throwaway Neo4j password at job start (e.g. from github.run_id), no new literal in any commit; close #626 as superseded"
        },
        {
          "key": "B",
          "text": "keep #626"
        }
      ],
      "question": "L-EVAL-CI #626 blocked: org workflows rule requires Organization CI (Core) (org-ci.yml), whose gitleaks job fails on l9-neo4j-password-assignment at deep-plan.yml:383 in PR-range commit 4da4241e",
      "recommended": "A",
      "state": "answered",
      "supersedes": "D35"
    },
    {
      "answer": "C",
      "answered_at": "2026-12-01T20:47:45Z",
      "asked_at": "2026-12-01T20:47:42Z",
      "id": "D40",
      "note": "CEG CTO 2026-12-01T20:50Z; ready line only once GitHub reports mergeable_state clean or unstable (not blocked) with Organization CI (Core) and Analyze green; if GitHub still blocks, revisit with B",
      "options": [
        {
          "key": "A",
          "text": "dashboard false-positive marking"
        },
        {
          "key": "B",
          "text": "third replacement with NEO4J_AUTH none"
        },
        {
          "key": "C",
          "text": "accept; neither is required (main ruleset 21895545 requires only Analyze (central Core) and the org-ci.yml workflow, whose gitleaks passes)"
        }
      ],
      "question": "L-EVAL-CI #636: GitGuardian (app check, 3 incidents on the generated measure-job password in 16d99cb) and Quality Gate (ci-quality.yml, red only via GitGuardian) fail",
      "recommended": "C",
      "state": "answered",
      "supersedes": null
    }
  ],
  "grants_permission": false,
  "schema": "l9.cto-decisions/v1"
}
```
