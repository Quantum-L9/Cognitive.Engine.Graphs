<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, proof, prereg]
owner: engine-team
status: active
/L9_META -->

# Pre-registration: does the graph save work on questions that cross repositories?

**Status: PROPOSED.**

Nothing has been run. Three things must happen before any arm runs, in this order:

1. An auditor freezes this folder at one commit and records the sha256 of each file in the verdict.
2. The operator's admission is recorded, as a separate decision, in a commit that changes only the status line.
3. The master gives the word to run.

After the freeze only the status line may change. Any other change makes a new pre-registration, back at step 1. The
earlier result, "no demonstrated leverage"
([S4R-RESULT](../../ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4R-RESULT.md)), stands. It is not rescored.

What is written later is kept outside this folder, in `docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/proof-runs/`:
`BUILD.jsonl`, the file whose commit names the model, and the runs, where a missing answer is an empty text because null
stops `score.py`.

Beside this text: 20 repositories at fixed commits ([CORPUS](CORPUS.jsonl)), 12 [questions](QUESTIONS.jsonl), the exact
[prompts](PROMPTS.jsonl), a [key](KEY.jsonl) of 57 items with its [check](key_check.py), and the [scoring and decision
rule](score.py), [tried on invented data](trial/). Where this text and a program differ, the program wins.

## 1. Hypothesis

**H-X.** On engineering questions whose answers lie in several repositories, an agent that can also ask the graph beats
an agent that reads and searches, and beats one that also searches the published packets the graph is built from. It beats
each of them in at least one of two ways, with the build included in the tokens:

- **by cost:** correctness at most 0.05 lower, at most 0.70 times the tokens, and fewer tokens on at least 6 of the 8
  questions;
- **by quality:** correctness at least 0.10 higher, at most 1.05 times the tokens, and higher correctness on at least 3 of
  the 8 questions.

Either way it makes no more unsupported statements and at most 1.05 times the tool calls, and the control questions show
neither harm nor the same saving. `leverage` in section 5 means exactly this, and **every other outcome refutes H-X**,
except `not measured`, which decides nothing.

**Where the gain should come from.** The graph answers "who refers to this" with file and line in one call. An agent
without it must search every repository and read what it finds. If that is the cause, the gain appears on questions that
cross repositories and not on questions about one file.

## 2. What the earlier trial got wrong, and what changes

| Earlier trial | Here |
|---|---|
| 15 questions in one run. Every arm spent 223k to 240k tokens, so one question's saving could not show | One question a run, in a fresh context |
| Most answers needed facts the graph did not hold | Eight questions cross repositories, and section 3 says how much of each answer the graph can hold. Four controls are outside it on purpose |
| Free-text answers, judged by a person | Answers are rows of four fields, scored by a program |
| Two readings of a wrong line number, which moved five answers | One rule: the value is within two lines of the cited line, or the row counts against the answer |
| True facts missing from the key had to be judged | Each question asks for a complete list under a stated rule, and the key was checked complete under that rule |
| Field names and scores showed which arm had answered | No field or value outside the source can count, and none is shown to a reader (section 6) |
| Build tokens unknown | Metered from the freeze. A step without a number rules out a positive result |
| Overlapping ranges made a comparison "inconclusive", which equal answers almost always do | No such outcome. What does not meet the rule is no demonstrated leverage |

## 3. Questions

