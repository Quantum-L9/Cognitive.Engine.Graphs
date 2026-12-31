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

After the freeze only the status line may change. Any other change makes a new pre-registration, which
starts again at step 1.

The earlier result, "no demonstrated leverage"
([S4R-RESULT](../../ceg-domain-neutral-dogfood-12-04-26/lanes/VERIFY/S4R-RESULT.md)), stands. It is not
rescored, and nothing here can change it.

| File | What it fixes |
|---|---|
| [CORPUS.jsonl](CORPUS.jsonl) | The 20 public repositories, each at one commit |
| [QUESTIONS.jsonl](QUESTIONS.jsonl) | The 12 questions |
| [PROMPTS.jsonl](PROMPTS.jsonl) | The exact prompt text of each arm |
| [KEY.jsonl](KEY.jsonl) | The answer key: 57 items, each with repository, path, line and commit |
| [key_check.py](key_check.py) | Checks the key against source, and a builder's change against the key |
| [score.py](score.py) | The scoring rule and the decision rule. Where this text and the program differ, the program wins |
| [trial/test_score.py](trial/test_score.py) | Both rules tried on invented repositories and answers |

## 1. Hypothesis

**H-X.** On an engineering question whose answer lies in several repositories, an agent that can also ask the
graph gives an answer at least as correct as an agent without it, and adds at most 0.70 times the tokens. This
holds against plain reading and search, and against search of the published packets the graph is built from.

**Where the saving should come from.** The graph answers "who refers to this" with file and line in one
call. An agent without it must search every repository and read what it finds. If that is the cause, the saving
appears on questions that cross repositories and not on questions about one file.

**What refutes H-X.** Any outcome of the decision rule in section 5 other than `leverage`. That includes:

- equal answers with a smaller saving;
- a saving against plain search but not against packet search;
- the same saving on the control questions, because then the graph is not the cause;
- a build cost that was not recorded.

## 2. What the earlier trial got wrong, and what changes

| Earlier trial | Here |
|---|---|
| 15 questions in one run. Every arm spent 223k to 240k tokens, so one question's saving could not show | One question a run, in a fresh context |
| Most answers needed facts the graph did not hold | Eight questions cross repositories. For each, section 3 says how much of the answer the graph can hold. Four control questions are outside it on purpose |
| Free-text answers, judged by a person | Answers are rows of four fields, scored by a program |
| Two readings of a wrong line number, which moved five answers | One rule: the value is within two lines of the cited line, or the row counts against the answer |
| True facts missing from the key had to be judged | Each question asks for a complete list under a stated rule, and the key was checked complete under that rule |
| Field names and scores showed which arm had answered | No field or value outside the source can count, and none is shown to a reader (section 6) |
| Build tokens unknown | Metered from the freeze. A step without a number rules out a positive result |
| Overlapping ranges made a comparison "inconclusive", which equal answers almost always do | No such outcome. What does not meet the rule is no demonstrated leverage |

## 3. Questions

