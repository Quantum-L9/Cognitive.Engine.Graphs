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

**Status: the whole two-writer go-live is operator decision M9, PENDING.** The operator decides on this list; CEG does not decide option B (both flags on by default). Verified against CEG main e79b1aaf, engine/config/settings.py.

Environment variables are the settings field names upper-cased with no prefix (`Settings.model_config` sets no `env_prefix`, engine/config/settings.py:59-64; the class docstring's "prefixed L9_" does not apply to these fields). Every startup refusal below is a pydantic `ValidationError` raised by a `Settings` model validator, so CEG does not start.

## Must set

| # | Variable | Required value | Default | Without it |
|---|---|---|---|---|
| 1 | `SYNC_PROVENANCE_PRECEDENCE_ENABLED` | `true` | `false` (settings.py:475) | Last write wins between writers; no provenance precedence, no admission check of `*_provenance` companions. |
| 2 | `SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED` | `true` | `false` (settings.py:486) | With (1) on and (2) off, every PlasticOS sync is refused at admission: `Facility property 'line_provenance': provenance companion of no storable property declared beside it` (engine/sync/row_contract.py:227); this is the l-p22-provenance-marker defect. With both off: the legacy stale-line delete and one shared `sync_version`. |
| 3 | `SYNC_WRITER_NODE_PROVENANCE` | JSON object mapping each writer node id to `observed` or `enriched`, e.g. `{"odoo-plasticos-sync":"observed","enrichment-engine":"enriched"}` | `{}` (settings.py:493, D15) | Unset or empty: every row is refused `writer_node_unmapped` (engine/sync/row_contract.py:169, applied at :1518). A value outside observed/enriched, or a blank or padded node id, refuses startup (`_validate_writer_node_provenance`, settings.py:1252-1261). Production node ids confirmed by the Gate CTO (Gate main de90aab), deploy-time values, not code: see "Writer node ids" below. |
| 4 | `SYNC_ENRICHED_EXTENSION_CAPTURE_ENABLED` | `true` | `false` (settings.py:503) | Undeclared enriched keys are not captured as `xenr_<name>` (L10). Set without (2): startup refused, `sync_enriched_extension_capture_enabled requires sync_writer_scoped_line_delete_enabled` (settings.py:1275-1280). |

## Writer node ids (Gate-confirmed, deploy-time values)
Confirmed by the Gate CTO via the CEG CTO (Gate main de90aab). Production presents CEG exactly `odoo-plasticos-sync` for Odoo's sync publisher and `enrichment-engine` for EIE, provided the operator deploys Gate's caller policy as documented. Gate evidence (Gate repository, not readable from CEG): routing/dispatch.py:123 sets `original_source_node` from `address.source_node`; boundary/ingress_validator.py:183-200 and :232-241 refuse any other node for the verified key; config/settings.py:387-395 allows one key per node; docs/runbooks/l9-deploy-go-live.md:113-134 maps keys to nodes:

| Gate key | Node | Allowed actions |
|---|---|---|
| `odoo-plasticos-sync-v1` | `odoo-plasticos-sync` | `["sync"]` |
| `enrichment-engine-prod` | `enrichment-engine` | `["sync","health-assess"]` |
| `odoo-plasticos-v1` | `odoo` | no `sync` action |

So `SYNC_WRITER_NODE_PROVENANCE={"odoo-plasticos-sync":"observed","enrichment-engine":"enriched"}` (the same ids as tests/integration/test_two_writer_lines.py:52-53).

Cross-check: each node in the Gate key table above whose key is allowed the `sync` action (the `original_source_node` Gate presents for that key; today `odoo-plasticos-sync` and `enrichment-engine`, not `odoo`) must equal a key of CEG's `SYNC_WRITER_NODE_PROVENANCE`; such a node with no key in the map has every row refused `writer_node_unmapped`. Do not compare against the keys of `L9_KEY_ALLOWED_ACTIONS_JSON`: that policy is keyed by Gate key id (e.g. `odoo-k1`, tests/e2e/constellation_odoo/FINAL_ODOO_E2E_REPORT.md:177), not by node id.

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
The Gate seam (40/40) and docker (22/22) rails run with none of the variables above set, per the Gate CTO via the master (relayed 2026-12-01; the Gate revision those results cover was not stated and is not verifiable from CEG). They prove Gate's side only. Gate lane 4k adds a contract-live configuration.

## Obligation key (#622)
Merged as main 4b010654 (l-obl-key, D24-D32). `graph_inference_content_key_enabled` defaults ON (D25); nothing to set.
- The outbound finding `provenance` string changes from `ceg:graph:<label>:<id>@<evidence_revision[:16]>/rules@<rule_revision[:16]>` to `ceg:graph:<label>:<id>/rules@<rule_revision[:16]>` (engine/feedback/graph_inference_trigger.py `_evaluation_row`, :564-568). The master found no parser of it in EIE `app/`, Gate or Gate_SDK, so this is a display and audit change only.
- Deploy note (D25 + D32): the first emission per obligation after deploy re-keys once. The one-time re-key applies only to new emissions (changed content, or no stored pending key); an identical resend of a pre-deploy pending or unconfirmed obligation keeps its stored key.
