<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-setup

## Objective

make setup survives a non-3.12 host python3

## Decisions

master approval (M2)

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

Repo.mk (repo-setup), tools/deps/install_locked.sh, tests/unit/test_install_locked.py

## Acceptance & required tests

Failing reproduction on a non-3.12 python3 host; fix in Repo.mk/install_locked.sh only; test catches the regression.

## Dependencies

None recorded.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

#602, head 1ed6e93a51e0999ea176fcff69f8bccd3465069c, proof run 46540739176; merged 96880139.
