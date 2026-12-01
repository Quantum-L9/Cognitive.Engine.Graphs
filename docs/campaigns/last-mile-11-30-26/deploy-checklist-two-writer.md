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

**Status: M9 answered DEPLOY (operator 2026-12-01 via master, ../DECISIONS.md).** CEG engine defaults stay off; the production deployment sets the values below. M9 authorises no deploy or configuration change by CEG: that remains the operator's own action. Option B (both flags on by default) is not taken. Verified against CEG main e79b1aaf, engine/config/settings.py.

Environment variables are the settings field names upper-cased with no prefix (`Settings.model_config` sets no `env_prefix`, engine/config/settings.py:59-64; the class docstring's "prefixed L9_" does not apply to these fields). Every startup refusal below is a pydantic `ValidationError` raised by a `Settings` model validator, so CEG does not start.

## Must set

| # | Variable | Required value | Default | Without it |
|---|---|---|---|---|
| 1 | `SYNC_PROVENANCE_PRECEDENCE_ENABLED` | `true` | `false` (settings.py:475) | Last write wins between writers; no provenance precedence, no admission check of `*_provenance` companions. |
| 2 | `SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED` | `true` | `false` (settings.py:486) | With (1) on and (2) off, a PlasticOS pack declaring `line_provenance` is withheld by the loader (not served or synced; see step 5 below). Only if it is served anyway (`UNVALIDATED_DOMAIN_PACKS_ENABLED=true`) does a sync reach row admission and get refused `Facility property 'line_provenance': provenance companion of no storable property declared beside it` (engine/sync/row_contract.py:227); once #630 merges that served case refuses startup instead. This is the l-p22-provenance-marker finding. With both off: the legacy stale-line delete and one shared `sync_version`. |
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

## Local enrich writer
`ENRICH_LOCAL_WRITER_ENABLED` must stay false until lane l-enrich-guard merges: before that, handle_enrich would accept generated `<X>_confidence` and `xenr_*` names outside the two-writer contract. Default `false` (engine/config/settings.py `enrich_local_writer_enabled`).

## What the operator sets, in order
Each step is one environment variable on the CEG service. Names are the settings fields upper-cased with no prefix. "Refused at startup" means CEG does not start and logs the quoted text.

Order: follow "Deploy order (M16)" below, recommended option A (EIE #455 + L5-GUARD on a CEG already running l-unlive-contract-refusal, then the CEG flags and writer map, then Odoo). The alternative, option B (CEG flags and writer map before EIE #455), is also stated there with its cost: enrichments EIE produces before #455 are refused `line_provenance_absent`, marked `failed_terminal` after one attempt, and need a re-convergence run. Why EIE #455 must not reach a CEG without either guard: a flags-off CEG without l-unlive-contract-refusal accepts EIE's enriched rows last-write-wins (generator.py:399-426) and its keyed line delete has no provenance filter (generator.py:546-562), so EIE would overwrite Odoo's observed values and delete Odoo's lines.

Deploy order (M16). Recommended order, not a deploy instruction; the operator executes deploys.

Precondition: l-unlive-contract-refusal (#639) is deployed on the target CEG before EIE #455.

RECOMMENDED order, option A. Valid only once BOTH M16 guards are merged and deployed: CEG l-unlive-contract-refusal (#639) and EIE #455 + L5-GUARD.
1. EIE with #455 + L5-GUARD, on a CEG that already runs l-unlive-contract-refusal (precondition).
2. CEG's four flags + writer map (the "Must set" table).
3. Odoo sync to shadow, then live.

Why each step is safe:
- EIE's guard sends no shared field until CEG's ack carries `ack_schema` `"l9.ceg.sync-ack/v1"` (contract live), and it defers those fields durably.
- CEG's default-ON refusal rejects any enriched-marked batch whole, before any write, while precedence is off.

Window between the guard and EIE #455 (CEG running l-unlive-contract-refusal, EIE not yet on #455):
- Only EIE #455 makes EIE's rows carry `line_provenance` / `X_provenance`. A pre-#455 EIE row has no enriched marker, so the guard does not refuse it: it is accepted exactly as today, last-write-wins (the known flags-off hazard, which option A closes by shipping #455 before the flags). No pre-#455 enrichment is refused in this window, and nothing is dropped.
- The residual in this window is today's last-write-wins for unmarked EIE rows, not a refusal.
- If a pre-L5-GUARD EIE did receive a failure packet, it classifies it RETRYABLE, retries up to 8 times (2 s doubling, capped at 300 s), then the intent is exhausted: noisy, but nothing is written.
- Evidence: code-read by the EIE CTO (EIE main b74e799 / 717a1a08), not a runtime proof.

Option B (CEG flags first): every enrichment EIE produces before it ships #455 is refused at CEG with `line_provenance_absent`. EIE marks that intent `failed_terminal` after ONE attempt and never re-drives it, so those enrichments are dropped and need a re-convergence run.

Guard (lands with l-unlive-contract-refusal, PR #639; M16): with `SYNC_PROVENANCE_PRECEDENCE_ENABLED` off and `SYNC_UNLIVE_CONTRACT_REFUSAL_ENABLED` on (its default), EIE-enriched batches are refused whole, before any write, with `TwoWriterContractNotLiveError`, which the EIE carve-out treats as terminal for the tenant. Observed or unmarked Odoo rows are unaffected.

Refusals by flag combination (the CEG guard of #639 is a runtime, per-batch refusal at `sync`, never a startup refusal):

| Condition | When | Result |
|---|---|---|
| Shipped defaults: `SYNC_PROVENANCE_PRECEDENCE_ENABLED` and `SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED` both `false` | startup | Boots. |
| The two-writer contract: `SYNC_PROVENANCE_PRECEDENCE_ENABLED`, `SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED`, `SYNC_WRITER_NODE_PROVENANCE` and `SYNC_ENRICHED_EXTENSION_CAPTURE_ENABLED` set together (steps 3-6) | startup | Boots. |
| `SYNC_PROVENANCE_PRECEDENCE_ENABLED=true` while `SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED=false`, with any served domain declaring `line_provenance` (plasticos does) | startup | Boot raises `LineProvenanceConfigurationError` (engine/boot.py:60, raised at :197-199); message from engine/config/settings.py:83-88: `sync_provenance_precedence_enabled is on but sync_writer_scoped_line_delete_enabled is off, and domain(s) <ids> declare 'line_provenance': the legacy stale-line delete would remove lines across writers. Turn sync_writer_scoped_line_delete_enabled on (two-writer contract) or sync_provenance_precedence_enabled off.` (#630, D37). |
| `SYNC_PROVENANCE_PRECEDENCE_ENABLED=false` and `SYNC_UNLIVE_CONTRACT_REFUSAL_ENABLED=true` (its default), a sync batch with any row carrying `line_provenance`, any `X_provenance` or any line item `provenance` exactly `enriched` | each `sync` request | The whole batch is refused before any write with `TwoWriterContractNotLiveError`: `Sync refused, nothing written: two_writer_contract_not_live: row <i> carries enriched provenance (<where>)` (#639, M16). CEG keeps running; observed and unmarked rows in other batches are written. |

1. `L9_GATE_SIGNING_KEY_IDS` = the key ids Gate signs with (staging/prod). Wrong: unset in staging/prod refuses startup: `L9_GATE_SIGNING_KEY_IDS is required in staging/prod (GATE-KEY-01): …` (chassis/node_app.py).
2. Leave at their default `true`: `SYNC_DECLARED_PROJECTION_ENABLED`, `BUYER_LINE_IDENTITY_ENABLED`, `INGRESS_PACKET_AUDIT_ENABLED`. Wrong: any of them `false` together with step 4 refuses startup: `sync_writer_scoped_line_delete_enabled requires <names of the ones that are off>`.
3. `SYNC_WRITER_NODE_PROVENANCE` = `{"odoo-plasticos-sync":"observed","enrichment-engine":"enriched"}` (exact JSON). Wrong:
   - a value other than `observed`/`enriched`, or a blank or padded node id, refuses startup: `sync_writer_node_provenance maps [<nodes>] outside ['enriched', 'observed']`;
   - unset, empty, or a sync-sending Gate node missing from it: CEG starts, and every row from that node is refused at sync with reason `writer_node_unmapped`.
4. `SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED` = `true`. Wrong: `true` while step 5 is `false` refuses startup: `sync_writer_scoped_line_delete_enabled requires sync_provenance_precedence_enabled`.
5. `SYNC_PROVENANCE_PRECEDENCE_ENABLED` = `true`. Wrong: `true` while step 4 is `false`:
   - a plain domain pack declaring `line_provenance` is withheld by the loader: it is not served or synced (logged `Domain pack <id> not admitted: Domain '<id>' is withheld: … provenance companion of no storable property declared beside it …`), and a request for that domain fails as a domain the loader does not serve;
   - only if the pack is served anyway (`UNVALIDATED_DOMAIN_PACKS_ENABLED=true`) does a sync reach row admission and get refused `Sync refused, nothing written: … provenance companion of no storable property declared beside it`; once #630 merges, that served case instead refuses startup (`LineProvenanceConfigurationError`): `sync_provenance_precedence_enabled is on but sync_writer_scoped_line_delete_enabled is off, and domain(s) <ids> declare 'line_provenance': the legacy stale-line delete would remove lines across writers. Turn sync_writer_scoped_line_delete_enabled on (two-writer contract) or sync_provenance_precedence_enabled off.`
6. `SYNC_ENRICHED_EXTENSION_CAPTURE_ENABLED` = `true`. Wrong: `true` while step 4 is `false` refuses startup: `sync_enriched_extension_capture_enabled requires sync_writer_scoped_line_delete_enabled`.
7. Leave `SYNC_EXTENSION_PROMOTION_ENABLED` at its default `true` (D22), `ENRICH_LOCAL_WRITER_ENABLED` at `false` (see "Local enrich writer"), and `UNVALIDATED_DOMAIN_PACKS_ENABLED` at `false`.
8. `GRAPH_INFERENCE_DELIVERY_ORDERING_ENABLED`: #631 merged (efa6b16c); default ON (D38). Leave it at its default.

Steps 3-6 are one change: set them together, then start CEG once.
