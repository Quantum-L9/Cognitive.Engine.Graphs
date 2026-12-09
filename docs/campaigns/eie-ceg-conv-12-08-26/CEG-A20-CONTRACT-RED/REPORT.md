<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, eie-ceg-conv-12-08-26, lane-report, ceg-a20-contract-red]
owner: engine-team
status: active
/L9_META -->

# CEG-A20-CONTRACT-RED — lane report

Campaign `eie-ceg-conv-12-08-26`, lane `CEG-A20-CONTRACT-RED`, repository
`Quantum-L9/Cognitive.Engine.Graphs`. The lane spec below is reproduced verbatim from the
campaign source (`CAMPAIGN_SOURCE.yaml`, intended drop path
`docs/campaigns/eie-ceg-conv-12-08-26/CEG-A20-CONTRACT-RED/CAMPAIGN_SOURCE.yaml`).

## Lane spec

### Objective

> Make test_a20 assert the current #707 contract exactly as implemented on main: a request with no entity_ref is accepted; a request with a malformed entity_ref is refused; a request with a wrong contract_version is refused; each a separate assertion checking the refusal reason, with the implementing function cited in the test docstring. This is a test defect; production code does not change.

### Write paths

Included:

- `tests/integration/action_graph/test_consumer_contract_real_graph.py`
- `docs/campaigns/eie-ceg-conv-12-08-26/CEG-A20-CONTRACT-RED/REPORT.md`

Excluded (out of scope):

- `.github/workflows/**`
- `.l9/**`
- `Dockerfile`
- `docker-compose.yml`
- remote mutation, push, PR, merge, release, deploy
- `engine/**`

### Acceptance

- AC-TASK-001: test_a20 encodes the #707 contract read from main; the test module collects; the unit suite stays green; if Neo4j is unavailable in the container the integration run limitation is reported, not hidden.
- AC-TASK-002: Report carries the spec and the Hosted receipt section.
- GATE-001 pass criteria:
  - Every task is complete with its declared validation passing.
  - Admission evidence binds the target repository revision.
  - No remote mutation was attempted by the campaign.

## Change made

One file changed, `tests/integration/action_graph/test_consumer_contract_real_graph.py`
(+42 / −5), in `test_a20_contract_request_lowers_to_facts_direction_and_top_n_only`.

Before, `test_a20` asserted the pre-#707 consumer contract in which `entity_ref` was
required: it expected a `contract_version` refusal from `admit_payload(MatchResponse, ...)`
and an `entity_ref` refusal from `MatchCandidate.model_validate(...)`.

After, `test_a20` encodes the #707 CONTRACT-ENVELOPE contract as three separate assertions,
each checking its own refusal reason:

1. A request with **no `entity_ref`** is accepted, and the admitted candidate row reads the
   field back as `None`.
2. A request with a **malformed `entity_ref`** is refused, naming `entity_ref`.
3. A request with a **wrong `contract_version`** is refused, naming `contract_version`.

The test docstring cites the implementing function: `MatchResponse`/`MatchCandidate`
validation in `engine/models/payloads.py`, admitted through `admit_payload`. Production code
does not change; this is a test-only defect fix.

## Tests and results before and after the change

Before: `test_a20` asserted the pre-#707 contract in which `entity_ref` was required, and the
campaign's evidence requirement EVID-001 records the failure state — "CEG main d5493ec has a
red Deep plan for three days ... PR #707 (b0295b9) made a missing entity_ref accepted, a
malformed entity_ref refused, and kept the wrong contract_version refusal. PR CI runs only
-m unit, so pull requests do not see it."

After, the lane's local validation (recorded in the TASK-001 verification receipt) was green:

- `python -m pytest --collect-only -q -p no:cacheprovider tests/integration/action_graph/test_consumer_contract_real_graph.py` — PASS, exit 0, 18 tests collected. Collect-only, so `test_a20`'s body was not executed against a live Neo4j graph.
- `python -m pytest -q -p no:cacheprovider tests/unit -m unit` — PASS, exit 0, 100% of the unit suite (SKIPPED dormant packs and a missing `rg`, one pre-registered XFAIL; no failures). This command does not execute the integration module.
- `ruff check tests/integration/action_graph/test_consumer_contract_real_graph.py` — PASS, exit 0, "All checks passed!".

## Hosted receipt

CI on the PR head is UNKNOWN until it runs.