None is an earlier question (Q1 to Q15) or a rewording of one. The five questions measured on the staging graph on
2026-12-31 (Cursor-Governance #2501) are known, so none is used: no question asks who depends on `l9-ci-core`, the
semantic compiler, a birth template or `.github`, or who provides a kind of capability.

"Graph" is my reading of pack `l9-ops` 0.9.0 and its lowering at CEG `974f13e`. I did not ask the graph.

| Id | Decision it stands for | Items | Graph | Why |
|---|---|---|---|---|
| J1 | Change the inputs of a shared workflow | 4 | full | Workflow references are lowered with file and line. The pinned commit is read from that line |
| J2 | Untangle two repositories that check each other out | 5 | full | Checkouts are lowered with file and line |
| J3 | Retire a repository | 4 | partial | Three checkouts are held. The binding file is not |
| J4 | Carry a fix through two rings of consumers | 4 | partial | A git dependency and a checkout are held. Two vendored `file:` dependencies are not |
| J5 | Publish a minor release | 3 | partial | Two git dependencies are held. A version pin from a package index names no repository |
| J6 | Respond to a compromised third-party action | 7 | none | The action's owner is not a described repository |
| J7 | Triage an advisory for a transitive dependency | 3 | none | Lock file contents are not lowered |
| J8 | Withdraw a published release | 2 | partial | The checkouts are held. The commit is written elsewhere in the same file |
| S1 to S4 | Add a caller to a workflow; turn on what a tool leaves off; prepare a node's environment; wrap a command | 4, 7, 10, 4 | none | Controls: one file each |

- **Only the graph can answer: 0.** Every item is a line in a file that every arm can read. A question only one arm can
  answer would measure access, not leverage.
- **The graph cannot answer: 6 of 12.** Four are the controls, which test the cause and never count towards the claim.
  Two (J6, J7) are among the eight that count: they are common decisions that cross repositories, and leaving them out
  would pick the questions to suit the graph.
- **Limits.** The key names public repositories only. The questions say "literally" because a checkout that computes its target
  cannot be read from the file. `.github` and `l9-graphiti-memory` are public but outside the corpus: this lane may use neither.

## 4. Arms and runs

- **Arm A** reads and searches the 20 checkouts.
- **Arm B** is A, with search of the published packets of the same repositories at the same commits. It has C's evidence
  without the graph, because a gain over A alone could come from the packets.
- **Arm C** is A, with the graph built from the same packets as B.
- **Runs.** 3 arms, 12 questions, 3 runs each: 108. An arm has 24 runs on the questions that count. In the earlier trial it
  had three in all, and one arm moved by 0.041 between two trials with nothing changed.
- **Order.** Three rounds, each with every arm and question once, so that a slow hour does not fall on one arm. The item id
  of a run is `<arm>-<question>-<round>`, for example `C-J4-2`. It is not the field `item` of the key. Each round runs in
  ascending order of the sha256, in hex, of the UTF-8 string `dix-prf-v1-order:<item id>`.
- **Same for every arm.** The model and its settings, named in a commit before the first run; the prompt, whose sha256 is
  recorded for each run; at most 25 tool calls, after which the harness asks for the answer. An unreadable answer scores 0.
- **Repeats.** A run is repeated once, and only for a recorded fault of the harness: a tool that did not start, a wrong
  prompt, a lost connection, or a compacted context. If it still has no result, the outcome is `not measured`.

**Entry conditions.** All must hold, or no arm runs:

1. The three steps at the top are done, and `key_check.py --corpus` prints `OK`.
2. Packets exist for exactly the 20 commits, and B and C use the same ones, digest for digest.
3. The graph reads back equal to what was lowered from them. Pack version, pack digest and CEG commit are recorded.
4. `packets` and `graph` work as the prompt says. `graph --help` states what an answer leaves out, for any question.
5. The contamination check of section 6 is clean.
6. The harness reports input tokens (cached ones included) and output tokens for each model request.

## 5. Scoring and decision

**Scoring.** A row is matched when repository, path and value equal a key item and the value stands within two lines of
the cited line. Every other row is unsupported, one with a path that cannot exist included. Precision is matched /
(matched + unsupported), recall is matched / key items, and correctness of a run is their F1. For each arm and question the
median of the three runs is used. An arm's correctness is the mean of those medians.

**Tokens of a run.** Input and output of its last model request, less arm A's input at the first request of the same
question. This is what the run added to its context, with the longer prompts of B and C charged and the fixed start left out.

**Claim rule.** C must beat A, and C must beat B, on the eight J questions. The conditions and bands are those of H-X.

- 0.05, 0.10, 0.70 and 1.05, and "no more unsupported", are the earlier trial's values, not lowered.
- Six of eight: a few large savings may not carry the result. The graph holds nothing for two of the eight, so seven could
  be out of reach before the start. Chance alone gives six in 37 of 256 cases (14%), so this only supports the 0.70.
- Three of eight: one question alone can move the average by 0.125.

The controls can only take a claim away. If C's correctness on them is more than 0.05 below A's, the graph does harm. If C
uses at most 0.70 times A's tokens on them, build left out, the graph cannot be the cause, because it holds nothing there.

**Outcomes.** `leverage`, `no demonstrated leverage`, or `not measured`. A result for one question or one arm is never
called leverage. Wall time is reported and decides nothing: it mostly measures the load of the model service.

**Cost of building.** From the freeze, every step that makes something an arm uses gets a line in `BUILD.jsonl`: step,
arms, tokens, tool calls, wall time and machine time. That covers preparing the checkouts, changes to the pack or the
lowering, the packets, the load, the read-back, the wrappers, and every repair.

- A step's tokens are charged to every arm that uses its result, A included, and spread over 300 questions: 1/300 is added
  to each question. 300 is the earlier limit, 20 uses of a 15-question set.
- A step without a token count leaves the cost of its arms unknown, whichever arm it is. No comparison can then be decided,
  so `leverage` is impossible. A step that no agent performs is recorded as 0 tokens.
- The engine, the pack and the lowering as they stand at the freeze are not included, and their tokens are UNKNOWN. A
  positive result is therefore worded "given an engine and a pack that already exist".

## 6. Custody and blinding

The key is public from the first push, for the auditor and for anyone. It is in plain text because an auditor cannot check
a digest, and a copy outside the repository would be lost. I wrote it, and I change no pack, adapter or engine in this
campaign. The builder of the graph may not open this folder before the runs are done, and says so in writing; the check
below does not rely on that. The arms never see it:

- Every checkout is older than this folder and has no remote. The CEG commit is the one this branch started from. The
  packets and the graph describe the same 20 commits and nothing later.
- An arm runs in a container with the corpus read-only, no credentials, no memory connector, and no network except the
  model service.
- The key's first line holds a marker word. A transcript with that word or this folder's path in it voids the whole trial.

**How the graph is kept from being fitted to the key.** Before the runs, `key_check.py --diff` reads every change made
since the freeze to the pack, the lowering, the packet tooling and the two wrappers, and names each key path, key value or
question that an added line holds. The auditor judges each hit. One that the work did not need for another recorded reason
stops the trial.

**Blinding.** A program scores, so no judgement can lean towards an arm. Until the verdict is committed, people see only
the output of `blind` in `score.py`: rows of the four fields whose value stands in the source at the cited place. A field
name, score, id or status that only the graph produces is not in the source, so it cannot pass. Each answer carries a
number and not its arm: the numbers 1 to 108 follow the ascending sha256, in hex, of `dix-prf-v1-blind:<item id>`, with the
item id of section 4. Anyone can compute that list, so it guards against seeing an arm by accident and hides nothing from
someone who looks it up. Transcripts, costs and rows that did not pass stay closed until then.

## 7. What I expect

I expect `no demonstrated leverage`, and put the chance of `leverage` at about one in ten.

- One or two `rg` calls over local checkouts find most of these answers. A real session often lacks such checkouts.
- The graph gives a place to look. The value still has to be read from the file, which is a second step.
- On two of the eight questions the graph has nothing, and asking it costs tokens. If C loses both, it must save on every
  one of the other six. J2 and J4 are its best chances, because their answers join several references.

**What a negative result stops.** The claim, in any wording, that the graph saves an agent work on finding where things are
referenced. Work on the L9 domain whose only reason is that saving, including continuing the harvest of `l9-org-r` for it.
A third attempt with these questions: another attempt needs a new hypothesis, new questions and a new key.

**What it does not stop.** The decision that CEG owns current-state facts (DECISION-WORLD-MODEL-OWNERSHIP, section 0), which
does not rest on savings. Uses not measured here: sessions without local clones, facts over time, records in no repository.

A positive result authorizes no release, sync or flag. It allows one sentence: the claim, its scope, and the build wording.
