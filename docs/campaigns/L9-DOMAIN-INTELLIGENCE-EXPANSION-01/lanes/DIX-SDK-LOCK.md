<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, lane, dependency, gate-sdk]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-SDK-LOCK: re-pin Gate_SDK v1 in CEG's lock

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01

Brief-SHA256: 16c92fe569617d759f9ff54cdedfd9da1473acddbfc993a5a66943db52f3758d

The CTO supplied this digest. The builder did not recompute it.

## Objective

Gate_SDK moved its `v1` channel from 1.4.0 to 1.4.1 on 2026-12-31. CEG's lock still named 1.4.0, so the check
`Gate_SDK Channel`, and with it `CI Gate`, failed on every new head. This lane refreshes the lock and nothing else,
with the command that the `gate-sdk` binding in `.l9/bindings.yaml` gives:
`uv lock --upgrade-package constellation-node-sdk`.

## Is CEG affected?

No incompatible change. The code between v1.4.0 and v1.4.1 changes telemetry only, in the SDK's `runtime/app.py` and
`telemetry.py`; no name or signature that CEG imports moves. CEG builds its node with the SDK's `create_node_app` and
locks FastAPI 0.168.4, so where tracing is on it gets the fix: an execution's attributes are on the span of its
request, and FastAPI's spans for its own steps are no longer made. A failed answer's span also names the error code
that the answer's own hop declares.

## Acceptance criteria

- AC-1: `uv.lock` names constellation-node-sdk 1.4.1 at `8e48349c00ab77d503a5c043f1660d0554694102`, which is also what
  the tag `v1.4.1` resolves to. Two lines change and no other package moves.
- AC-2: `scripts/validate_sdk_pin.py --verify-tag` and `uv lock --check` pass.
- AC-3: the section above.
- AC-4: the version of CEG stays 2.8.0, whose tag exists, so the merge starts no release. A deployment starts only
  by hand. As on every merge, the container image of main is built and published, now with 1.4.1.
- AC-5: at publication nobody had merged this refresh. Pull request 948 carries the same two lines among its own.

The builder also ran the unit and contract tests that name the SDK, its pin or the lock, and the integration tests of
the Gate client, the Gate registration and the packet bridge, with 1.4.1 installed. None failed.

## Write paths

- `uv.lock`
- `docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/lanes/DIX-SDK-LOCK.md`
