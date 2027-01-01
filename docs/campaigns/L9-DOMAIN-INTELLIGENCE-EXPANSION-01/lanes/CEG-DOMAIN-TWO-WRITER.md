<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, campaigns]
tags: [campaign, lane, config, domain-settings, two-writer]
owner: engine-team
status: active
/L9_META -->

# CEG-DOMAIN-TWO-WRITER: a domain can leave the two-writer contract

## Why

The `l9-ops` pack 0.12.0 declares `line_provenance`, the marker of the two-writer contract, but its feed is one writer
and sends no label. If a deployment has the contract on for another domain, `l9-ops` would refuse its whole feed.

## What it must do

- `DOMAIN_SETTING_OVERRIDES` can set `SYNC_LINE_PROVENANCE_MARKER_ENABLED` to `false` for a domain. Its pack's
  `line_provenance` is then an ordinary optional field. The pack and its digest do not change.
- Every other domain keeps the contract exactly as the process has it. The process value itself cannot be false.
- A domain or setting named twice in `DOMAIN_SETTING_OVERRIDES` stops the start.

## Where the marker is looked for

The settings of the contract are read in 19 places; the marker is looked for in five. Only these ask the domain:

| Place | What it decides |
|---|---|
| `engine/config/settings.py` `domain_declares_line_provenance` | the start check for precedence without the line delete |
| `engine/sync/row_contract.py` `provenance_defects` | whether the pack is served |
| `engine/sync/row_contract.py` `_writer_scoped_marker_defects` | whether the pack has the two-writer shape |
| `engine/sync/row_contract.py` `SyncRowContract` | admission, which fields provenance precedence ranks, the version a row must name, the write statement and everything that depends on them |
| `engine/handlers.py` `_refuse_unlive_two_writer_batch` | a row labelled `enriched` is refused, as with the contract off |

Extension capture, enriched withdrawal and the conflict marker act only where `SyncRowContract.writer_scoped` is true, so
they need no entry of their own (`tests/unit/test_line_provenance_marker_off.py`).

`pydantic-settings` 2.7.0 is the new lower bound: `NoDecode`, which lets CEG read the JSON text itself, came with it.
