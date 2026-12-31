<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-operationalization-01, lane, repository-spec]
owner: engine-team
status: active
/L9_META -->

# CEG-SPEC-DEPS

Brief-SHA256: f29a92bc97b90f022db0d3f1f77f630c07f8787a315159781433ae3e36a9df6d

## Objective

`repository-spec.yaml` stated CEG's runtime dependencies "as declared" in `pyproject.toml`, but the
copy had drifted: fastapi, uvicorn and httpx had old upper bounds, scipy was missing, and the Gate
SDK's locked commit and version were from before its last update. Make the statement true and
keep it true.

## Acceptance criteria

1. Every runtime dependency statement in `repository-spec.yaml` agrees with `pyproject.toml` at the
   head.
2. This spec names each reader of that list and shows that it still works.
3. A dependency range raised in `pyproject.toml` alone does not leave a false statement behind, or
   this spec says why that is not achieved.
4. No version change: the merge starts no release and no deployment.

## Decision

**The list stays.** Its owner, the semantic compiler, requires the requirement strings: its rehearsal
tool refuses anything but a list of strings and installs exactly what the list says. Names without
ranges would parse, but a rehearsal would then install major versions CEG does not admit.

**The claim changes.** The spec no longer says the ranges are equal to the declared ones. It says that
each range lies within the declared one, over the same distributions. At this head the ranges are
equal. Since the list was written (`37769cba`), every Dependabot edit of these dependencies that
changed a range raised an upper bound only (`df12bc13`, #800, #834, #835, #903); one reordered a
specifier. Such a raise leaves the claim true.

**A test holds it.** `tests/unit/test_repository_spec_dependencies.py` fails when a dependency is
added, removed, narrowed, or changes its extras or source. Those edits are made by a person, who
repeats them in the spec in the same pull request. It stays green for a raised upper bound, so it
does not turn a Dependabot pull request red.

**The Gate SDK commit is no longer copied.** `locked_resolution` names `uv.lock` and the package. A
copied commit is false after the next lock update, and no reader uses it.

## Readers

| Reader | What it reads | Result at this head |
|---|---|---|
| Compiler `tools/build_rehearsal_venv.py` | the list; installs it | run: exit 0, 17 dependencies and pytest requested, fastapi 0.168.5, uvicorn 0.58.0, httpx 0.29.0, scipy 1.18.1 and the SDK at the `uv.lock` commit installed |
| Compiler `passes/distribution_plan.py` | the list, as `dependency_intent` | run: `resolved`, 17 entries (16 before) |
| Compiler `passes/node_distribution.py` | the list, as dependency identities | `dependency_identity` run on each entry: 17 identities. The whole pass needs `packaging.node_distribution`, which CEG does not declare; unchanged by this lane |
| Compiler `passes/python_http_service.py`, `product/dependency_closure.py`, `product/compiler.py`, `passes/node_deploy.py` | the same list | not run: a compile needs `product-topology.yaml`, which CEG does not have yet. The field keeps its name, type and entry form |
| Compiler `product/consumed_packages.py` | exact pins of a consumed package | not applicable: CEG consumes no compiled package; unchanged |
| `tools/spec_extract.py`, `tests/unit/test_spec_extract_scope.py` | the file's name only, to exclude it from the engine specs | the test passes |

The compiler was read and run at `4828e6a307461c0b23925d9ff2f46641c803f177`. In this repository,
Core, the organization's `.github` and Cursor-Governance, no other code reads CEG's list.

## Evidence

- **Criterion 1.** The new test passes. Against the previous file it fails on the missing scipy and
  on the copied SDK commit.
- **Criterion 3.** The test's cases cover an equal, reordered, raised and unbounded declared range
  (all true) and seven changes that make the statement false (all found). After a raise the spec's
  upper bound can be lower than the version in `uv.lock`; the statement is still true, and a
  rehearsal then installs an older admitted version until someone raises the spec too.
- **Criterion 4.** The version in `pyproject.toml` is unchanged. `l9-release.yml` runs only on
  `workflow_dispatch` from a version tag. As on every merge, `docker-build.yml` publishes the `main`
  and `latest` image tags.

## Not changed

`packaging.version` in the same file says `0.1.0`, while `pyproject.toml` says 2.8.0. It is not a
dependency statement and the compiler reads it as the product version, so it is reported to the
campaign CTO and left as it is.
