<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs, contracts]
tags: [campaign, last-mile, two-writer, sync, l10]
owner: engine-team
status: active
/L9_META -->

# FROZEN addendum A2 to two-writer contract v1 (+A1, A1.1) — 2026-12-01

Applies when `sync_enriched_extension_capture_enabled` is on (requires `sync_writer_scoped_line_delete_enabled`). v1 consumers keep working.

**(a)** Undeclared enriched keys travel ON THE ROW ITSELF (and on line items), flat, beside declared properties; no reserved map. CEG classifies each key against the published pack: declared → normal path; undeclared on an enriched row/item → captured as `xenr_<name>` (D18) within bounds (D21); undeclared on an observed row/item → dropped and counted in `undeclared_properties` (unchanged). A key matching a declared property name is never captured. Every captured key is reported by name in the ack, so a typo of a declared name is visible.

**(b) Confidence:** optional companion `X_confidence`: float, finite, 0.0 <= v <= 1.0, for any enriched value X, declared or captured, on rows and line items. Storage: declared X → `X_confidence` beside X; captured X → `xenr_X_confidence`. Confidence moves with its value: written only when X is written; removed when an observed value replaces X; not written when X is kept by precedence. Observed rows: `X_confidence` is not part of the observed contract; it is dropped and counted. An invalid confidence refuses the whole row with `confidence_invalid`. Captured values keep provenance enriched (`xenr_X_provenance = "enriched"`).
Semantics of the value: producer-defined, uncalibrated; see EIE M-XCONF.

**(c) Ack:** all v1 fields unchanged and `ack_schema` stays "l9.ceg.sync-ack/v1". Added: `ack_extensions`: "l9.ceg.sync-ack/v1.1"; `extensions`: `{ captured: {<key>: <count>}, rejected_rows: <int> }`; two new `rows[].reason` values: `extension_property_rejected` (bounds: >32 keys, value >4 KiB, bad name, non-scalar), `confidence_invalid`. v1 consumers must treat an unknown reason as a refusal.

**Omission:** an enriched row with no extension keys (e.g. EIE graph-only enrichment switched off for that run) leaves previously captured `xenr_*` values and their confidences untouched; omitted = no change; an explicit null never clears a captured value. Captured values are removed only by promotion (D22: copied into the declared property where it is null, then the `xenr_` copy removed).

**Never scored:** captured keys reach no gate, score or traversal until a reviewed pack declares them; pack admission refuses `xenr_` declarations; a contract test asserts compiled gate/scoring/traversal Cypher never contains `xenr_`.

## A4 (clarification of A2 (b), 2026-12-01, M-XCONF-2; not a new wire field)

Whenever an enriched write changes or re-writes X and carries no `X_confidence`, CEG removes the stored confidence (declared: `X_confidence`; captured: `xenr_X_confidence`). A value kept by precedence, or an omitted X, leaves its confidence untouched. No wire change; an explicit clear marker (option B) and documenting the limit (option C) were rejected.
