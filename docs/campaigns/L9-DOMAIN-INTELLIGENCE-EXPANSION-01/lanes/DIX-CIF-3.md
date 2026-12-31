<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-intelligence-expansion-01, lane-spec, ci-findings]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-CIF-3: scanner findings and suite runs

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01

Brief-SHA256: beca582d09624d683c3ddb95168740130f282caa8fa67def07b9395e251bcf43

The CTO supplied this digest with the brief. This is the last part of lane DIX-CIF, stacked on
[DIX-CIF-2](DIX-CIF-2.md). The sources and the rules of the reader are in [DIX-CIF-1](DIX-CIF-1.md).

## Objective

Add the other two kinds of fact beside failing jobs, and keep the three apart.

| Label | One per | Says |
|---|---|---|
| `ScannerFinding` | code scanning alert in one of the sink's `l9-central/` categories; key: repository and alert number | open, closed or set aside, by the alert's own state on the default branch |
| `SuiteRun` | Analyze receipt; key: run, attempt, leg and repository | what one run at one revision ended with. Evidence of that run, never a current state |

`RAN_FOR` leads from a `SuiteRun` to its repository. These names, too, are proposals to the owner of `l9-ops`.

## When an alert is closed

GitHub turns an alert to `fixed` when a later upload of its category does not hold it. An incomplete scan does that too,
so the state alone closes nothing here. The newest analysis of the category until the fix must be shown complete. All
of this must hold for it, at one revision:

1. The sink's leg for this repository finished before the read, and its upload step succeeded. Core runs that step only
   when none of the scanners failed.
2. Code scanning holds an analysis of the category on the default branch, sent while that leg ran, with an empty `error`.
3. For a Semgrep instance, Core's aggregate says that the instance completed at that revision.
4. That leg ended after the alert was fixed.

If a failed or unproven analysis stands between a complete one and the fix, nothing is closed: it may be what turned
the alert to `fixed`.

`CLOSED_AT` then names the revision and the analysis. Otherwise the finding stays as it was last stated, and is counted.
A dismissed alert is set aside: it does not count, and nobody says that it is gone.

## Acceptance criteria

U is `tests/unit/test_lower_ci_findings.py`; G is `tests/integration/test_l9_facts_ci_findings.py`, on Neo4j Enterprise
with every engine flag at its default.

| # | Criterion | Shown in |
|---|---|---|
| AC-3 | An incomplete, failed or missing scan closes nothing | U `test_an_incomplete_failed_or_missing_scan...` (19 cases), `test_a_fixed_alert_closes_on_a_complete_scan...` (5 cases), `test_an_alert_that_a_later_incomplete_upload...`, `test_the_newest_complete_analysis...`, G `test_a_scanner_finding_closes_only...` |
| AC-5 | No assurance verdict is lowered; an input that carries one gives the same facts, and it is counted | U `test_an_assurance_verdict_is_accepted...` |
| AC-6 | No message, path or log of an alert or receipt becomes a property | U `test_no_text_of_a_finding...` |
| AC-10 | Three kinds stay three; a suite that passed closes no failing job | U `test_the_three_kinds...`, G `test_three_kinds_of_fact...` |
| AC-4, AC-8 | As in the earlier parts, now with all three kinds in the input | U `test_the_same_reads_in_any_order...`, G `test_plasticos_answers_are_equal...` |

## Decisions

- **An assurance verdict is removed before anything else reads the input,** wherever it stands in it. The facts and
  their evidence references are therefore the same with and without it.
- **A receipt's `result`** is Core's own statement about one run and is kept as `outcome`. It is not an assurance
  verdict. A receipt has no time, so it counts only beside the recorded run of the same attempt.
- **Rule ids and hidden names.** A rule id of a Semgrep instance may come from a repository's own rulepack, so an
  `owner/name` in it needs proof; without it the run is refused. The rules of Core's other scanners are fixed and
  public, and some of their ids have that form (`actions/code-injection`), so they are kept.
- **Security items are not lowered.** They regroup alerts, and the alert is the fact.
- **Status words.** They are those of the fact status contract v1, pinned at
  `docs/campaigns/l9-domain-operationalization-01-12-26-26/lanes/CEG-PACK-CURRENTNESS.md`, commit
  `b86f8b6dacb71304a0d737bfec92ed1bfb7e8580`. A row without any status is shown as "not known", never as confirmed.

## Known limits

- No real answer of code scanning was ever read: this session got HTTP 403 and took no other route. The fields are those
  that GitHub documents and Core reads, and this part is proven on synthetic data only. Before anyone relies on it, it
  needs one check on a real answer.
- An alert that an incomplete scan turned to `fixed` stays as last stated, also when later complete scans do not find
  it. Whether GitHub then moves the time of the fix was not observed.
- GitHub does not document what `error` of an analysis can hold. Anything but an empty text counts as not complete.
- The aggregate names a revision and no run. That it belongs to the leg beside it rests on who recorded the read.
- Known vulnerabilities of dependencies have no alert and are not covered.
