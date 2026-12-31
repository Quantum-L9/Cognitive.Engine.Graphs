<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-operationalization-01, lane-spec, ceg-sonar]
owner: engine-team
status: active
/L9_META -->

# Lane spec: CEG-SONAR

Brief-SHA256: 1fa6ba2f45c0c6b9ba13bfba717b777c3527f318a46bef71cb25affa2e1a9ada

The digest is of the brief as the builder received it, UTF-8, from `Campaign:` to the last sentence of `PUBLISH`,
with one final newline.

## Objective

The SonarCloud quality gate of `main` at `411616e` fails on `new_reliability_rating` and `new_security_rating`,
both C where A is required. The other four conditions pass. Repair the findings at their root.

## Acceptance criteria

1. Every reliability and security finding on new code of `main` at `411616e` is listed below with its rule, file,
   cause and repair.
2. Each repair that changes behaviour has a regression test that fails without it.
3. The pull request's own SonarCloud analysis passes and shows no new finding, and the required check is green on
   the head.

No finding is marked false positive or won't-fix, and no `NOSONAR` is added.

## Findings

Source: `api/issues/search` with `branch=main`, `sinceLeakPeriod=true`, `resolved=false`, read on 2026-12-31: 146 open
issues, of which these 28 have a reliability or security impact. There are no open security hotspots on new code.
Lines are those of `411616e`.

### Security

| Rule | Place | Cause | Repair | Regression test |
|---|---|---|---|---|
| `pythonsecurity:S8705` | `tools/kge_qualification/cochange.py:78` | `--ref` was an argument of `git log`. `--ref=--output=<file>` made git overwrite that file. | The ref goes to `git log --stdin`. An empty, option-shaped or multi-word ref is refused. | `test_an_option_shaped_ref_never_reaches_git`, `test_read_commits_takes_exactly_one_revision` |
| `pythonsecurity:S8707` | `tools/kge_qualification/cochange.py:181` | `--out` was written wherever it pointed. | `--root` (default: the current directory) and `tools/path_policy.py`, as the other CEG tools do. | `test_cli_refuses_an_output_outside_the_root` |
| `pythonsecurity:S8707` | `tools/kge_qualification/dataset.py:130` | Both callers passed `--dataset` unchecked. | The callers resolve it as an existing file under `--root`. | `test_dataset_outside_the_root_is_refused` |
| `pythonsecurity:S8707` | `tools/kge_qualification/icp.py:192` | As for `cochange.py:181`. | The same policy, checked before the run starts. | `test_output_outside_the_root_is_refused` |
| `pythonsecurity:S8707` | `tools/kge_qualification/link_prediction.py:268` | As for `cochange.py:181`. | The same policy, checked before the run starts. | `test_output_outside_the_root_is_refused` |
| `pythonsecurity:S8705` | `tools/run_precommit_pytest_unit.py:131` | Staged file names became pytest arguments. A name such as `tests/../x/test_y.py` left the test tree. | pytest gets names from the tool's own listing of `tests/`; the arguments only select from it. | `test_pytest_gets_only_modules_listed_under_tests` |
| `shell:S5332` | `tools/infra/test_everything.sh:196`, `:229` | The script sent `APP_API_KEY` over HTTP to any `APP_API_HOST`. | HTTP on the local host only. Any other host uses HTTPS; `APP_API_SCHEME=http` for one exits 2. | `test_api_url_is_clear_text_only_on_the_local_host` |

### Reliability

| Rule | Place | Cause | Repair | Regression test |
|---|---|---|---|---|
| `shell:S7688` | `scripts/postgres-init/start_packet_store.sh:29`, `:32`, `:60`, `:66` | `[` in a bash script. | `[[`. Same result: every operand was quoted. | No behaviour change; `test_the_start_script_accepts_only_its_own_connection_string` runs line 66. |
| `python:S5863` | `tests/unit/test_kge_lifecycle.py:101`; `tests/unit/kge_qualification/test_qualification_harness.py:114`, `:126` | A determinism test compared an expression with itself. | Two named runs are compared. | The tests themselves; what they assert is unchanged. |
| `python:S7503` | `engine/handlers.py:4240`, `:4255`, `:4294`, `:4408`, `:4509`, `:4541`, `:4643`, `:4920`, `:5096` | Nine private admin helpers were `async` and awaited nothing. | They are plain functions and `handle_admin` calls them without `await`. No public handler changes. | No behaviour change; the admin handler tests cover the dispatch. |
| `pythonbugs:S2583` | `tools/kge_qualification/cochange.py:124` | The analyser could not follow the chained comparison and called it always true. It is not: existing tests reach both sides. | The four bounds are compared pair by pair. The accepted range is the same. | No behaviour change; `test_cutoffs_refuse_bad_fractions` now also covers NaN. |
| `python:S6709` | `tools/kge_qualification/adapter.py:73` | The pinned generator passed `default_rng(None)` through unseeded. | The wrapper has numpy's own signature, and `None` gets the pinned seed. | `test_seeded_rng_pins_an_explicit_none_seed_too` |
| `python:S1244` | `engine/kge/compound_e3d.py:548` | A distance was compared with `== 0.0`. | `<= 0.0`. A norm is never negative, so scores are the same. | No behaviour change; the CompoundE3D tests cover it. |
| `python:S8786` | `tools/cypher_lint.py:161` | A run of zeros could be read as flags or as a width, which cost quadratic time. | The flags are matched possessively and never give a zero back. The accepted text and the groups are the same. | `test_percent_spec_does_not_backtrack_over_a_run_of_zeros`, `test_percent_spec_reads_padded_widths` |

## Consequences

- The three qualification CLIs refuse a path outside `--root`. A caller that writes elsewhere names that root. The
  tests that call them pass `--root`; their assertions are unchanged.
- `.l9/deployment.yaml` carries the start script's bytes and digest, so it is regenerated with
  `tools/declare_packet_store.py`. Nothing is deployed by this change. The next deploy that the operator starts
  recreates the PacketStore container on its volume, as for any change of that script.
- The other 118 open issues on new code are maintainability findings. That rating is A, and they are not in this lane.
- `main` is analysed only after a successful `deep apply` run (`.github/workflows/sonar.yml`), so its gate changes
  with the first such run after the merge.
