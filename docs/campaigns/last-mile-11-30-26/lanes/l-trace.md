<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, lane-spec]
owner: engine-team
status: active
/L9_META -->

# Lane spec: l-trace

## Objective

Trace-root continuity: CEG never starts a second root (#441 CEG part)

## Decisions

D4

## Scope & non-goals

Scope: the objective above, limited to the exclusive write paths below. Non-goals: the campaign non-goals in ../CAMPAIGN_CONTRACT.md.

## Exclusive write paths

chassis/handler_registration.py, chassis/chassis_app.py, engine/config/settings.py, docs/FEATURE_GATES.md, .claude/rules/feature-flags.md, tests/unit/test_trace_root_continuity.py, tests/unit/test_node_app.py (1 line), tests/contracts/test_known_gaps.py (otel span assertion only)

## Acceptance & required tests

Flag trace_root_continuity_enabled default on (off restores uuid4 roots); both audit paths keep inbound trace_id; legacy /v1/execute assigns+logs+returns X-Trace-ID only when none supplied; otel probe xfails only on real span emission.

## Dependencies

l-rbac-2 runs after l-trace.

## Merge method

Squash by the master, on a ready-to-merge line naming PR, full head, proof run, tree and this spec path; integration = `Analyze (central Core)` on a head containing then-current main; closure PRs (`tests/contracts/test_known_gaps.py`) serialized (D5).

## PR & status

#597, head 8cf54c1b50049a9fedc5ba7a437e5b7831704e31, proof run 46537999158; merged 5e56820f. Open: otel gap stays open on span emission (org telemetry node).
