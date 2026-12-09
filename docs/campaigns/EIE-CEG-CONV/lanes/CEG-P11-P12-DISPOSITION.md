<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, eie-ceg-conv, lane-spec, p-11, p-12, gds, louvain]
owner: engine-team
status: active
/L9_META -->

# Lane CEG-P11-P12-DISPOSITION (campaign EIE-CEG-CONV)

Brief-SHA256: 4056db348e6436b0f0ba56c200c1871597ca45db4ccf113407a8b76fa09687be

- CTO: session_013kCcgMyT55Dbib5ccxKP5R (CTO-INTELLIGENCE2), assignment CTO ASSIGN [S-3].
- Builder: a Claude coding-agent session. No PEC was used (operator decision ECC1).
- Repository: Quantum-L9/Cognitive.Engine.Graphs. Base: `main` @ `19423dc73eb7777eca0f78f893e88bb074a0d771`.
- Brief SHA-256: the value above is the CTO's. The builder recomputed it from the brief as received (UTF-8, LF, final newline) and got the same value.
- Mode: coding-agent mode was bound in this checkout before any change. It reported
  `ACTIVE`, with projection `l9.projection/coding-agent-execution@1`
  `ADMITTED_AND_CURRENT` (bundle `acbd296b0714` at `Quantum-L9/.github` `2dc021002936`).
  Governing contracts: `validation-and-correctness@1` (the tests observe and
  change nothing) and `evidence-and-receipt@1` (each claim is bound to a file, a line
  and a revision).

## Objective

EIE gate G3 (UP-9) is waiting on CEG dispositions for findings P-11 and P-12 (register
item C12). They come from EIE #535 `BLOCKERS.md` lines 31-32 (branch
`agent/claude/cr-iii-iv-consolidated` @ `3529aac9`), which its author marked *not
re-verified*. This lane re-derives both findings from current `main` and changes no
behaviour.

## Write paths

| Path | Change |
|---|---|
| `docs/evidence/p11-p12-louvain-disposition.md` | added: evidence document with dispositions and fix options; has the C-18 L9_META header |
| `tests/unit/test_louvain_scope_characterization.py` | added: test-only characterization, 22 tests, no database |
| `docs/campaigns/EIE-CEG-CONV/lanes/CEG-P11-P12-DISPOSITION.md` | added: this spec |

**Test location.** The test is in `tests/unit/` because `PR_FAST_TESTS` in
`Repo.mk:126-145` selects that whole folder for `make test-fast`. The selection
runs with `-m unit`, so the file sets `pytestmark = pytest.mark.unit`. No selection
file is edited.

**Non-goals, kept:**
- Nothing under `engine/` changes. There is no scoring, GDS, scheduler or settings change.
- Neither finding is fixed.
- The D19 = A result and every acceptance are untouched.

## Acceptance criteria

1. The evidence document re-derives P-11 from current `main`, with a file and line
   for every claim. It answers four questions: tenant filter; withdrawn, expired and
   negative evidence; weighting; and reachability, with a call-path trace and UNKNOWN
   where the deployment cannot be read.
2. It re-derives P-12: the exact `community_match` branch values and the inputs that
   produce null, equal and other.
3. A test-only characterization pins each confirmed fact on current code:
   - tenant scope of the projection;
   - evidence-state filtering;
   - `community_match` for a singleton versus a null community.

   It uses fakes and query-text inspection only. A refuted fact pins the refuting
   behaviour.
4. Each finding has a disposition (CONFIRMED, REFUTED or PARTIAL), and fix options
   with trade-offs marked "for the CEG engine owner; not decided here".
