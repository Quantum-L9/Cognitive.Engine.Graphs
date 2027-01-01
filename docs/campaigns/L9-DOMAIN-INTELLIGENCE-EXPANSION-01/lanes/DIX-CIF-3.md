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
- **A bare name counts too.** In the four fields of free text (job name, rule id, scanner instance, workflow file) the
  name of a hidden repository without its owner is found as a whole word, in any letter case and after any separator.
  The run knows the names that its reads name in fields of their own or were asked for. The text is withheld, or the
  workflow left out, and counted. A repository called `tests` therefore costs the job names with that word, no read.
- **One last look at everything that is written.** `require_public_names` searches every text of the payloads and
  the manifest, from which the command's output comes, for a repository that the run does not prove public, also
  inside an address or a key and in any letter case, and refuses the run without naming it. Before it, each field
  has its own rule: a job name is withheld; a workflow, or a called workflow whose run is in such a repository, is
  left out; a workflow path must be a file in `.github/workflows/`. The forms that hold a word pair and no name are
  listed in one place, `_FORMS`. A refusal over a wrong path or option repeats what the caller typed.
- **Proof of a public name is decided once per run.** What one read met, in an open or a closed item, and could
  not prove public, or an answer in it denies, no read of the run names, in any order. One name stays: the
  repository that a read is about, which that read proves, is named there as its own home even if another read has
  no answer about it. If an answer denies it, the run is refused. The finding stays, and a withheld job name is
  counted once per item. The price: one read without an answer about a shared workflow's repository leaves that
  workflow out of the whole run, so the feed must ask about every repository it meets. It is counted.
- **Security items are not lowered.** They regroup alerts, and the alert is the fact.
- **Status words.** They are those of the fact status contract v1, pinned at
  `docs/campaigns/l9-domain-operationalization-01-12-26-26/lanes/CEG-PACK-CURRENTNESS.md`, commit
  `b86f8b6dacb71304a0d737bfec92ed1bfb7e8580`. A row without any status is shown as "not known", never as confirmed.

## Known limits

- A bare name that no read of the run names in a field of its own is not known to be a repository, and is written. So is
  a name that is spelled differently (`hidden client` for `hidden-client`), joined to other letters, or an owner alone.
  No real data and no feed while this limit is open, unless the master accepts it.
- No real answer of code scanning was ever read: this session got HTTP 403 and took no other route. The fields are those
  that GitHub documents and Core reads, and this part is proven on synthetic data only. Before anyone relies on it, it
  needs one check on a real answer.
- An alert that an incomplete scan turned to `fixed` stays as last stated, also when later complete scans do not find
  it. Whether GitHub then moves the time of the fix was not observed.
- GitHub does not document what `error` of an analysis can hold. Anything but an empty text counts as not complete.
- The aggregate names a revision and no run. That it belongs to the leg beside it rests on who recorded the read.
- Known vulnerabilities of dependencies have no alert and are not covered.
