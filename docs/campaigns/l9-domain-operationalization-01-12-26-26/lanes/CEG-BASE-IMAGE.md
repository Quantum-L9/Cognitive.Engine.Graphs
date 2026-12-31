<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-operationalization-01, lane, docker]
owner: engine-team
status: active
/L9_META -->

# CEG-BASE-IMAGE

Brief-SHA256: bd90df6dd4ecf58841de03ea1432c2f99f559369dcfbdc08127b1eec7848fff4

## Objective

Move every image this repository builds to the `python:3.12-slim` of 2026-12-19 (pull request
#921). It was held until 2.7.0 was released; 2.7.0 and 2.8.0 are out.

## Acceptance criteria

1. All seven `FROM` lines name the `python:3.12-slim` index of 2026-12-19, and no file names the old
   digest.
2. The supply-chain hardening test keeps its assertion and fails on the old digest.
3. No configuration file names the removed `odoo-consumer` path, and the lint and test runs show the
   same result without it.
4. Merging starts no release and no deployment, shown from the workflows that run on a push to
   `main`.
5. Dependabot #903 (uvicorn below 0.59, added to this lane by the CTO on 2026-12-31): the required
   check is green on a head that has #928 in its base, and uvicorn 0.58.0 selects the same HTTP
   protocol and event loop as 0.57.0 in the locked environment.

## Evidence

**1. The digest.** `sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76` is an
OCI image index. Its linux/amd64 image is annotated `3.12.16-slim-trixie`, created
2026-12-19T02:56:32Z (read from the registry on 2026-12-31).

| File | `FROM` lines |
|---|---|
| `Dockerfile` | 2 |
| `Dockerfile.prod` | 2 |
| `chassis/Dockerfile.chassis` | 2 |
| `tests/e2e/constellation_odoo/scripts/build_images_odoo.sh` | 1 |

A search of the tracked tree for the old digest finds nothing.

**2. The pin test.**
`tests/unit/test_supply_chain_hardening.py::test_docker_run_and_e2e_sdk_installs_are_immutable_and_hash_checked`
passes here and fails on a copy of the tree whose build script has the old digest. It reads that one
script; the six lines in the three Dockerfiles are covered by the search above, not by this test.

**3. The leftover excludes.** `pyproject.toml` and `sonar-project.properties` excluded the directory
of the external checkout that lane [CEG-PUBLIC-TESTS](CEG-PUBLIC-TESTS.md) (#928) removed. With and
without the entry, `ruff check .` passes and `ruff format --check .` reports the same number of
files. The unit tests that read those two files pass. The entry may go only after #928 is in `main`:
until then a CI run still checks that directory out and would lint it.

**4. A merge to `main`.** The deploy path is `l9-release.yml`. Its only trigger is
`workflow_dispatch`, and it refuses any ref that is not a `v<MAJOR.MINOR.PATCH>` tag. No workflow
that runs on a push to `main` creates a tag or a release, dispatches another workflow, or calls
`l9-deploy`. The project version stays 2.8.0, which is already released.

A push to `main` does build and publish a container image: `docker-build.yml` pushes the `main`,
`latest` and `sha-` tags to the registry, as it does for every merge. That publishes an image and
deploys nothing. `.l9/deployment.yaml` names the image without a tag, and a deployment starts only
from `l9-release.yml`.

The new base therefore reaches staging and production only with a later release that is asked for
separately.

**5. Dependabot #903.** `main` with #928 (`5c85ec97`) was merged into its branch, which gives head
`1cc5e411bab5c4e7c4199678c4b67b97ea82a98a`. Against `main` it changes only the uvicorn range in
`pyproject.toml` and uvicorn's entries in `uv.lock` (0.57.0 to 0.58.0).

Apart from the version string, the two released wheels differ in two files: `loops/auto.py` and
`protocols/http/auto.py`. With `--loop auto` and `--http auto`, 0.58.0 prefers `zuvloop` and `zttp`
when they are installed, then `uvloop` and `httptools` as before. Its release notes say the same, and
that `uvicorn[standard]` includes neither package.

CEG passes neither `--loop` nor `--http` (`scripts/entrypoint.sh`, `Dockerfile.prod`), so `auto`
applies. `uv.lock` holds `httptools` and `uvloop`, and neither `zttp` nor `zuvloop`. Measured in both
locked environments:

| uvicorn | HTTP protocol | Event loop | WebSocket protocol |
|---|---|---|---|
| 0.57.0 (`main`) | `HttpToolsProtocol` | `uvloop.Loop` | `WebSocketsSansIOProtocol` |
| 0.58.0 (#903) | `HttpToolsProtocol` | `uvloop.Loop` | `WebSocketsSansIOProtocol` |

The selection would change only if a later dependency brought `zttp` or `zuvloop` into the lock. The
result of the required check is on #903 itself.
