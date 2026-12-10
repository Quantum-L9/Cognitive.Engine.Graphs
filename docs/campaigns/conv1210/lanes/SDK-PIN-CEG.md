<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, conv1210, lane-spec, sdk-pin-ceg, evidence-record]
owner: engine-team
status: active
/L9_META -->

# Lane SDK-PIN-CEG — align Cognitive.Engine.Graphs's Gate_SDK pin to the qualified release (campaign conv1210)

Brief-Kind: builder

## CONTEXT

Convergence Day 2026-12-10, ARCHITECTURE FROZEN, no new features. The First Light II finding "Inconsistent Gate SDK
pins": the master directs compatibility-tested alignment of this CTO's Gate_SDK consumers (Constellation.Gate, CEG,
EIE) to one qualified Gate_SDK version. Target: v1.3.4 (latest release, 2026-11-24), unless your census proves it
unsuitable; in that case report CTO-QUESTION with evidence first. CEG 2.5.0 is version-prepared on main and awaits
release through l9-repo-template. Do NOT change the CEG version, and keep this change minimal so it does not disturb
the release. Sibling lanes: SDK-PIN-GATE, SDK-PIN-EIE.

## SCOPE

Write: Quantum-L9/Cognitive.Engine.Graphs only, the files that declare or lock the Gate_SDK dependency (pyproject,
uv.lock, requirements, CI install steps, .l9/bindings.yaml if it pins a version, tests/e2e build scripts if they pin
it), plus the lane spec. Read: Gate_SDK and all consumers.
Non-goals: no SDK code change, no version bump of CEG, no feature work, no skip or xfail.
Stacking base: origin/main.

## SPEC

- Spec file: `docs/campaigns/conv1210/lanes/SDK-PIN-CEG.md` (copy this brief into it as the first commit)
- P1: the PR body lists every Gate_SDK reference in CEG (file:line, pin style and resolved version) before the change.
- P2: every reference resolves to Gate_SDK v1.3.4 in one consistent style matching the repo's convention; the lock is regenerated with uv.
- P3: CEG's SDK-exercising tests (unit, contract) pass at the PR head; the commands and results are in the PR body. The full suite is reported NOT RUN (gate) if blocked.
- P4: if CEG already pins v1.3.4 consistently, or does not consume Gate_SDK at runtime, publish only the lane spec plus the census as an evidence record.
- P5: required CI green at the PR head, mergeable clean.

## EVIDENCE RECORD (P4 applies)

Census at CEG `origin/main` `fe6a5d07ea6bec03bca97270ffb52713ab3a4533` (CEG version 2.5.0, unchanged).

Gate_SDK tags at `https://github.com/Quantum-L9/Gate_SDK.git` (`git ls-remote`, 2026-12-10):
`refs/tags/v1` = `refs/tags/v1.3.4` = `5c1cfc2049b7d8d762d6a08289b465929d6f732e`.

### P1 — every Gate_SDK pin reference in CEG

| File:line | Kind | Pin style | Resolves to |
|---|---|---|---|
| `pyproject.toml:25` | `[project].dependencies` | bare name `constellation-node-sdk` | via `[tool.uv.sources]` |
| `pyproject.toml:101` | `[tool.uv.sources]` | git, moving major tag `v1` (policy CEG#266) | `5c1cfc2` = v1.3.4 |
| `uv.lock:179-181` | lock | `?tag=v1#5c1cfc2049b7…`, `version = "1.3.4"` | v1.3.4 |
| `uv.lock:530`, `uv.lock:587` | lock (project deps, sources) | name / `?tag=v1` | v1.3.4 |
| `.l9/bindings.yaml:20-33` | binding | `channel: v1`, lock `uv.lock`, compared by version | v1.3.4 |
| `repository-spec.yaml:220-232` | spec | `@v1`; `locked_resolution` commit `5c1cfc2…`, version 1.3.4 | v1.3.4 |
| `scripts/validate_sdk_pin.py` | CI validator | enforces the `v1` tag + lock commit | — |
| `.github/workflows/ci.yml:87-89` | CI (offline) | `validate_sdk_pin.py` | — |
| `.github/workflows/ci.yml:146-164` | CI (networked) | `validate_sdk_pin.py --verify-tag`, `uv lock --check` | — |
| `Dockerfile:27-29`, `chassis/Dockerfile.chassis:31-33` | image install | `install_locked.sh runtime` from `uv.lock` | v1.3.4 |
| `tests/e2e/constellation_odoo/scripts/build_images_odoo.sh:83-163` | e2e overlay | local Gate_SDK checkout HEAD by design (SDK-change rail); excludes the SDK from the lock export | not a pin |

Every pinning reference already resolves to Gate_SDK v1.3.4 in one style (the moving major tag `v1`, with the
commit recorded in `uv.lock`). P2 needs no change and no lock regeneration: `uv lock --upgrade-package
constellation-node-sdk` cannot move the lock, because `v1` and `v1.3.4` name the same commit.

Repair in this PR (in scope; the file declares the dependency): `repository-spec.yaml:204` and `:223` cited
`pyproject.toml:84` for the `[tool.uv.sources]` entry. That was correct before #755 and is now `pyproject.toml:101`.
The dated campaign records under `docs/campaigns/ceg-domain-neutral-dogfood-12-04-26/` are left as written:
they cite the file at their own revision.

### P2 / P3 — verification at the lane head

| Check | Command | Result |
|---|---|---|
| offline pin | `python3 scripts/validate_sdk_pin.py` | PASS `Quantum-L9/Gate_SDK@v1 -> 5c1cfc2…` |
| networked pin | `python3 scripts/validate_sdk_pin.py --verify-tag` | PASS `Quantum-L9/Gate_SDK@v1 == uv.lock 5c1cfc2…` |
| installed SDK | `uv sync --frozen`, then read `constellation_node_sdk-*.dist-info` | `constellation_node_sdk-1.3.4`, `direct_url.json` commit `5c1cfc2…`, `requested_revision: v1` |
| SDK unit + contract + integration tests | `uv run --frozen --with 'pytest>=8,<10' pytest <18 files importing constellation_node_sdk>` | 483 tests: 479 passed, 0 failed, 0 errors; 4 pre-existing `xfail` in `tests/contracts/test_known_gaps.py` (open architectural gaps, not touched by this lane) |

The 18 files: `tests/unit/{test_graph_inference_trigger,test_trace_root_continuity,test_chassis_contract,
test_obligation_key_content,test_node_app,test_packet_envelope,test_packet_bridge,test_graph_inference_handlers,
test_unlive_contract_refusal}.py`, `tests/contracts/{test_chassis_parity,test_packet_envelope,test_known_gaps,
test_asyncapi_contract,test_contracts}.py`, `tests/integration/{test_obligation_key_content,test_packet_bridge,
test_gate_registration,test_gate_client}.py`.

Full suite: NOT RUN (gate). The full catalog runs in CI.
