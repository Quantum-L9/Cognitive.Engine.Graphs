<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, last-mile, deploy, two-writer]
owner: engine-team
status: active
/L9_META -->

# Deploy checklist: two-writer contract live on a PlasticOS production CEG

The operator decides on this list; CEG does not decide option B (both flags on by default). Verified against CEG main e79b1aaf, engine/config/settings.py.

Environment variables are the settings field names upper-cased with no prefix (`Settings.model_config` sets no `env_prefix`, engine/config/settings.py:59-64; the class docstring's "prefixed L9_" does not apply to these fields). Every startup refusal below is a pydantic `ValidationError` raised by a `Settings` model validator, so CEG does not start.

## Must set

| # | Variable | Required value | Default | Without it |
|---|---|---|---|---|
| 1 | `SYNC_PROVENANCE_PRECEDENCE_ENABLED` | `true` | `false` (settings.py:475) | Last write wins between writers; no provenance precedence, no admission check of `*_provenance` companions. |
| 2 | `SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED` | `true` | `false` (settings.py:486) | With (1) on and (2) off, every PlasticOS sync is refused at admission: `Facility property 'line_provenance': provenance companion of no storable property declared beside it` (engine/sync/row_contract.py:227); this is the l-p22-provenance-marker defect. With both off: the legacy stale-line delete and one shared `sync_version`. |
| 3 | `SYNC_WRITER_NODE_PROVENANCE` | JSON object mapping each writer node id to `observed` or `enriched`, e.g. `{"odoo-plasticos-sync":"observed","enrichment-engine":"enriched"}` | `{}` (settings.py:493, D15) | Unset or empty: every row is refused `writer_node_unmapped` (engine/sync/row_contract.py:169, applied at :1518). A value outside observed/enriched, or a blank or padded node id, refuses startup (`_validate_writer_node_provenance`, settings.py:1252-1261). The node ids above are those used in tests/integration/test_two_writer_lines.py:52-53; the production node ids are UNKNOWN in CEG and must be confirmed by Gate. |
| 4 | `SYNC_ENRICHED_EXTENSION_CAPTURE_ENABLED` | `true` | `false` (settings.py:503) | Undeclared enriched keys are not captured as `xenr_<name>` (L10). Set without (2): startup refused, `sync_enriched_extension_capture_enabled requires sync_writer_scoped_line_delete_enabled` (settings.py:1275-1280). |

## Keep at default `true`
Turning any of these off while (2) is on refuses startup with `sync_writer_scoped_line_delete_enabled requires <names>` (`WRITER_SCOPED_LINE_DELETE_REQUIRES`, settings.py:27-35; validator settings.py:1265-1273):

| Variable | Default |
|---|---|
| `SYNC_DECLARED_PROJECTION_ENABLED` | `true` (settings.py:456) |
| `BUYER_LINE_IDENTITY_ENABLED` | `true` (settings.py:465) |
| `INGRESS_PACKET_AUDIT_ENABLED` | `true` (settings.py:283); the writer node is read from the SDK-verified ingress packet |

Also keep `SYNC_EXTENSION_PROMOTION_ENABLED=true` (default, settings.py:508; D22 automatic promotion).

## Prerequisite
`L9_GATE_SIGNING_KEY_IDS` set in staging/prod (GATE-KEY-01; settings.py:581-584, `.claude/rules/system-state.md` Pending Operator Actions). Without it CEG does not start in staging/prod.

## What the rails prove today
The Gate seam (40/40) and docker (22/22) rails run with none of the variables above set, per the Gate CTO via the master. They prove Gate's side only. Gate lane 4k adds a contract-live configuration.