None is an earlier question (Q1 to Q15) or a rewording of one. The five questions measured on the staging
graph on 2026-12-31 (Cursor-Governance #2501) are known, so none is used: no question asks who depends on
`l9-ci-core`, the semantic compiler, a birth template or `.github`, or who provides a kind of capability.

"Graph" is my reading of pack `l9-ops` 0.9.0 and its lowering at CEG `974f13e`. It was not tested by asking the
graph.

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
| S1 | Add a caller to a workflow | 4 | none | Control: one file |
| S2 | Turn on what a tool leaves off | 7 | none | Control: one file |
| S3 | Prepare the environment of a node | 10 | none | Control: one file |
| S4 | Wrap a command in a CI job | 4 | none | Control: one file |

**Counts by reach.**

- **Only the graph can answer: 0.** Every item is a line in a file that every arm can read. A question only
  one arm can answer would measure access, not leverage.
- **The graph cannot answer: 6 of 12.** Four are the controls, which test the cause and never count towards
  the claim. Two (J6, J7) are among the eight that count. They are common decisions that cross repositories,
  and leaving them out would pick the questions to suit the graph.

**Limits of the key.**

- It names public repositories only. The rules say "literally" where a checkout computes its target, because
  such a target cannot be read from the file.
- `.github` and `l9-graphiti-memory` are public and are not in the corpus. The first may not be cloned by this
  lane, and the second is out of the campaign's scope.
- J8 has two items and J5 and J7 have three, so one miss moves those questions a lot. The average over eight
  questions and the six-of-eight condition limit what one question can do.

## 4. Arms and runs

| Arm | What it can use |
|---|---|
| A | Read and search the 20 checkouts |
| B | A, and search of the published packets of the same repositories at the same commits |
| C | A, and the graph built from the same packets as B |

B has the same evidence as C without the graph. A saving over A alone could come from the packets.

- **Runs.** 3 arms, 12 questions, 3 runs each: 108. The earlier trial also used three runs, and there one arm
  moved by 0.041 between two trials with nothing changed. Three runs of eight questions give 24 runs an arm in the
  stratum that counts, where the earlier trial had three.
- **Order.** Three rounds. Each round holds every arm and question once, shuffled with the seed
  `dix-prf-v1-round-<n>`, so that a slow hour does not fall on one arm.
- **Same for every arm.** The model, recorded by id; its settings; the prompt text, whose sha256 is recorded for
  each run; at most 25 tool calls. At the limit the harness asks for the answer. A run with no readable answer
  scores 0.
- **Repeats.** A run is repeated once only for a fault of the harness: a tool that did not start, a wrong
  prompt, a lost connection, or a context that was compacted. The fault and the repeat are recorded. If a run still
  has no result, nothing is decided and the outcome is `not measured`. No run is added for any other reason.

**Entry conditions.** All must hold, or no arm runs:

1. The three steps at the top are done, and `key_check.py --corpus` prints `OK`.
2. Packets exist for exactly the 20 commits, and B and C use the same ones, digest for digest.
3. The graph holds what was lowered from them, read back equal. The pack version, its digest and the CEG commit are
   recorded.
4. `packets` and `graph` work as the prompt says. `graph --help` states what an answer leaves out, for any
   question.
5. The contamination check of section 6 is clean.
6. The harness reports input tokens (cached ones included) and output tokens for each model request.

## 5. Scoring and decision

**Scoring.** A row counts as matched when repository, path and value equal a key item and the value stands within
two lines of the cited line. Every other row is unsupported, and there is no third outcome.

- Precision is matched / (matched + unsupported). Recall is matched / key items. Correctness of a run is their F1.
- For each arm and question, the median of the three runs is used. An arm's correctness is the mean of those
  medians over the stratum.

**Tokens of a run.** Input and output of its last model request, less arm A's input at the first request of the
same question. This is what the run added to its context, and it charges arms B and C for their longer prompts. It
leaves out the fixed start that hid differences before.

**Claim rule.** C must beat A, and C must beat B, on the eight J questions. C beats another arm when all of these
hold:

| Condition | Value | Why this value |
|---|---|---|
| Unsupported rows | not more | As in the earlier trial |
| Tool calls | at most 1.05 times | As in the earlier trial |
| and either: correctness at most 0.05 lower | | The earlier "equal" band |
| with tokens, build included | at most 0.70 times | The earlier bar, not lowered |
| and fewer tokens on | at least 6 of 8 questions | A few large savings may not carry the result. The graph holds nothing for two of the eight, so 7 could be out of reach before the start. Chance alone gives 6 in 37 of 256 cases (14%), so this condition only supports the 0.70 bar above it |
| or: correctness higher by | at least 0.10 | The earlier bar |
| with tokens, build included | at most 1.05 times | As in the earlier trial |
| and higher correctness on | at least 3 of 8 questions | One question can move the average by 0.125 alone |

The controls can only take a claim away:

- C's correctness on them is more than 0.05 below A's: no leverage, because the graph does harm.
- C also uses at most 0.70 times A's tokens on them: no leverage, because the graph holds nothing there and cannot
  be the cause.

**Outcomes.** `leverage`, `no demonstrated leverage`, or `not measured`. Results for one question or one arm may
be reported and may never be called leverage. Wall time is reported and decides nothing: with one short question a
run it mostly measures the load of the model service.

### Cost of building

- **From when.** From the freeze, every step that makes something an arm uses gets a line in `BUILD.jsonl`: step,
  arms, tokens, tool calls, wall time and machine time. That covers changes to the pack or the lowering, making the
  packets, the load, the read-back, the wrappers, and every repair.
- **How it counts.** Tokens of a step are charged to each arm that uses its result, spread over 300 questions, and
  added before the ratios are taken. 300 is the earlier limit: 20 uses of a 15-question set. Packets are charged to B
  and to C.
- **A step without a token count makes `leverage` impossible.** A step that no agent performs is recorded as 0 tokens.
- **Not included.** The engine, the pack and the lowering as they stand at the freeze. Their tokens are UNKNOWN. A
  positive result is therefore worded: "given an engine and a pack that already exist".

## 6. Custody and blinding

**Who sees the key, and when.**

| Who | When |
|---|---|
| I, the verifier | From writing it. I change no pack, adapter or engine in this campaign |
| The auditor | From the pull request on |
| Anyone | From the first push: the repository is public, and so is the key |
| The builder of the graph | May not open this folder before the runs are done, and says so in writing. The check below does not rely on that |
| The arms | Never |

**How the arms are kept from it.**

- Every checkout is at a commit older than this folder. The CEG commit is the one this branch started from. No
  checkout holds later commits or a remote.
- An arm runs in a container with the corpus mounted read-only, no credentials, no memory connector, and no network
  except the model service.
- The packets and the graph describe the same 20 commits and nothing later.
- The first line of the key holds a marker word. After each run its transcript is searched for that word and for
  the name of this folder. A hit voids the whole trial, not just the run.

**How the graph is kept from being fitted to the key.** Before the runs, `key_check.py --diff` reads every change
made since the freeze to the pack, the lowering, the packet tooling and the two wrappers. It lists each line that
adds a key path, a key value or a question. The auditor judges each hit. A hit that the work did not need for
another recorded reason stops the trial.

**Blinding.** A program scores, so no judgement can lean towards an arm. People still read answers when they check the
result, so until the verdict is committed they see only this:

- the output of `blind` in `score.py`: rows of the four fields whose value stands in the source at the cited place. A
  field name, score, id or status that only the graph produces cannot pass, because it is not in the source;
- run numbers from a shuffled list. The list's sha256 is committed before scoring, and the list itself after it.

Transcripts, costs and rows that did not pass stay closed until then.

## 7. What I expect

I expect `no demonstrated leverage`, and put the chance of `leverage` at about one in ten.

- One `rg` over local checkouts finds most of these answers in one or two calls. The arms have what a real session
  often lacks: every repository already cloned at the right commit.
- The graph gives a place to look. The value still has to be read from the file, so C makes a second step where A may
  need one.
- On two of the eight questions the graph has nothing, and asking it costs tokens. If C loses both, it must save on
  every one of the other six.
- J2 and J4 are the best chances for the graph, because their answers join several references.

I give this so that a positive result is judged against it, and a negative one is not explained away.

**What a negative result stops.**

- The claim that the graph saves an agent work on questions about where things are referenced, in any wording.
- Work on the L9 domain whose only reason is that saving. This includes continuing the harvest of `l9-org-r` for it.
- A third attempt with these questions. Another attempt needs a new hypothesis, a new question set and a new key.

**What it does not stop.**

- The decision that CEG owns current-state facts (DECISION-WORLD-MODEL-OWNERSHIP, section 0). It rests on ownership,
  not on savings.
- Uses this trial does not measure: sessions without local clones, a history of facts over time, or records that are in
  no repository.
- Anything outside the L9 domain.

A positive result does not authorize a release, a sync or a flag. It allows one sentence: the claim, its scope, and
the wording about build cost above.
