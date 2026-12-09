<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaigns]
tags: [campaign, eie-ceg-conv-12-08-26, ceg-profile-combined, lane-report]
owner: engine-team
status: active
/L9_META -->

# REPORT — CEG-PROFILE-COMBINED lane

Campaign: `eie-ceg-conv-ceg-profile-combined` · Program: "CEG combined activation-profile witness covers the
envelope and withdrawal flags" · Repository: `Quantum-L9/Cognitive.Engine.Graphs`

## Lane spec

### Objective

> Extend the combined profile witness and the runbook's Verification section to include those four flags,
> keeping the byte-identical rollback check (all flags off reproduces the baseline response). No scoring change
> and no production file change. The witness enables every listed flag together and asserts the response
> contract; the rollback check still asserts byte identity; the module collects; the unit suite stays green; an
> unavailable Neo4j is reported, not hidden. Standing constraints: preserve the architecture (one authoritative
> SemanticSpec compiled into a native CEG DomainSpec and a native EIE cartridge; each engine keeps its own
> contract, validation and responsibilities; no domain-specific logic hardcoded in either generic engine). Stay
> inside the declared paths. No skipped, xfail, deleted or weakened test; no scoring change; no edit to
> Dockerfile, compose, .env, deploy/, infra/ or .github/workflows/.

### Write paths

- `docs/runbooks/match-intelligence-profile.md`
- `tests/fixtures/match_profile/**`
- `tests/integration/test_match_intelligence_profile.py`

### Acceptance

- **AC-TASK-001** — "The witness enables every listed flag together and asserts the response contract; the
  rollback check still asserts byte identity; the module collects; the unit suite stays green; an unavailable
  Neo4j is reported, not hidden."
- **AC-TASK-002** (this report) — "Report carries the spec and the Hosted receipt section."

## Change made

Two files, test and documentation only — no scoring change and no production code change.

`docs/runbooks/match-intelligence-profile.md`:

- The "what the witness shows" list now names the four previously omitted behaviours: the contract-form
  response envelope (#13), the withdrawal pair (`RELATIONSHIP_WITHDRAWAL_ENABLED` + #12), and the conflict
  carrier (#14, `conflicting_evidence` / `contested`).
- The profile table is renumbered: `MATCH_RESPONSE_CONTRACT_ENVELOPE_ENABLED` moves from #12 to #13, and
  `MATCH_CONSUMER_CONFLICTING_EVIDENCE_ENABLED` is added as #14.
- The Verification section documents the specific witnesses that assert each of the four behaviours.
- The Rollback section now lists defaults `False` for #1–#8 and #10–#14, `True` for #9, and records the
  off-state behaviour of the withdrawal pair, #13 and #14.

`tests/integration/test_match_intelligence_profile.py`:

- Adds `ENVELOPE_KEYS` and a `_contract_request()` helper to send the known match in contract form.
- Adds the four flags to `PROFILE`: `match_response_contract_envelope_enabled`,
  `relationship_withdrawal_enabled`, `withdrawn_edges_excluded_enabled`, and
  `match_consumer_conflicting_evidence_enabled`.
- Adds two new tests: `test_a_contract_form_response_carries_the_envelope` and
  `test_a_withdrawn_edge_stops_admitting_its_candidate`.
- Extends `test_the_whole_profile_returns_every_documented_field` with `conflicting_evidence: []` and
  `contested: false` assertions, and asserts the gate-excluded diagnostic row is not annotated.
- Extends `test_rollback_is_byte_identical_to_a_run_that_never_enabled_it` to assert no
  `conflicting_evidence`, no `contested` contribution key, and no envelope keys with the profile off.

## Tests and their result before and after the change

### Before

At the campaign base (`main` `d5493ec9`), the module `tests/integration/test_match_intelligence_profile.py`
combined 11 match-intelligence flags in one real-Neo4j witness and collected 5 tests. It omitted the
contract-response envelope, the withdrawal pair, and `match_consumer_conflicting_evidence_enabled`. No
separate pre-change validation run is recorded by this campaign; the change added test and documentation
only, so the pre-change unit suite is the green `main` baseline.

### After

Recorded in this campaign's TASK-001 verification receipt (`PASSED_LOCAL`):

| Command | Result | Evidence |
| --- | --- | --- |
| `python -m pytest --collect-only -q -p no:cacheprovider tests/integration/test_match_intelligence_profile.py` | PASS (exit 0) | 7 tests collected: 5 existing plus 2 new |
| `python -m pytest -q -p no:cacheprovider tests/unit -m unit` | PASS (exit 0) | unit suite green; only pre-existing skips and one pre-existing xfail, none introduced by this change |
| `ruff check tests/integration/test_match_intelligence_profile.py` | PASS (exit 0) | All checks passed |

## Hosted receipt

CI on the PR head is UNKNOWN until it runs. Local validation passed for this lane, but the hosted CI status
of the PR head is UNKNOWN until the CI pipeline actually runs against it.
