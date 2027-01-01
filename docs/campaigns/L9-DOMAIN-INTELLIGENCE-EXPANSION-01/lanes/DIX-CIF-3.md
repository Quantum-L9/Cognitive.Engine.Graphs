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

## Evidence and complete readings, per edge type

This covers the edges of all three parts. A family is the one published source whose rows state the edge; the rule that
only a complete reading of a family can say anything about an absence is that of `CEG-PACK-CURRENTNESS`.

| Family | Read from | A complete reading would be |
|---|---|---|
| `remediation-items` | `GET /repos/{r}/issues?state=all` | every page answered 200 in one read |
| `code-scanning` | `GET /repos/{r}/code-scanning/alerts` | every page answered 200 in one read, for all states, on the default branch |
| Analyze receipts | `l9-core-analyze-receipt.json` in a run's artifacts | none exists: artifacts expire, and a receipt speaks for its own run only |

**No reading is shown complete today.** A read document does not say how many pages there were, and the reader does not
check it. So a missing row makes a finding `unconfirmed` at most, and nothing is ever withdrawn. To retire anything, the
read format would first have to state that a list was read to its end, and how. An absence in a complete list would then
show only that the producer's list no longer holds the record, not that the failure ended.

| Edge | From | Family | What must be read for the row | What a missing row says |
|---|---|---|---|---|
| `OPEN_AT` | `JobFailure` | `remediation-items` | the item, open, with Core's marker and an accepted creator | this read did not state it open |
| `OPEN_AT` | `ScannerFinding` | `code-scanning` | the alert, open, in an `l9-central/` category on the default branch | the same |
| `CLOSED_AT` | `JobFailure` | `remediation-items` | the item, closed as completed by an accepted creator | not shown closed |
| `CLOSED_AT` | `ScannerFinding` | `code-scanning` | the alert, `fixed`, and the complete scan described above: leg, analysis and, for Semgrep, the aggregate | not shown closed; a `fixed` alert without that proof is counted |
| `SET_ASIDE_AT` | `JobFailure` | `remediation-items` | the item, closed as not planned by an accepted creator | not shown set aside |
| `SET_ASIDE_AT` | `ScannerFinding` | `code-scanning` | the alert, dismissed | not shown set aside |
| `FOUND_IN`, `RECORDED_AS` | `JobFailure` | `remediation-items` | any item that gives one of its three rows above | nothing: no finding is lowered without both |
| `FOUND_IN`, `RECORDED_AS` | `ScannerFinding` | `code-scanning` | any alert that gives one of its three rows above | nothing, as above |
| `RAN_IN`, observed | `JobFailure` | `remediation-items` | the open item, whose job and workflow reproduce its key | workflow not known: not proven, or of a repository not proven public |
| `RAN_IN`, inferred | `JobFailure` | `remediation-items`, with the recorded run | the same item, and its run naming exactly one called workflow | workflow not known: the run is missing, or names none or several |
| `RAN_FOR` | `SuiteRun` | Analyze receipts, with the recorded run | the receipt, with revision, result and leg, and the run of the same attempt | nothing about the suite: not run, not published and expired look alike |

`OPEN_AT`, `CLOSED_AT`, `SET_ASIDE_AT` and `RAN_IN` belong to one read and carry its time. `FOUND_IN`, `RECORDED_AS`
and `RAN_FOR` are the same in every read and carry none: they do not say that a finding is current.

## Decisions

- **An assurance verdict is removed before anything else reads the input,** wherever it stands in it. The facts and
  their evidence references are therefore the same with and without it.
- **A receipt's `result`** is Core's own statement about one run and is kept as `outcome`. It is not an assurance
  verdict. A receipt has no time, so it counts only beside the recorded run of the same attempt.
- **Rule ids and hidden names.** An `owner/name` in a rule id needs proof. A repository's own rulepack may name
  anything, so without proof the run is refused. The rules of Core's other scanners are fixed and public, and some have
  that form (`actions/code-injection`): the words they are made of are listed in `RULE_WORDS`. An id of theirs with
  another word is withheld and counted once per finding; the finding stays.
- **The names of hidden repositories** are kept out as [DIX-CIF-2](DIX-CIF-2.md) says, here also in rule ids, scanner
  instances and the workflow of a suite run. Receipts and the leg and aggregate of a scan teach the run names too.
- **Proof of a public name is decided once per run.** What one read met, in an open or a closed item, and could
  not prove public, or an answer in it denies, no read of the run names, in any order. So one read without an answer
  about a shared workflow's repository leaves that workflow out of the whole run, counted: the feed must ask about
  every repository it meets. A read's own repository stays named; an answer that denies it refuses the run.
- **Security items are not lowered.** They regroup alerts, and the alert is the fact.
- **Status words.** They are those of the fact status contract v1, pinned at
  `docs/campaigns/l9-domain-operationalization-01-12-26-26/lanes/CEG-PACK-CURRENTNESS.md`, commit
  `b86f8b6dacb71304a0d737bfec92ed1bfb7e8580`. A row without any status is shown as "not known", never as confirmed.

## Known limits

- **Names that no rule finds** in a text of free words. The likelihood is the auditor's judgment from the job names of 20
  public repositories, not a measurement. Rule ids of a repository's own rulepack and workflow files can hold the same.

  | Form in a job name | Likely? |
  |---|---|
  | The bare name of a hidden repository that the run names nowhere else | Yes |
  | Its name spelled differently (`hidden client`) | Yes, about as often |
  | The owner alone, or a short form of it | Yes, most often; harmless where the owner is public |
  | Owner and name with another separator, named nowhere else; or the name joined to other letters | Rare |
  | A private word that is no repository: a client, a host, a person | Cannot be excluded |
  | A name computed at run time, from a matrix or an input | Unknown: the files do not show it |

  **Since DIX-CIF-JOBNAMES** a job name and a rule id of a repository's own rulepack are written only if the caller's
  list `allowed` (`--allow`) holds exactly that text. The list is empty by default and no entry is delivered. What is
  left out is counted; the finding, its state and its workflow stay. What the caller lists is the caller's judgment: the
  rules above still apply to it, and the forms in the table are not found in it. A text with a character that the tool
  does not write, such as `Build & test`, or with more than 200 characters, stays out even when it is listed. It is
  counted too, and that holds for a rule id of a central scanner as well.

  **Entry condition for real data and any feed.** Every line must be met:

  | Condition | State |
  |---|---|
  | Job names only from a list the caller allows | Met |
  | A repository's own rule ids only from that list | Met |
  | The same for workflow file names | **Open.** The file name is part of the workflow's id, so leaving it out removes the workflow that failures share |
  | The same for the scanner instance of a repository's own rulepack (`consumer-<name>`) | **Open.** Found in this lane: its name is free text too |
  | One check of a real code scanning answer | **Open**, see below |
  | The master's word | **Open** |
- No real answer of code scanning was ever read: this session got HTTP 403 and took no other route. The fields are those
  that GitHub documents and Core reads, and this part is proven on synthetic data only. Before anyone relies on it, it
  needs one check on a real answer.
- An alert that an incomplete scan turned to `fixed` stays as last stated, also when later complete scans do not find
  it. Whether GitHub then moves the time of the fix was not observed.
- GitHub does not document what `error` of an analysis can hold. Anything but an empty text counts as not complete.
- The aggregate names a revision and no run. That it belongs to the leg beside it rests on who recorded the read.
- Known vulnerabilities of dependencies have no alert and are not covered.
