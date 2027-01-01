<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-intelligence-expansion-01, lane-spec, ci-findings]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-CIF-2: failing jobs in the graph, and the workflow they share

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01

Brief-SHA256: beca582d09624d683c3ddb95168740130f282caa8fa67def07b9395e251bcf43

The CTO supplied this digest with the brief. This is the second part of lane DIX-CIF, stacked on
[DIX-CIF-1](DIX-CIF-1.md), which holds the sources, the rules of the reader and its decisions.

## Objective

Load failing jobs into a graph through the engine's own `sync` action, and name the workflow that failures share.

## The shared surface

`RAN_IN` leads from a `JobFailure` to a `CiWorkflow`, `workflow:<owner>/<name>/<path>`. Two failures with an edge to one
workflow share a surface. The edge says nothing about why either failed.

| The workflow is named by | The edge is |
|---|---|
| The item's own key: the job and workflow in its body reproduce it, by the rule Core uses to make it | `observed` |
| The run: the job belongs to a called workflow, and the run names exactly one (`referenced_workflows`) | `inferred`, with lower confidence |
| A run that names several, or none | absent, and counted |

A body that does not reproduce its key gives no job name and no workflow; the finding itself stays. A leg of a Core
nightly keeps Core's key and Core's workflow wherever it ran.

A job name may name only repositories that the same read proves public. Any `owner/name` in it counts, whoever the
owner is. Without proof the name is withheld and counted; the finding stays, open or closed, and the run goes on. A
workflow of such a repository is left out and counted. No message names it.

## No hidden name in any output (DIX-CIF-LEAK)

Audit finding DIX-CIF-3-C1: the `source_ref` of `RAN_IN` was the address of a run, also when the run's repository
was not proven public. Such a called workflow is now left out and counted. A workflow path must be a file in
`.github/workflows/`, since any other text could hold a name.

`require_public_names` then searches every text of the payloads and the manifest, from which the command's output
comes, also inside an address or a key and in any letter case. If it finds a repository that some read of the run
was asked for and could not prove public, or that no read proves, it refuses the run and names nothing. A
repository that a read is about is proven by that read, unless another read's answer denies it. The forms
that hold a word pair and no name are listed in one place, `_FORMS`. A refusal over a wrong path or option repeats
what the caller typed. Since DIX-CIF-3 a workflow that some read cannot prove is left out of the whole run and
counted before this check, so it no longer stops the run.

A bare name counts too (DIX-CIF-NAMES). In a job name and in the name of a workflow file, the name of a hidden
repository without its owner is found as a whole word, in any letter case and after any separator. The run knows the
names from its visibility answers, its run records and the items of accepted creators; an issue that anyone else wrote
teaches it nothing. The job name is withheld, or the workflow left out, and counted; the finding stays. A hidden
repository called `tests` therefore costs the job names with that word, and no read.

What is still written is listed in [DIX-CIF-3](DIX-CIF-3.md#known-limits).

## The pack

[`l9-ci-facts`](../../../../tests/fixtures/l9_facts/ci_findings/l9-ci-facts/spec.yaml) is a test fixture, separate from
`l9-ops`. Labels and edges are proposals to the owner of that pack: `CiObservation`, `CiRecord`, `CiWorkflow`,
`JobFailure`; `OPEN_AT`, `CLOSED_AT`, `SET_ASIDE_AT`, `FOUND_IN`, `RECORDED_AS`, `RAN_IN`.

| Direction | Asks |
|---|---|
| `open_failures` | which jobs were last stated failing |
| `failures_on_workflow` | which of them run in this workflow |
| `shared_workflows` | in which workflows do jobs of two or more repositories fail |

They leave out a failure last stated closed by a scoring dimension with a hard limit. That dimension reads what the
producer last stated, not whether the fact is confirmed: `confirmed` and `unconfirmed` are read from the stored
observations. How `l9-ops` should ask this is its owner's choice.

## Acceptance criteria

U is `tests/unit/test_lower_ci_findings.py`; G is `tests/integration/test_l9_facts_ci_findings.py`, on Neo4j Enterprise
with every engine flag at its default.

| # | Criterion | Shown in |
|---|---|---|
| AC-1 | Three open findings; the shared workflow is the common surface of exactly the first two; no word about cause | G `test_three_open_failures...`, U `test_a_shared_workflow_is_the_surface...`, `test_a_called_workflow_that_the_run_does_not_name_alone...` |
| AC-2 | One node over two nights that says since when | G `test_one_failure_on_two_nights...` |
| AC-4 | Nights loaded in either order, or again, leave the same graph | G `test_nights_loaded_in_any_order...` |
| AC-7 | A job name or a workflow of a repository not proven public is not kept, and no message names it | U `test_a_job_name_with_an_unproven_pair...` (open and closed), `test_a_job_name_that_names_a_hidden...`, `test_a_called_workflow_of_a_hidden...` |
| AC-8 | Loaded through `sync` under a separate pack; PlasticOS answers and content equal before and after | G, the whole file; `test_plasticos_answers_are_equal...` |

Left for the last part: AC-5, scans under AC-3, and the three kinds under AC-10.

## Known limits

- A job name with another word pair of the form `a/b`, such as a platform, is withheld too: nothing tells it from a
  repository, and a wrong guess would publish a name. The finding then shows its item but not its job.
- Core's rule for the key and its two leg names are restated in the tool with their origin. If Core changes them, jobs
  and workflows are no longer named, and that is counted; no wrong name is given.
- The graph tests need Neo4j. The pull request's required checks run on plain runners, so they are run by hand and by
  the repository's deep test plan.
