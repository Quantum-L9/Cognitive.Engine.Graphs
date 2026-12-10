<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, conv1210, lane-spec, ceg-ratchet]
owner: engine-team
status: active
/L9_META -->

# Lane CEG-RATCHET: disposition the CEG nightly findings ratchet rise (campaign conv1210)

Brief-Kind: builder

## CONTEXT

The CEG nightly findings issue #642 (Core central scan run 48508904847, CEG main c01fd557) reports
Ratchet: fail, 42 open against 41 the night before, with one new finding: code-scanning alert #1197
`actions/unpinned-tag` (medium) in `.github/workflows/nightly.yml`. The master routed it here from
CTO-CI (nightly-sink L1). It is off the critical path. Disposition the actual finding at CEG: fix it, or
record it with an authoritative justification. Never reset or raise a baseline.

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs `.github/workflows/nightly.yml` (pin the unpinned action
reference to a full commit SHA with a version comment, matching the repo's existing pin convention), plus
the lane spec. Read: everything else.
Non-goals: no baseline change, no waiver unless pinning is impossible, no other alerts (the existing
#1083-series are not the rise), and no change to what the workflow does.
Stacking base: origin/main.

## SPEC

- Spec file: `docs/campaigns/conv1210/lanes/CEG-RATCHET.md` (copy this brief into it as the first commit)
- K1: the PR names alert #1197, its rule, file and line, and the action reference that was unpinned, plus
  the commit SHA it is pinned to and how that SHA was verified to be the tag's commit.
- K2: `actions/unpinned-tag` no longer fires on `.github/workflows/nightly.yml` at the PR head (CodeQL
  actions analysis on the PR, or the code-scanning result for the PR ref).
- K3: required CI is green at the PR head; any workflow-lint and sha-pins checks pass.

## Disposition record (2026-12-10)

Disposition: **not pinned; a waiver is proposed in Core's central ledger** (CTO ANSWER 2026-12-10:
"do not pin against Core's contract"). This PR changes no workflow. The waiver is routed to the master
for CTO-CI (owner l9-ci-core), and this record does not add it. Under the brief, K1-K3 assumed the pin.
With no pin, K1 is met by this record, K2 is met only once Core's waiver is live, and K3 applies to
this PR's head.

### The finding

| Field | Value |
|---|---|
| Alert | code-scanning #1197 (CEG) |
| Rule | `actions/unpinned-tag` (medium), category `codeql-actions` |
| First reported | nightly issue #642, Core central scan run 48508904847, CEG main `c01fd5573ac584024d5e62437c9bcf6d69fe7eea` |
| File:line | `.github/workflows/nightly.yml:142` |
| Reference | `uses: Quantum-L9/l9-ci-core/.github/actions/install-consumer-ci@v2` |
| What `v2` resolves to today | `ff4d6c9a11c28db306caf053463a1e8a705a0048` (lightweight tag, `git ls-remote https://github.com/Quantum-L9/l9-ci-core refs/tags/v2`). Recorded, not used. |
| Ratchet effect | `codeql-actions` open 11 -> 12; all counted 41 -> 42; waived 0 |

### Why pinning is not available: the owner's contract

Core (Quantum-L9/l9-ci-core, read at `7a5f8e8379b46bb4f69c422f4f0c62ae5d9431aa`) owns this reference
(L9-OWNER-001):

- `docs/consumer-lint-test.md:7-18`: "``- uses: Quantum-L9/l9-ci-core/.github/actions/install-consumer-ci@v2``
  ... `@v2` is a floating compatibility tag moved only after a human Core pin-file PR, by
  `tools/publish_consumer_ci_tag.sh`. It is **not** a Core release alias ... Its normal consumer use
  is the installer ... Never `@main`."
- `.l9/release-plane.yaml:69-75`: "It is a mutable compatibility tag for the bounded optional consumer
  integration channel and toolchain installer, moved only by tools/publish_consumer_ci_tag.sh after a
  human pin-file PR."
- `docs/release/consumer-integration-channel.md:3-11`: "`refs/tags/v2` is a **mutable compatibility
  tag** ... The tag has one narrowly bounded integration use in addition to `install-consumer-ci@v2`."

CEG already encodes the same rule:

- `tools/check_action_refs.py:50-53`: "The one non-SHA reference: Quantum-L9/l9-ci-core's consumer
  toolchain installer on its v2 channel. Core forbids consumers choosing a Core revision
  (release-plane.yaml, docs/consumer-lint-test.md); a SHA pin would be that."
- `.github/workflows/nightly.yml:136-139` (the comment on the finding's own step).

A SHA pin would freeze CEG's nightly toolchain against future `v2` moves, which the brief rules out
("no change to what the workflow does"). It would also diverge from the identical reference at
`ci-quality.yml:74` (#1093, already in the baseline, out of scope).

### Proposed waiver entry (for Core's `.github/actions/resolve-governance/finding-waivers.yaml`)

Shape per `tools/nightly_sink.py:121-133` (`LEDGER_KEYS`, `SCOPE_KEYS`) and
`tests/governance/test_finding_waiver_ledger.py:25-70`:

```json
{
  "id": "ceg-1197-install-consumer-ci-v2",
  "owner": "Quantum-L9/l9-ci-core (consumer toolchain channel)",
  "reason": "Core contract docs/consumer-lint-test.md:7-18 and .l9/release-plane.yaml:69-75 require consumers to reference install-consumer-ci at the mutable @v2 channel and forbid a consumer-chosen Core revision; CEG .github/workflows/nightly.yml:142 follows that contract (CEG tools/check_action_refs.py:50-53). Alert #1197 actions/unpinned-tag is the contract, not a defect.",
  "created": "2026-12-10",
  "expires": "2027-03-10",
  "scope": {
    "repository": "Quantum-L9/Cognitive.Engine.Graphs",
    "provider_id": "<the SDK finding's provider_id for category codeql-actions>",
    "provider_rule_id": "actions/unpinned-tag",
    "path": ".github/workflows/nightly.yml"
  },
  "fingerprint": "<Finding.fingerprint of #1197 from the run 48508904847 bundle>",
  "source_sha256": "<the finding's source_sha256 from the same bundle>"
}
```

Removal trigger: remove the entry when Core changes the consumer-installer contract (for example, an
immutable release ref for consumers), and pin CEG at that point. Expiry: 2027-03-10. Re-decide then if
the contract still holds.

### Constraints found ambiguous (for CTO-CI and Core)

- `fingerprint`, `source_sha256` and `provider_id` come from the SDK finding bundle of the central
  scan, which this session cannot read (the code-scanning API returns 403 here). They are left for
  Core to fill, not guessed. For reference, the sha256 of `nightly.yml`'s bytes at `c01fd557` is
  `2e94d13135bf3f25bbecf2bfa36eeda6d5ab332a725b1e8c0233201b0acbd5c8`. Whether that is what the SDK
  calls `source_sha256` is UNKNOWN here.
- Applicability: the sink waives an alert only when its key appears in `waived_findings`, built from
  the central SDK bundles (`tools/nightly_sink.py:606-640`, keys `l9-central/<bundle>/`, applied at
  `:1319-1324`). Core must confirm that a `codeql-actions` alert has such a bundle. If not, the
  ledger cannot waive it, and the disposition falls back to Core's code-scanning alert dismissal
  ("won't fix", same reason), which is a Core/CEG security-admin action.
- The identical `ci-quality.yml:74` alert #1093 stays as is (out of scope). Core may waive both with
  one decision.

## PUBLISH

Scoped commits, then `l4_local.py authorize-release`, then `PR_REMEDIATE=0 make pr`
(`make -C "$HOME/.cursor-governance" pr WS="$PWD"`). Write `CTO-STATUS: pr-open <repo>#<n> <head>`, then
ready-to-merge when green.