5. The PR-fast test command passes locally, with the new test selected and run.
6. Every check on the PR head is green except SonarCloud (l9-ci-core#472).

## Dispositions (details in the evidence document)

| Finding | Disposition | Why |
|---|---|---|
| P-11 | **PARTIAL** | Holds as stated under default settings. All of `gds_tenant_scoped_projection_enabled`, `gds_projection_evidence_filter_enabled`, `relationship_withdrawal_enabled` and `withdrawn_edges_excluded_enabled` default to False. Opt-in flags scope the projection to a tenant and drop expired and withdrawn edges. No mode filters negative `polarity` or `assertion_status`, and no mode weights edges. The code is reachable: the boot path runs a cron job when `gds_enabled` is True (the default), and admin `trigger_gds` / `gds_trigger` run it on demand. Whether a deployed spec declares the job, and which flags it sets, is UNKNOWN. |
| P-12 | **CONFIRMED** | By default `community_match` scores null as 0.5, equal as the declared bias (0.92 in the PlasticOS fixture, legacy 1.5 if undeclared), and other as 0.2. A Louvain singleton falls in "other". The 0.5 → 0.2 delta was observed in a live Neo4j 5.18.1 / GDS 2.6.2 by M2-L8 `EVIDENCE.md` L8-3, which meets ACCEPTANCE R13. The fix `communitymatch_singleton_as_unknown_enabled` exists but defaults to off. |

## Corrections to #535's statement

- **Line numbers.** #535 cited `engine/gds/scheduler.py:735-797` and `:775-779`, and
  `engine/scoring/assembler.py:674-725`, at an older revision. The current locations
  are `_run_louvain` at `scheduler.py:859`, its native projection at `:915`, and
  `_compile_communitymatch` at `assembler.py:675`, with branches at `:727-729`.
- **"No evidence-state filter".** Since M2-L8 and WITHDRAWN-READERS (#712, #713, #745)
  this is true only under default settings. Expiry and withdrawal filters exist
  behind flags. Negative polarity has no filter in any mode, which #535 did not
  separate out.
- **"Equal 0.92".** That is the PlasticOS fixture's declared bias, not an engine
  constant. An undeclared bias is 1.5 (legacy) or 1.0 (with
  `communitymatch_membership_scoring_enabled`).
- **The PlasticOS pack location.** #535 cited the pack at `:506-515`. In this
  repository the PlasticOS pack is a test fixture,
  `tests/fixtures/test_only_packs/plasticos/spec.yaml`: the `community_match`
  dimension is at `:526-533` and `louvain_community` at `:646-657`.
- **Not previously recorded.** The mitigation `communitymatch_singleton_as_unknown_enabled`
  and the live measurement (M2-L8 L8-3) both already exist on `main`. #535 had not
  re-verified against them.

## Lane-local decisions

- **D1: Reuse the M2-L8 test shapes rather than invent new ones.** This test adds
  what P-11/P-12 need on top of `tests/unit/test_m2_gds_tenant_projection.py`: the
  default-path facts on every evidence axis, the polarity and weight axes that no
  mode covers, the reachability inputs, and the `community_match` values. The
  values are evaluated by a strict parser of the compiled CASE, which fails on any
  other shape.
- **D2: The live delta is cited, not re-measured.** The brief forbids a live Neo4j in
  this lane's test. R13 is met by M2-L8 L8-3's observed table. The unit test pins
  the compiled branches that produce it.
- **D3: "Negative evidence" means `polarity = "negative"`.** That is the only
  negative-evidence representation on a relationship
  (`engine/sync/generator.py:1136`). `assertion_status` is pinned alongside it,
  because the scoring readers filter on both (`engine/scoring/evidence_priority.py:234`).

## Verification (this session)

| Command | Result |
|---|---|
| `make setup` (`.venv` on Python 3.12.3) | exit 0 |
| `PYTHONPATH=. .venv/bin/python -m pytest -q tests/unit/test_louvain_scope_characterization.py -m unit` | 22 passed |
| Mutation check, uncommitted and reverted, `engine/` diff empty afterwards: add `r.polarity = 'positive'` to the tenant-scoped relationship predicates, and change `ELSE 0.2` to `ELSE 0.3` | 7 tests failed, each one covering a mutated branch: the 4 tenant-on cases of the 8-way polarity test, plus the default, singleton and singleton-flag `community_match` tests |
| `ruff check` / `ruff format --check` on the test | clean |
| `.venv/bin/python tools/l9_meta_injector.py check` (C-18, the `repo-validate` leaf) | `Error: 0`, `PASS`; all three new files "already has correct meta" |
| `make test-fast` (`repo-test-fast`: `pytest $(PR_FAST_TESTS) -m unit`) | exit 0. The doubled `-q` (Repo.mk and `pytest.ini`) prints no count line. Its 14 XFAIL/SKIPPED report lines are existing tests, none of them this file. |
| The same selection with `--co -o addopts=""` | `7802/8465 tests collected (663 deselected)`; `tests/unit/test_louvain_scope_characterization.py` contributes 22 of them |
| Baseline before the change: `tests/unit/test_m2_gds_tenant_projection.py` and `tests/unit/test_communitymatch_membership.py` | pass |
| `git diff --stat origin/main -- engine` | empty |
