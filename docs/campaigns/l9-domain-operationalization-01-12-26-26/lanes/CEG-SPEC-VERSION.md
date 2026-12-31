<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-operationalization-01, lane, repository-spec, release]
owner: engine-team
status: active
/L9_META -->

# CEG-SPEC-VERSION

Brief-SHA256: dc1deb7b21ae48d02edfb733e43e935104a5c9d66326242351c66a01ff2fd159

## Objective

`repository-spec.yaml` gave `packaging.version` as 0.1.0 while `pyproject.toml` gives 2.8.0. The
semantic compiler takes that field as the product version and would write the wrong one into a
generated package. State the current version and keep it equal to `pyproject.toml`.

## Acceptance criteria

1. `packaging.version` equals the version in `pyproject.toml` at the head.
2. A test fails when one of the two changes without the other.
3. This spec says how the next version change reaches both files, and that no existing release step
   breaks on the new test.
4. `pyproject.toml` keeps its version: the merge starts no release and no deployment.

## Evidence

**1. The value.** Both files say 2.8.0. The compiler at `4828e6a307461c0b23925d9ff2f46641c803f177`
resolves `version_declaration` from `/packaging/version` as `2.8.0`; from the previous file it
resolved `0.1.0`. The packaging block already carried `derived_from: pyproject.toml`, and the
compiler resolves the field with that key present.

**2. The test.** `test_the_version_is_the_one_pyproject_declares` in
`tests/unit/test_repository_spec_dependencies.py` passes here. It fails when only `pyproject.toml`
is set to another version, and when only `repository-spec.yaml` is. The message names both fields.

**3. The next version change.** No tool writes CEG's version. The recent releases (#889, #915, #926)
each set it by hand, in one pull request, in `pyproject.toml`, `uv.lock`, `engine/__init__.py`,
`engine/spec.yaml` and `chassis/chassis_app.py`. `repository-spec.yaml` joins that list. The test is
a unit test in `tests/unit`, so it runs in the required check of the release pull request: a release
that misses the spec is refused there, before it merges.

The later steps only read the version:

| Step | Effect of the new test |
|---|---|
| Core's release engine (`tools/l9_release`, from `.l9/release.json`) | reads `[project].version` of the merged commit and does not change it. It runs or reuses the repository's test phase, where the two files are equal because the required check passed |
| `l9-release.yml` | starts by hand on a version tag; does not read the spec |
| `docker-build.yml` | does not read the spec |

**4. No release.** `pyproject.toml` is not in this change. `l9-release.yml` runs only on
`workflow_dispatch` from a version tag. As on every merge, `docker-build.yml` publishes the `main`
and `latest` image tags.

## Limit

The value is still a second copy, because the compiler does not read `pyproject.toml`. The test
makes a missed copy fail; it does not write it.
