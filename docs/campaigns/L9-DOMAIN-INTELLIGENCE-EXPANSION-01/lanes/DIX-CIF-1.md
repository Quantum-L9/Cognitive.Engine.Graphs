<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaign]
tags: [campaign, l9-domain-intelligence-expansion-01, lane-spec, ci-findings]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-CIF-1: failing jobs from Core's remediation items

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01

Brief-SHA256: beca582d09624d683c3ddb95168740130f282caa8fa67def07b9395e251bcf43

The CTO supplied this digest with the brief. The brief describes lane DIX-CIF, which is split by behaviour so that each
pull request can be read whole (CTO directive DIX-SIZE-CIF). This part reads failing jobs. Later parts, stacked on it,
load the facts into a graph and name shared workflows, and read scanner findings and suite runs.

## Objective of the whole lane

An offline reader that turns what Core (`Quantum-L9/l9-ci-core`) and CI Debt Intelligence already publish into graph
facts, so that the graph can answer: what is broken now, where, since when, and which failures share a surface?

[`tools/lower_ci_findings.py`](../../../../tools/lower_ci_findings.py) fetches nothing, sends nothing and decides nothing
that a producer decided. It runs nowhere yet: no feed, no deployment and no served pack.

## Sources

Checked on 2026-12-31 at Core `9c9f77a` and Debt Intelligence `c514d74`. The table covers the whole lane.

| Source | Published? | What it contains | Usable today? |
|---|---|---|---|
| Remediation items, kind `run` | Yes, as issues of the repository concerned | One issue per failing job: marker with kind and key, job, workflow, run; opened and closed by the producer | **Yes, read by this part.** Real items of two public repositories were lowered inside the build container |
| Remediation items, kind `security` | Yes, as issues | Groups of open alerts per scanner and rule, and known vulnerabilities of dependencies | **Not lowered.** The alert is the fact. A dependency vulnerability has no alert, so it is **not covered** |
| Code scanning alerts and analyses | Yes, through GitHub's API with a permission of its own | State per alert, and one analysis per category and upload | **Unknown.** This session got HTTP 403 and took no other route |
| Record that a scan was complete | In parts | The sink leg's upload step, the analysis of that category, and for Semgrep `l9.core-instance-aggregate/v1` in the run's artifacts | **Yes, all parts together.** No single record covers every category, and the artifacts expire |
| Analyze receipts, `l9.core-analyze-receipt/v4` | Yes, as run artifacts | What ran at one revision and how it ended; no time of its own | **Yes**, with the recorded run beside it |
| A run's `referenced_workflows` | Yes, public API | The reusable workflows a run called, with their revision | **Yes**, when it names exactly one |
| Core's shadow evaluation | Yes, as run artifacts | Assurance verdicts, advisory | **Never lowered** |
| Debt Intelligence defense packs | Yes, one signed release | One candidate rule; no place, time or occurrence | **Nothing to lower.** It holds no finding |
| Debt Intelligence recurrence and co-occurrence reports | No | The code and schemas exist; no report is published | **Not available** |

Core's artifacts can hold data of private repositories. They are treated as private: none is in this repository, and
every test input is synthetic. Debt Intelligence replaces names with pseudonyms on purpose; nothing here joins them back.

## The facts of this part

`JobFailure` is one remediation item of kind `run`; its key is the repository and the item's own key. Around it stand
`Repository` (`repo:<owner>/<name>`, as `l9-ops` writes it), `CiObservation` (one read of one source at one time) and
`CiRecord` (the issue, with the time it was opened).

| Edge | Says |
|---|---|
| `OPEN_AT`, `CLOSED_AT`, `SET_ASIDE_AT` | what one read states. Set aside: the producer closed the item as not planned. It does not count, and nobody says that it is gone |
| `FOUND_IN`, `RECORDED_AS` | the repository, and the producer's record |

These names are proposals to the owner of `l9-ops`.

**Order.** A node never changes, and each read adds its own evidence. The newest observation decides what was last
stated, so a late older night cannot replace a newer one.

**Status.** The words are those of the fact status contract v1 in
[CEG-PACK-CURRENTNESS](../../l9-domain-operationalization-01-12-26-26/lanes/CEG-PACK-CURRENTNESS.md), pinned at
`b86f8b6dacb71304a0d737bfec92ed1bfb7e8580`; nothing here depends on its code. A row without any status is shown as
"not known". `confirmed`: the newest read of that repository and source states the finding. `unconfirmed`: that
read does not. A closed finding is a stated fact, not an absence. Nothing is `retired`: no withdrawal row is made.

## Acceptance criteria

All in `tests/unit/test_lower_ci_findings.py`.

| # | Criterion, as far as failing jobs go | Shown in |
|---|---|---|
| AC-2 | The producer's key; one finding over two nights, with first and last observation | `test_one_failure_on_two_nights...` |
| AC-3 | Only the producer's rule closes; a missing item closes nothing | `test_an_item_closed_outside...` (3 cases), `test_an_item_that_a_later_read...` |
| AC-4 | Any order or twice gives identical facts; an older night replaces nothing | `test_the_same_reads_in_any_order...`, `test_an_older_night...`, `test_two_reads_that_contradict...` |
| AC-6 | No text of a finding becomes a property | `test_no_text_of_a_finding...` |
| AC-7 | Not proven public is refused, without the name | `test_a_repository_not_proven_public...` (7 cases), `test_one_answer_that_denies_it...` |
| AC-9 | Per source: published, content, usable | [Sources](#sources) |
| AC-10 | A valid marker with the wrong creator is refused | `test_an_item_with_a_valid_marker...`, `test_another_creator...` |

Left for the later parts: AC-1, AC-5 and AC-8, scans under AC-3, and the three kinds under AC-10.

## Decisions

- **Refusals differ in reach.** A repository that is not proven public stops the whole run. An item of another creator
  is refused alone: anyone may open an issue in a public repository, and it must not be able to stop the reader.
- **The accepted creator** is Core's publishing identity. A repository that runs its own night publishes under another
  login; the caller names it per repository (`--creator OWNER/NAME=LOGIN`), never the input.
- **Reuse.** `canonical`, `sha256`, `LEVEL_CONFIDENCE`, `MAX_BATCH`, `MAX_EVIDENCE_REF` and `MAX_SOURCE_REF` come from
  `tools/lower_topology_packets.py`. Its JSON Lines writer marks its files with another campaign, so it is not used. A
  search of the organization's published repositories found no other reader of these sources.
- **The marker is restated from Core.** If Core changes it, items are left out and counted; none is closed by mistake.

## Known limits

- One edge per finding and read: a failure that stays open for a year of nights has 365. A feed can read less often.
- A finding of a repository that later becomes private stays in a graph that already holds it.
- A repository that is renamed starts new findings.
