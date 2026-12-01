<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, contracts]
tags: [campaign, last-mile, two-writer, sync]
owner: engine-team
status: active
/L9_META -->

# FROZEN two-writer contract v1 + A1 + A1.1 (CEG buyer lines; master forwarded to EIE, Gate, Odoo)

**Wire:** TransportPacket unchanged; all below is sync-action payload content.

**Flags:** `sync_writer_scoped_line_delete_enabled` (new, default False; contract applies only when True); requires `sync_provenance_precedence_enabled` True, `sync_declared_projection_enabled` True, `buyer_line_identity_enabled` True (refuse to start otherwise).

**Row** (one sync row = one buyer facility; pack-declared row properties): `<idproperty>`: string; `line_provenance`: "observed"|"enriched" (REQUIRED row property; Odoo observed, EIE enriched); `sync_version`: int (monotonic per writer); governed node property X + `X_provenance` (Odoo MUST send observed for every X sent); `<lines field>`: list[LineItem] | omitted.

**LineItem:** `line_id`: string (REQUIRED; bare decimal string of Odoo plasticos.material.profile.id; same from both writers); `provenance`: "observed"|"enriched" (REQUIRED; equals the row's line_provenance); child node id; governed line properties.

**List semantics:** omitted/null → no line created/updated/removed; `[]` → removes stored keyed lines whose stored provenance equals line_provenance (legacy unlabelled lines count as observed); `[items]` → upsert, remove same-provenance keyed lines not in the list.

**Storage (internal):** `sync_version_observed`, `sync_version_enriched` on the facility node; a row is stale only against its own writer's version.

**Value rules:** enriched never overwrites a non-null observed value; enriched may fill a null on an observed line (line stays observed); observed sync never removes enriched lines; enriched sync never removes observed or legacy lines; unkeyed edges never removed; refusal is whole-row.

**Response** (sync result; status, entity_type, synced_count, stale_count, rejected_count unchanged): `ack_schema` "l9.ceg.sync-ack/v1"; `rows`: [{id, outcome: refused|stale, reason, stored_version, incoming_version}] (max 100); `rows_truncated`; `lines`: {upserted, removed_stale, retained_foreign, retained_legacy, unkeyed_skipped}.

**Reasons:** line_provenance_absent | line_provenance_invalid | line_provenance_mismatch | item_provenance_absent | line_id_absent | node_provenance_not_observed | line_provenance_not_permitted_for_node | writer_node_unmapped | stale_sync_version.

**A1 (DG2 = C):** Gate attests the caller only via `provenance.original_source_node` on the re-signed packet; CEG owns map `sync_writer_node_provenance` (engine/config/settings.py, env `SYNC_WRITER_NODE_PROVENANCE` JSON); each row's line_provenance must equal map[original_source_node]; mismatch → line_provenance_not_permitted_for_node; unmapped/absent node → writer_node_unmapped (every row of that sync refused). EIE node as CEG sees it: enrichment-engine.

**A1.1 (D15–D17):** engine default map `{}` (deployment sets it; PlasticOS value `{"odoo-plasticos-sync":"observed","enrichment-engine":"enriched"}`); enriched row carrying any X_provenance "observed" refused whole with line_provenance_mismatch; on first write under the flag seed sync_version_observed from legacy sync_version, sync_version_enriched starts absent.

## Addendum A3 (2026-12-01) — complete sync ack member set

With `sync_writer_scoped_line_delete_enabled` on and a two-writer target (CEG main ae58526, engine/handlers.py handle_sync), the sync result is ONE flat object carrying the legacy summary members and the v1 ack members.

**Always present (two-writer target):** status ("success"), entity_type, synced_count, stale_count (handlers.py:1805-1806 all-refused path; 1917-1921 + 1934-1938 normal path); ack_schema, rows, rows_truncated, lines (engine/sync/row_contract.py:1375-1380, merged by `result.update(ack)` at handlers.py:1938).

**Conditional legacy members:** undeclared_properties (only when undeclared keys were dropped, handlers.py:1922-1923); unmatched_count (only when sync_count_from_write_result and batchstrategy UNWINDMATCHSET, handlers.py:1942-1947); rejected_count (only when causal edge validation rejected rows, handlers.py:1948-1949).

**Edge case:** when causal edge validation rejects every row the result is `{status: "all_rejected", entity_type, synced_count: 0, rejected_count}` with NO v1 ack members (handlers.py:~1870-1876); a v1 consumer must treat a result without ack_schema as non-two-writer and classify by status.

**Rule:** a v1/v1.1 ack may also carry the legacy summary members status, entity_type, synced_count, stale_count, undeclared_properties, unmatched_count, rejected_count; consumers ignore them when classifying rows; with A2 (v1.1) also ack_extensions and extensions; any other unknown member is refused. The authoritative A3 text is the master's; record its id when issued.
