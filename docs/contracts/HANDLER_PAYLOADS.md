<!-- L9_META
l9_schema: 1
origin: l9-template
engine: graph
layer: [docs, contracts]
tags: [L9_TEMPLATE, contracts]
owner: platform
status: active
/L9_META -->

<!-- L9_TEMPLATE: true -->
# L9 Handler Payload Contract

## Rule
Every action handler has a FIXED payload schema. Agents must validate
incoming payloads against these schemas before processing.

## match

> TASK-040 / ADR-106: prefer `engine.models.payloads.MatchRequest` / `MatchResponse` (payload-only; no transport fields; no ungoverned weights).
>
> RU-012 (`MATCH_REQUEST_CONTRACT_ADMISSION`, default on, R1a-DEC-04 "admit both"): the
> match action accepts both shapes. A payload carrying `contract_version` is admitted as
> `MatchRequest` against `DomainContract.from_spec(<tenant's pack>)` (its `domain` must be
> the tenant's, its `direction` declared, unknown and transport fields refused; any failure is
> a `ValidationError`) and mapped onto the legacy internals: `direction` -> `match_direction`,
> `query.facts` -> `query`, `top_n` -> `top_n`. `query_id`, `query_entity_ref`,
> `evidence_summary`, `governed_filters`, `projection_version`, `policy_ref` and
> `field_dictionary_version` are validated but not used by the match. A payload without
> `contract_version` is the legacy `MatchPayload` below, unchanged. The response is the legacy
> `MatchResponse` in both cases (`MatchResponse` emission is not implemented).
```python
class MatchPayload(BaseModel):
    query: dict[str, Any]  # Entity attributes to match against
    match_direction: str  # e.g., "buyer_to_seller"
    top_n: int = 10  # Max candidates to return (1-1000)
    weights: dict[str, float] = {}  # Override scoring dimension weights
    filters: dict[str, Any] = {}  # Additional Cypher filters


class MatchResponse(BaseModel):
    candidates: list[dict[str, Any]]
    query_id: str
    match_direction: str
    total_candidates: int
    execution_time_ms: float
    match_id: str  # OUTCOME-BIND only (OUTCOME_EVALUATION_BINDING_ENABLED): equal to query_id
```

> OUTCOME-BIND (`OUTCOME_EVALUATION_BINDING_ENABLED`, default off; VERIFY PREREG F4): the
> response adds `match_id`, the same value as its per-call `query_id`, named as the
> `match_id` that `outcomes` takes. With `MATCH_EVALUATION_COORDINATES_ENABLED` also on, the
> `evaluation.evaluation_id` and `evaluation.spec_digest` the caller passes to `outcomes` are
> in the same response. Off: no `match_id` key; the response is byte-identical. See
> `docs/FEATURE_GATES.md` "Outcome evaluation binding".

> ADR-115 (`MATCH_PARAMETER_GROUPS_ENABLED`, default off): with the flag on, a pack that declares
> `parametergroups` limits the distance to a candidate. A request may send its own tiers as
> `query.<group name>` = `{schema, tiers}`. The response adds `parameter_groups.<group name>` =
> `{schema, outcome, applied_tiers, evaluated, load_weight_absent, adjustments, reason}`. `outcome` is
> `applied`, `defaulted`, `clamped` or `refused`; an unknown outcome or reason reads as `refused`. The
> request is never refused over the group. Off, or without a group: no such key. See
> `docs/FEATURE_GATES.md` "Parameter groups".
>
> `reason` is null unless `outcome` is `refused`. The vocabulary is frozen, nine codes:
>
> | `reason` | Limit applied | `load_weight_absent` |
> |---|---|---|
> | `schema_mismatch`, `tier_count`, `member_missing`, `member_invalid_type`, `load_not_increasing`, `full_score_exceeds_max`, `max_miles_decreasing` | the pack's own tiers | `false` |
> | `load_weight_absent`: the request carries no usable key value | none | `true` |
> | `origin_absent`: the request carries no usable coordinates | none | `false` |
>
> With either of the last two, `applied_tiers` is empty, the limit in `evaluated` is null and
> `adjustments` says in a sentence that no limit applied.

> SCR-13 / L10 (`CONFIDENCE_FLAG_LIST_ENABLED`, default on): with `confidence_check_enabled`
> on, every candidate carries `confidence_flag: list[str]` — `[]` when no check fired,
> otherwise the flags in check order (`monoculture`, then `low_dimensional_agreement`).
> `confidence_detail` appears only beside a non-empty list. Both producers (weighted and raw
> monoculture) share this shape. With the checks off the key is absent. Off, the historical
> shape returns: absent for none, a bare string for one flag, a list for two. That
> rollback shape is outside the published contract: the draft schema and the native
> `MatchCandidate` model are array-only. The native model holds `None` for a stage
> that did not run and serializes it as no field, never as `[]` (CEG-16). See
> `docs/FEATURE_GATES.md` §39a.
>
> ```python
> # WRONG — in list mode a flagged candidate never equals a bare string
> if candidate.get("confidence_flag") == "monoculture": ...
> # RIGHT — test list membership; [] means the checks ran and nothing fired
> if "monoculture" in candidate.get("confidence_flag", []): ...
> ```

> SI-06 (`PARETO_PRECUT_ENABLED`, default off): when on and the tenant's pack declares
> `decision_arbitration` (`enabled: true`, at least one `pareto_config.objectives` entry),
> which candidates fill `top_n` and their order are decided by Pareto front over the declared
> objectives on a bounded pool (`precut_pool_limit(top_n)`: 4 x `top_n`, at most 1000, never
> fewer than `top_n`), not by the composite `score` alone. Order: front rank ascending, then
> `score` descending, then candidate id ascending; candidates missing an objective value come
> last and are listed in `pareto.arbitration.precut.unranked_ids`. `pareto.arbitration` then
> describes the pool and gains a `precut` block (`pool_limit`, `pool_size`, `returned`,
> `cut_count`, `front_ranks`, `unranked_ids`) and no `trimmed_ids`. Off, or without declared
> objectives: the response is unchanged. See `docs/FEATURE_GATES.md` §36.


## sync

`handle_sync` takes and returns plain dicts: the engine defines no `SyncPayload` or
`SyncResponse` class. On the SDK path the returned dict is the payload of a `response`
packet, unchanged (`chassis/handler_registration.py`), whatever its `status`. A refusal
of the batch is an exception, which the SDK turns into a `failure` packet whose
`payload["error"]` is the exception's class name.

**Access refusals, on every action that makes the check.** Two class names are part of
the wire contract. A consumer compares `payload["error"]` for equality; the same request
is refused again until the operator changes this node's configuration or the tenant's
pack, so sending it again is no use.

| `payload["error"]` | `payload["message"]` |
|---|---|
| `TenantNotAllowedError` | `Action '<action>' refused: the requesting tenant is not on this node's tenant allowlist`, or `... this node has no tenant allowlist configured` (production only) |
| `CapabilityNotGrantedError` | `Action '<action>' refused: the tenant's domain pack does not grant it '<capability>'`, or `... capability checks are switched off on this node, so nothing is granted` (never in dev, local or test) |

Both are `ValidationError`s (HTTP 422 on the legacy chassis). The message never names a
tenant or lists the allowlist. The `score` action's own grant check still answers
`AuthorizationError`. Any other failure, an unreachable database included, carries neither
name.

Everything in this section is read from `engine/handlers.py::handle_sync` and the
functions it calls.

### Request

| Key | Required | Use |
|---|---|---|
| `entity_type` | yes | Last path segment of one of the tenant's sync endpoints (`/v1/sync/facilities` is `facilities`). No such endpoint: `ValidationError`. |
| `batch` | yes | A non-empty JSON array of row objects. Not an array, or empty: `ValidationError` (`Sync batch must be a non-empty list`). |
| `edge_type` | no | Read only on a node endpoint whose tenant pack sets `causal.enabled`. Each row is then validated as a causal edge of this type and a rejected row is removed before the write (`rejected_count`). |

No other top-level key is read.

**Batch size.** The handler sets no upper bound on a node batch. A relationship
endpoint (`targetedge`) takes 1 to 500 rows (`MAX_RELATIONSHIP_BATCH`,
`engine/sync/generator.py`); outside that the batch is refused with
`relationship batch must hold 1..500 rows, got <n>`. The SDK refuses an ingress packet
whose JSON is larger than `max_packet_bytes` (SDK default 262,144 bytes, env
`L9_MAX_PACKET_BYTES`) before the handler runs.

### Response: node endpoint (`targetnode`)

A member in the conditional tables is absent when its condition does not hold. It is
never sent as `null`.

Always present:

| Member | Shape | Value |
|---|---|---|
| `status` | `"success"` or `"all_rejected"` | `"all_rejected"` only when causal validation removed every row (see below). A row refused by the two-writer admission does not change it: a batch whose every row was refused still answers `"success"`. |
| `entity_type` | string | The request's `entity_type`. |
| `synced_count` | int | The rows the write applied (next paragraph). |

`synced_count` is the number of rows that reached the write, after the two-writer
admission and causal validation each removed their rows; minus `stale_count` when that
member is present. On an `UNWINDMATCHSET` endpoint with `SYNC_COUNT_FROM_WRITE_RESULT`
(default on, RU-060) it is instead the write's own count: the rows that matched an
existing node and were not stale. On an `UNWINDMERGE` endpoint it includes the rows
counted in `unmatched_count`: they needed no write.

Conditional:

| Member | Shape | Condition and value |
|---|---|---|
| `stale_count` | int, 0 or more | Present when the two-writer contract applies to the endpoint (always, `0` included), or when `SYNC_PROVENANCE_PRECEDENCE_ENABLED` is on and the target node declares an int `sync_version`. The rows whose `sync_version` is below the stored version; they are not written. |
| `unmatched_count` | int | `UNWINDMATCHSET` with `SYNC_COUNT_FROM_WRITE_RESULT` only: the rows that reached the write, minus `synced_count`, minus `stale_count`. |
| `unmatched_count` | int, 1 or more | `UNWINDMERGE` with `SYNC_INCOMPLETE_ROW_UPDATE_ONLY_ENABLED` (default on): the rows that omit a property the pack requires of the target node and a database constraint enforces, and name no existing node. Such a row can only update, so nothing of it is written and no node is created. Omitted when there was none. An enriched row is excepted: it fails the batch (`ExecutionError`). |
| `rejected_count` | int, 1 or more | The rows causal validation removed (`edge_type` on a pack with `causal.enabled`). Omitted when none was removed. |
| `undeclared_properties` | `{"<key path>": int}` | `SYNC_DECLARED_PROJECTION_ENABLED` (default on) and at least one undeclared key was dropped. The key path is `<key>` on the row, `<field>[].<key>` in a list item, `<field>.<key>` in a map; the value counts how often it was dropped. Sorted by key path. A key that enriched extension capture stored (`extensions`) is not counted. |
| `taxonomy_unlinked` | `{"<EDGE_TYPE>": int}`, each 1 or more | `SYNC_TAXONOMY_UNLINKED_REPORT_ENABLED` (default on) and at least one taxonomy edge was not written because its target node does not exist. With `SYNC_TAXONOMY_MISSING_TARGET_REFUSED_ENABLED` on, that batch is refused instead. |
| `taxonomy_unlinked_unavailable` | `true` | The taxonomy target check failed while `SYNC_TAXONOMY_MISSING_TARGET_REFUSED_ENABLED` is off: the batch was written and the report is unknown, not zero. Never `false`. |

**Two-writer ack.** The two-writer contract applies when
`SYNC_WRITER_SCOPED_LINE_DELETE_ENABLED` is on and the endpoint's target node declares
`line_provenance` (`docs/FEATURE_GATES.md` §39, "Two writers on buyer lines"). The
response then always carries these five members together:

| Member | Shape |
|---|---|
| `stale_count` | int, 0 or more |
| `ack_schema` | `"l9.ceg.sync-ack/v1"` |
| `rows` | array of at most 100 row objects (next table) |
| `rows_truncated` | bool: `true` when more than 100 row objects existed |
| `lines` | `{"upserted": int, "removed_stale": int, "retained_foreign": int, "retained_legacy": int, "unkeyed_skipped": int}`, summed over the rows written; a stale row adds nothing |

`rows` names only what was not applied as sent. A row written in full has no entry.
Refused rows come first, in batch order; the entries of the rows that reached the write
follow, in the order the write returns them (it applies rows in batch position).

| `outcome` | Object | When |
|---|---|---|
| `refused` | `{"id": string, "outcome": "refused", "reason": string, "stored_version": null, "incoming_version": int or null}` | The admission refused the row. Nothing of it is written; the other rows proceed. |
| `stale` | `{"id": string, "outcome": "stale", "reason": "stale_sync_version", "stored_version": int or null, "incoming_version": int or null}` | The row's `sync_version` is below its writer's stored version. Nothing of it is written. |
| `no_op` | `{"id": string, "outcome": "no_op", "reason": "withdrawal_not_newer", "field": string, "stored_version": int or null, "incoming_version": int or null}` | `SYNC_ENRICHED_WITHDRAWAL_ENABLED`: the row lists `field` in `withdrawn_fields`, the stored provenance of `field` is enriched, and the row's `sync_version` is not above the stored enriched version. Nothing is removed. |
| `not_applicable` | `{"id": string, "outcome": "not_applicable", "reason": "withdrawal_not_applicable_observed", "field": string, "stored_version": int or null, "incoming_version": int or null}` | `SYNC_ENRICHED_WITHDRAWAL_ENABLED`: the row lists `field` in `withdrawn_fields` and the stored provenance of `field` is observed. The value is left as stored. |

`id` is the row's id property as a string, `""` when the row carries none.
`incoming_version` is the row's `sync_version`, and `stored_version` the writer's stored
one; each is `null` when absent or not an integer.

The `reason` of a `refused` row is one of:

| Applies | Reasons |
|---|---|
| always | `line_provenance_absent`, `line_provenance_invalid`, `line_provenance_not_permitted_for_node`, `writer_node_unmapped`, `node_provenance_not_observed`, `line_provenance_mismatch`, `item_provenance_absent`, `line_id_absent` |
| `SYNC_ENRICHED_EXTENSION_CAPTURE_ENABLED` | `extension_property_rejected`, `confidence_invalid` |
| `SYNC_ENRICHED_WITHDRAWAL_ENABLED` | `withdrawal_requires_enriched_row`, `withdrawal_field_not_governed` |
| `SYNC_CONFLICT_MARKER_ENABLED` | `conflict_marker_pii_field`, `conflict_marker_field_not_governed`, `conflict_marker_invalid` |

Two more members ride on the two-writer ack, each under its own flag (both default off):

| Member | Shape | Condition and value |
|---|---|---|
| `withdrawals` | `{"withdrawn": [{"id": string, "field": string}], "not_applicable_observed": [{"id": string, "field": string}]}` | `SYNC_ENRICHED_WITHDRAWAL_ENABLED` and at least one row reached the write. `withdrawn` names each stored enriched value the write removed; `not_applicable_observed` each listed field left as stored because it is observed. Both arrays are always present, empty when nothing applies. |
| `ack_extensions`, `extensions` | `"l9.ceg.sync-ack/v1.1"` and `{"captured": {"<key path>": int}, "rejected_rows": int}` | `SYNC_ENRICHED_EXTENSION_CAPTURE_ENABLED`. `captured` counts each captured key (`<key>` on the row, `<field>[].<key>` on a line item) over the rows that reached the write and were not stale, sorted by key path. `rejected_rows` counts the rows refused `extension_property_rejected` or `confidence_invalid`. `ack_schema` stays `l9.ceg.sync-ack/v1`. |

**Every row refused by the admission.** Nothing is checked further and nothing is
written. The response is `status: "success"`, `entity_type`, `synced_count: 0`,
`stale_count: 0`, `ack_schema`, `rows`, `rows_truncated` and `lines` (every count `0`),
plus `ack_extensions` and `extensions` under their flag. It carries no other member.

**Every row removed by causal validation.** Nothing is written. The response is exactly
`{"status": "all_rejected", "entity_type": string, "synced_count": 0, "rejected_count": int}`.

### Response: relationship endpoint (`targetedge`)

`RELATIONSHIP_SYNC_ENABLED` (default on); off, the endpoint is refused with
`FeatureNotEnabled`. A defective row refuses the whole batch and nothing is written,
except the one per-row refusal named below. The row contract is
`engine/sync/generator.py::normalize_relationship_rows`.

| Member | Shape | Value |
|---|---|---|
| `status` | `"success"` | |
| `entity_type` | string | The request's `entity_type`. |
| `synced_count` | int | The number of input rows (`len(batch)`). Identical repeats count, and so does a row refused alone under the withdrawal flag. |
| `created_count` | int | Evidence edges the write created. |
| `replayed_count` | int | Evidence edges already stored with identical content. |

With `RELATIONSHIP_WITHDRAWAL_ENABLED` (default off) the response adds
`relationship_ack_schema: "ceg.relationship_withdrawal_ack.v1"` and `relationship_rows`,
one object per input row, sorted by `index`:
`{"index": int, "evidence_ref": string or null, "op": string or null, "outcome": string, "stored_version": int or null, "incoming_version": int or null}`.
A `withdrawal_row_invalid` object also carries `"detail": string`; that row is refused
alone. The outcomes are listed in `docs/FEATURE_GATES.md` "Relationship-evidence
withdrawal".

### Response: `entity_type` `outcome`

While the tenant's feedback loop is effective (`FEEDBACK_ENABLED` and the pack's
`feedbackloop.enabled`), `entity_type: "outcome"` is not an endpoint lookup: each item
is written as an outcome. The response is
`{"status": "success", "entity_type": "outcome", "synced_count": int}`, where
`synced_count` counts the outcomes written; an item that is skipped or whose write
fails is not counted. With `OUTCOME_SCHEMA_UNIFIED` (default on) it adds
`rejected_count` (int, 1 or more) when causal validation refused the `RESULTED_IN` edge
of an outcome that was still written.

### Typed rows

CEG validates the batch against the tenant's spec. For a node
endpoint (`targetnode`), every row is checked against the properties its
`targetnode` declares before compliance logging and before any Cypher
(`SYNC_ROW_TYPE_VALIDATION_ENABLED`, default on). Types are JSON types, never
coerced: `string`, `int` (not bool), `float` (int or float, not bool, finite),
`bool`, `datetime` / `date` / `duration` (ISO-8601 strings), `enum` (a declared
value), `list<T>` (a JSON array whose every element is `T`, no nulls),
`map` (a JSON object checked against its declared `properties`). A childsync
field declared `list<map>` must be a JSON array of objects — a JSON-encoded
string is refused, not parsed. `required` applies to the endpoint's
`idproperty` and to map members; `nullable: false` refuses an explicit null.

Any defect refuses the whole batch — nothing is written — with
`SyncRowRejectedError` (a `ValidationError`, HTTP 422) whose message is
`Sync refused, nothing written: <n> defect(s): <defect>; <defect>; ...` and
whose `defects` attribute carries the same list. Every defect, every row:

```text
row 0 processed_polymers: expected list<map>, got string
row 1 processed_polymers[0]: expected map, got string
row 2 rate_per_ton: expected float, got string
row 3 processed_polymers[0].code: expected string (required), got missing
row 4 facility_id: expected string (required id), got missing
row 5 colour: expected no such declared property, got string   # only with SYNC_UNDECLARED_PROPERTY_REFUSAL_ENABLED
```

**Frozen class name.** `SyncRowRejectedError` is part of the wire contract. The SDK
failure packet carries the class name as `payload["error"]`; the defect list reaches
`payload["message"]` only with `expose_internal_errors`, otherwise the message is the
class name again. A consumer tells this refusal from any other failure by comparing
`error` with `"SyncRowRejectedError"` for equality. The refusal is deterministic: the
same rows are refused again until the rows, the tenant's spec or CEG's sync flags
change. The class defines no `problem` attribute, which would replace the class name in
the packet. A rename, alias or subclass is a contract change (`docs/FEATURE_GATES.md`
§31).

A typed-row defect never echoes a value, only its JSON type. Undeclared keys, with
`SYNC_UNDECLARED_PROPERTY_REFUSAL_ENABLED` off (default), are dropped — never
written — and counted by key path in `undeclared_properties`
(`{"colour": 2, "processed_polymers[].lot": 1}`). Only declared, storable
properties reach the node; a childsync child receives only the properties its
item map and its node both declare (a `managedby: static` child only when it
is created). Relationship endpoints (`targetedge`) keep their own row
contract (`engine/sync/generator.py::normalize_relationship_rows`).

**Ref namespace (D-13).** A node endpoint that declares `refnamespace` refuses the
whole batch when an id is not `<namespace>:<id>`. This is a plain `ValidationError`,
not `SyncRowRejectedError`: the namespace check runs before the typed-row check. Its
message is
`Sync refused, nothing written: row <i>: <idproperty> <id as sent> is not a graph ref <namespace>:<id> (max 256 chars, no whitespace)`
(the first 10 defects, joined by `; `), and it does echo the id. A missing id (absent
or null) is left to the typed-row check, as in `row 4` above (#846); with
`SYNC_ROW_TYPE_VALIDATION_ENABLED` off the namespace check refuses it too.


## outcomes

```python
class OutcomeFingerprint(BaseModel):
    active_dimensions: list[str] = []
    dimension_weights: dict[str, float] = {}  # stored as sorted-key JSON (RU-005)
    gates_passed: list[str] = []
    match_direction: str | None = None  # scopes the RESULTED_IN candidate lookup (RU-002)
    candidate_count: int = 0
    dimension_scores: dict[str, float] | None = None  # RU-006: per-dimension scores of the match
    was_selected: bool | None = None  # RU-006: whether the caller selected this candidate


class OutcomesPayload(BaseModel):
    match_id: str
    candidate_id: str
    outcome: Literal["success", "failure", "partial"]
    value: Any | None = None
    fingerprint: OutcomeFingerprint = OutcomeFingerprint()
    query_entity_id: str | int | None = None  # L8 item 3: optional, additive
    outcome_id: str | None = None  # FEEDBACK-IDEMP-01: caller-supplied replay key; absent = a new outcome
    evaluation_id: str | None = None  # OUTCOME-BIND: match evaluation.evaluation_id (e_<64 hex>), with spec_digest
    spec_digest: str | None = None  # OUTCOME-BIND: match evaluation.spec_digest (sha256:<64 hex>), with evaluation_id
```

`evaluation_id` / `spec_digest` (optional, additive; `OUTCOME_EVALUATION_BINDING_ENABLED`,
default off; VERIFY PREREG F4): the coordinates of the evaluation the outcome answers, copied
from the `match` response's `evaluation` block (GAP-4). They are a pair: one without the
other, a non-string, or a value not of the form above raises `ValidationError` before
anything is written. A `spec_digest` that is not the tenant's served revision raises
`OutcomeEvaluationMismatchError` (detail `outcome_evaluation_spec_mismatch`) before anything
is written, so an outcome cannot cite an evaluation made under another spec revision. An
accepted pair is stored on the outcome node as `evaluation_id` and `spec_digest`, in the
same write (both the new and the keyed form). A keyed replay (`outcome_id`) that supplies a
pair must name the pair stored with the outcome; a different pair, or a pair for an outcome first
recorded without one, raises `ValidationError` and changes nothing. Neither supplied: nothing is stored; a
binding is never invented. The sync `outcome` path does not take a binding. Flag off: both
keys are ignored and the write is byte-identical.

```python
# WRONG: half a binding; refused, nothing written
{"match_id": "q_0123456789ab", "candidate_id": "depot-1", "outcome": "success", "evaluation_id": "e_<64 hex>"}
# RIGHT: both coordinates from the same match response
{
    "match_id": "q_0123456789ab",
    "candidate_id": "depot-1",
    "outcome": "success",
    "evaluation_id": "e_<64 hex>",
    "spec_digest": "sha256:<64 hex>",
}
```

Scoring context from the recorded match (`OUTCOME_FINGERPRINT_FROM_RECORDED_MATCH_ENABLED`,
default off; WP3): the payload is unchanged, and a caller need send no `fingerprint` scores.
`match_id` is the key: it is the `query_id` of the match, which CEG finds in its own stored
response (`PacketStore.get_match_response`). `match_packet_id` is not: the wire packet id a
consumer holds is never a stored row. When the cited `candidate_id` was recommended in that
match, the outcome is written with the recorded `dimension_scores`, `active_dimensions` and
`candidate_count` in place of the caller's, and the recorded `dimension_weights` only when the
match recorded its effective weights (`MATCH_EVALUATION_COORDINATES_ENABLED` at match time).
`gates_passed`, `match_direction` and `was_selected` stay the caller's. A payload `spec_digest`
or `evaluation_id`, or a `fingerprint.match_direction`, that differs from the recorded match's
takes nothing from the record. Nothing resolved (no stored match, candidate not recommended, a
contradiction): the caller's fingerprint is written as before. The node also stores
`scoring_context_source` (`ceg_recorded_match` | `caller` | `none`),
`scoring_context_weights_recorded`, `scoring_context_candidate_rank` and
`scoring_context_match_packet_id`, and the response adds `scoring_context`. A malformed
fingerprint is still a `ValidationError`, before any store read. A keyed replay reads no store.
The sync `outcome` path does not take the record. Flag off: byte-identical. Prerequisites and
residual assumptions: FEATURE_GATES "Outcome fingerprint from the recorded match".

```python
# RIGHT: the outcome as a consumer reports it; CEG attaches what it served for depot-1
{"match_id": "q_0123456789ab", "candidate_id": "depot-1", "outcome": "success", "outcome_id": "deal-77"}
# response, flag on and the match resolved
{"status": "recorded", "outcome_id": "deal-77", "scoring_context": "recorded"}
# WRONG: relying on match_packet_id to find the match; it names no stored row
{"match_packet_id": "<wire packet id>", "candidate_id": "depot-1", "outcome": "success"}
```

Response (`OUTCOME_UNATTACHED_SIGNAL_ENABLED`, default off): the outcome is linked with
`RESULTED_IN` from the candidate whose declared id equals `candidate_id`. When the causal gate
allows that edge but no candidate matches, the outcome is still recorded and the response adds
`outcome_not_attached: true`. A causal rejection keeps `rejected_count: 1` and no signal. A keyed
write stores its candidate edge count and causal decision on the outcome
(`resulted_in_candidate_edges`, `resulted_in_permitted`), and a keyed replay is judged by them, so it reports the first write's signal whatever causal inputs the replay sends.
Flag off: no key, and the write is byte-identical.

```python
# candidate_id names no node: recorded, not linked
{"status": "recorded", "outcome_id": "out_0123456789ab", "outcome_not_attached": True}
```

`query_entity_id` (optional, additive; `OUTCOME_PREFERENCE_HISTORY_ENABLED`,
default on, FEATURE_GATES §30a): the declared id of the query entity the
outcome answers, on the `fingerprint.match_direction`'s `queryentity` label (or
the pack's only one). Given, and the pack declares a `preference_attention`
dimension for that direction, `handle_outcomes` also `MERGE`s
`(qe)-[:<outcome_relation>]->(o)`, stores the outcome under the dimension's
`success_property` and copies the candidate's community onto `o`, so the
dimension can read the history. The outcome and its history are written in
one transaction. A malformed id (empty, boolean, or an integer outside signed
64-bit), an ambiguous label, or a dimension reading an outcome node the writer
does not write raises `ValidationError` before anything is written. A keyed
replay is the same observation, so it raises `ValidationError` and changes
nothing when it names another query entity (its label for the direction, its
id, and the id property that resolved it, so a pack revision that moves the
label's id to another property cannot resolve the same value to another node),
names one for an outcome first recorded without one, or names another
`fingerprint.match_direction` than the first write, even with the same query
label and id (the direction is checked on every keyed replay, with or without a
history plan). A legacy binding, recorded before its label and id property
were stored, fails closed: a keyed replay of it raises `ValidationError` and
writes nothing, and it is never completed from graph evidence (that cannot tell
the query entity from the candidate reliably). Record such an outcome again
without `outcome_id`, or under a new `outcome_id` with the current pack. A keyed
replay links history only when the query entity resolves to exactly one node of
the direction's label and id property that does not carry the outcome's
`candidate_id`; no match, several matches (an id property without a uniqueness
constraint) or the candidate refuses the replay before any history edge is written. A pack whose history would write a property the outcome owns raises
`ValidationError` before anything is written; two dimensions may write one
property only in the same role from the same value or source (both the success
property with the same `success_value`, or both the community from the same
candidate property), and any other shared property is refused. A query entity
absent from the graph links nothing; the response adds
`preference_history: {query_entity_id, linked_dimensions}`. Omitted, null, or
flag off: unchanged.

```python
# WRONG: two query entity labels and no direction to choose one; refused before any write
{"match_id": "m-1", "candidate_id": "depot-1", "outcome": "success", "query_entity_id": "window-1"}

# RIGHT: fingerprint.match_direction names the direction whose queryentity label
# (here LaunchWindow) holds the entity with window_id "window-1"
{
    "match_id": "m-1",
    "candidate_id": "depot-1",
    "outcome": "success",
    "fingerprint": {"match_direction": "window_to_depot"},
    "query_entity_id": "window-1",
}

# WRONG: a keyed replay of out-1 (first recorded under window_to_depot) under another
# direction that shares the LaunchWindow label; refused, nothing changes
{
    "outcome_id": "out-1",
    "match_id": "m-1",
    "candidate_id": "depot-1",
    "outcome": "success",
    "fingerprint": {"match_direction": "express_window_to_depot"},
    "query_entity_id": "window-1",
}

# RIGHT: the replay repeats the first write's direction; a no-op
{
    "outcome_id": "out-1",
    "match_id": "m-1",
    "candidate_id": "depot-1",
    "outcome": "success",
    "fingerprint": {"match_direction": "window_to_depot"},
    "query_entity_id": "window-1",
}
```

Legacy binding (outcome out-2 recorded before its label and id property were stored):

```python
# WRONG: replay out-2 with its key and expect it to resolve to LaunchWindow window-2;
# the binding stores no label or id property, so the replay raises ValidationError and writes nothing
{
    "outcome_id": "out-2",
    "match_id": "m-2",
    "candidate_id": "depot-1",
    "outcome": "success",
    "fingerprint": {"match_direction": "window_to_depot"},
    "query_entity_id": "window-2",
}

# RIGHT: record the outcome again without a key (a new outcome), or under a new
# outcome_id with the current pack, which stores the full binding
{
    "match_id": "m-2",
    "candidate_id": "depot-1",
    "outcome": "success",
    "fingerprint": {"match_direction": "window_to_depot"},
    "query_entity_id": "window-2",
}
```

Replay resolution (keyed replay of out-1, query entity window-1 under `LaunchWindow.window_id`):

```cypher
// WRONG: two LaunchWindow nodes hold window_id "window-1", one of them the candidate;
// the replay is refused and no history edge is written to either.
(:LaunchWindow {window_id: "window-1"}), (:OrbitalDepot:LaunchWindow {depot_id: "depot-1", window_id: "window-1"})

// RIGHT: exactly one LaunchWindow node holds window_id "window-1" and it is not the
// candidate; the replay re-links that node only.
(:LaunchWindow {window_id: "window-1"})
```

RU-006 (`OUTCOME_SCHEMA_UNIFIED`, default on, R1a-DEC-02): `handle_outcomes` is
the canonical outcome writer. It creates one `feedbackloop.outcome_node_label`
node (default `TransactionOutcome`) carrying the fingerprint, plus
`dimension_scores` (JSON; null when omitted) and `was_selected`, which feed
`admin score_feedback` and `admin discover_weights`. A `dimension_scores` that
is not a map of finite numbers, or a non-boolean `was_selected`, raises
`ValidationError`. The sync `outcome` entity type (feedback-effective domains
only) writes each batch item — `match_id`, `chosen_candidate_id`, `outcome`,
optional `value` and `fingerprint` — through the same writer, mapping
`positive`/`negative`/`neutral` to `success`/`failure`/`partial`; items with any
other outcome or a malformed fingerprint are skipped.


## admin

```python
class AdminPayload(BaseModel):
    subaction: Literal["list_domains", "get_domain", "init_schema", "trigger_gds"]
    # Required for get_domain, init_schema, trigger_gds; must equal the packet tenant (RU-003)
    domain_id: str | None = None
    job_name: str | None = None  # Required for trigger_gds


class AdminResponse(BaseModel):
    # Varies by subaction — always a dict
    pass


class ServedRevision(TypedDict):  # engine/config/loader.py
    tenant_id: str  # == domain.id == pack directory
    sha256: str  # 64 lowercase hex
    version: str  # domain.version as admitted
    stage: str | None  # version's -<stage> suffix; None when unsuffixed
    source: Literal["receipt", "plain"]


# list_domains -> {"domains": list[str], "served_revisions": dict[str, ServedRevision]}
# get_domain   -> {"domain": <DomainSpec as JSON>, "served_revision": ServedRevision}
```

Served revision (issue #400 F4): `get_domain` and `list_domains` report, per
admitted tenant, which revision CEG serves, so an operator can confirm two
nodes serve the same bytes. The values are captured by the loader at admission,
from the same load that produced the spec beside them — never a second read.
`source: receipt` (`DOMAIN_PACK_RECEIPTS_ENABLED=true`) carries the
`revisions/<sha256>` digest the loader verified against its receipt;
`source: plain` carries the SHA-256 of the `spec.yaml` bytes it admitted. The
record holds no path and no spec content. A tampered or otherwise unadmitted
revision is refused as before and appears in neither list. `domains` and the
keys of `served_revisions` come from one admission pass and always match.

SERVED-SPEC-ID (`ADMIN_SERVED_REVISION_SCHEMA_VERSION_ENABLED`, default off):
each admin served revision (`get_domain`'s `served_revision`, every value of
`list_domains`' `served_revisions`) also carries `schema_version`. That is the
DomainSpec contract version the loader validates every spec against
(`DOMAIN_SPEC_SCHEMA_VERSION`, `engine/config/domain_spec_schema_version.py`).
It is engine-wide, because a spec file declares none. With the digest, version
and stage, an operator can confirm that two nodes serve the same revision under
the same contract. The flag changes admin only: the loader's `ServedRevision`
record, match `evaluation.served_revision` and the OUTCOME-BIND `spec_digest`
are unchanged. Off: the admin responses are byte-identical.

RU-003 (`ADMIN_TENANT_BOUND_DOMAIN`, default on): the identity contract binds a
tenant to the domain pack with the same id, so every domain-bearing admin
subaction (`get_domain`, `init_schema`, `trigger_gds`, `calibration_run`,
`score_feedback`, `generate_calibration_pairs`, `domain_density_report`,
`auto_tune`, `discover_weights`, `trigger_kge`, `kge_status`, `erase_subject`,
`gds_status`, `gds_trigger`, `gds_health`, `emit_inference_feedback`,
`evaluate`) takes `domain_id` absent (where optional; it defaults to the
tenant) or equal to the packet tenant. Anything else raises `ValidationError`
before any domain load or query. `evaluate` runs its matches as the packet
tenant. `list_domains` is not tenant-bound (it lists every admitted pack, and
now each pack's served revision).

`delegate_capability` binds `source_tenant` to the packet tenant. It requires a
previously registered, active parent capability owned by that tenant; the
requested actions and domain remain a monotonic subset of that parent, and a
negative expiry is refused. Payload fields cannot create a root capability.
The target tenant is recorded while the child capability is derived, before it
is registered and hashed.

### admin / apply_weight_proposal (WP5, 2026-12-20)

`admin` is an operator surface, not a Gate route. The subaction needs
`FEEDBACK_ENABLED` and the pack's `feedbackloop.enabled` (otherwise `status:
disabled`, as before) and takes one of three forms. A recalculation key
(`recalculation_id` or `revert_recalculation_id`) together with
`current_weights` or `proposed_weights`, or both recalculation keys, raises
`ValidationError`; without a recalculation key the payload is the computed
form, as before. See `docs/FEATURE_GATES.md` §34 "Approved admission".

| Form | Key | Type | Required | Meaning |
|---|---|---|---|---|
| Computed | `current_weights` | dict[str, number] | yes | Absolute dimension weights, as before |
| Computed | `proposed_weights` | dict[str, number] | yes | Deltas, as before. Returns `new_weights` clamped to `[0, 1]` and `persisted: false`; nothing is stored |
| Admit | `recalculation_id` | str (1-128) | yes | One recorded recalculation of the packet tenant (`DimensionWeightChange.recalculation_id`) |
| Revert | `revert_recalculation_id` | str (1-128) | yes | A recalculation whose admission is to be reverted |
| Admit, Revert | `dimensions` | list[str] (1-256, unique) | no | Subset to act on. Absent: every dimension of the recalculation (revert: every dimension admitted from it) |
| Admit, Revert | `approver` | str (1-128) | yes | Who approved, recorded with the change. A statement, not an authenticated identity |
| Admit, Revert | `reason` | str (1-1024) | yes | Why, recorded with the change |

The admit and revert forms act only with `LEARNED_WEIGHT_ADMISSION_ENABLED`
(default off); off they return `status: disabled` naming the flag, and the admit
form returns the same for a pack with `feedbackloop.signal_weights.enabled:
false`, whose learned weights the scorer never loads. A request is
all or nothing: one refused dimension refuses it, and the response lists every
selected dimension with its verdict. Response: `status`, `persisted`,
`recalculation_id`, `dimensions`, and `change_id` when this call wrote
(`docs/contracts/RETURN_VALUES.md` "Flag-gated forms of an action").

WRONG — weights supplied by the caller are never admitted; mixing the forms is a `ValidationError`:

```json
{"subaction": "apply_weight_proposal", "recalculation_id": "0c5f...", "proposed_weights": {"geo_proximity": 1.4},
 "current_weights": {"geo_proximity": 1.0}, "approver": "ops lead", "reason": "reviewed"}
```

RIGHT — the weight comes from the recorded, evidence-backed candidate:

```json
{"subaction": "apply_weight_proposal", "recalculation_id": "0c5f...", "dimensions": ["geo_proximity"],
 "approver": "ops lead", "reason": "reviewed the value lift of 2026-12-20"}
```

### admin / emit_inference_feedback (A3, 2026-11-22)

`admin` is an operator surface, not a Gate route, so this is not the locked
TransportPacket contract. With `GRAPH_INFERENCE_TRIGGER_ENABLED` off the
payload is unchanged: `entity` (dict), `entity_id`, optional `rules`,
`domain_id`, `pass_number`. With it on (it also needs
`GRAPH_INFERENCE_FEEDBACK_ENABLED`):

| Key | Type | Required | Meaning |
|---|---|---|---|
| `entity_type` | str | yes | A node sync endpoint of the tenant's spec (last path segment, as for `sync`); a relationship endpoint is refused |
| `entity_id` | str | yes | The node's declared `idproperty` value |
| `rules` | list[str] | no | Absent: every rule in `plugins.inference_rules`; `[]`: none; an unauthorized name raises `ValidationError` before any read |
| `retry` | bool | no | `true`: re-send the entity's recorded `pending` / `blocked` / `unconfirmed` obligation under its original idempotency key; nothing is re-evaluated |
| `domain_id` | str | no | Must equal the packet tenant (always, independent of RU-003) |
| `entity` | — | refused | A caller-supplied entity is not evidence; sending it raises `ValidationError` |

The entity is read from the graph scoped to the tenant. Response: `status`
(`inference_feedback_emitted`, `inference_feedback_not_emitted`,
`inference_feedback_retried`, `nothing_to_retry`), `entity_id`, `rules_run`,
`results_produced`, `dispatch` (the egress result plus `delivery_status` —
`accepted` only on EIE's complete intake ack — and `delivery_detail`), and
`trigger` (`evaluated`, `decisions`, `pending`, `skipped`). Delivery is awaited
here; after `sync` it never is. See `docs/FEATURE_GATES.md` §13.

WRONG (flag on) — a caller-asserted entity is refused with `ValidationError`:

```json
{"subaction": "emit_inference_feedback", "entity": {"employee_count": 40}, "entity_id": "c1"}
```

RIGHT (both flags on) — the entity is read from the tenant's graph:

```json
{"subaction": "emit_inference_feedback", "entity_type": "aging-caves", "entity_id": "c1"}
```


## health-assess (HEALTH-01)

The canonical health route. Gate owns the action name for `ceg`; it is the
only advertised way to reach `engine/health/api.py`. `admin` is never
advertised, so health is not routed through `admin` — the same three
subactions remain on `admin` only as a direct operator surface in dev.

```python
class HealthAssessPayload(BaseModel):
    subaction: Literal["health_assess", "health_batch_assess", "health_report"]
    domain: str | None = None  # HEALTH-05: absent or equal to the packet tenant; anything else is rejected
    # Remaining keys are the subaction's own request model in engine/health/health_schemas.py
    # (HealthAssessmentRequest, BatchHealthRequest) or, for health_report, entity_id.


class HealthAssessResponse(BaseModel):
    # The subaction's own response model (EntityHealthResponse, BatchHealthReport, HealthReport);
    # {"status": "disabled", ...} while HEALTH_API_ENABLED is off.
    pass
```

Any other `subaction` raises `ValidationError` (`action="health-assess"`);
nothing else `handle_admin` offers is reachable from this action.


## enrich (CEG-ENRICH-GATE)

CEG's local Cypher-property writer (`handle_enrich`). It is **not** a Gate
route: Gate owns the action name `enrich` for EIE, `engine/spec.yaml` never
advertises it, and no checked-in `L9_ALLOWED_ACTIONS` lists it. It is
registered in `ACTION_HANDLERS`, so a deployment that allowlists `enrich`, or
the dev-only legacy `/v1/execute` chassis, can still dispatch to it. It ships
dormant behind `ENRICH_LOCAL_WRITER_ENABLED` (default `False`).

```python
class EnrichItem(BaseModel):
    property: str  # sanitize_label(); refused if sync-owned or `_`-prefixed
    expression: str  # _sanitize_expression() whitelist, see below


class EnrichPayload(BaseModel):
    entity_type: str  # node label; sanitize_label()
    entity_ids: list[str] = []  # optional; filters on the label's declared id property ($entity_ids)
    enrichments: list[EnrichItem] = []


class EnrichResponse(BaseModel):
    status: Literal["success"]
    enriched_count: int
    entity_type: str
    tenant: str
```

Order of refusal, each before any Cypher runs:

1. Flag off → `FeatureNotEnabled` (`flag="ENRICH_LOCAL_WRITER_ENABLED"`, HTTP
   422). No spec load, no graph access, nothing written.
2. Tenant allowlist (`_validate_tenant_access`) and the tenant's `enrich`
   capability, unchanged.
3. `entity_type` missing → `ValidationError`. Label and every property name go
   through `sanitize_label()` (`ValueError` on anything outside
   `[A-Za-z_][A-Za-z0-9_]*`).
4. Each `expression` passes `_sanitize_expression()`: a literal, or an
   expression built only from `n.<property>` reads, `$name` parameters, the
   whitelisted scalar functions and arithmetic. Clause keywords (`CALL`,
   `MATCH`, `SET`, `MERGE`, `DELETE`, ...), comments, `apoc`/`gds`/`dbms`/`db.`
   and every character outside letters, digits, `_`, `+-*/%(),.$` and space
   are refused, so an expression cannot add a clause, a map, a list, a label
   or a second assignment. It is caller-supplied and is never pack-supplied.
5. Any `_`-prefixed property (e.g. `_tenant`) → `ValidationError`.
6. Any property the pack assigns to `sync` on the target label → `ValidationError`
   naming the properties; one owned property refuses the whole call. Sync
   ownership: for every node sync endpoint whose `targetnode` is the label, its
   `idproperty`, every property the ontology declares on that node,
   `fieldsupdated`, and its taxonomy and childsync row fields; and for every
   childsync whose `targetnode` is the label, its `targetid` and every property
   declared on that child node. A label no sync endpoint writes owns nothing.

The write is a single `MATCH (n:<label>) [WHERE n.<id> IN $entity_ids] SET
n.<prop> = <expr>, ...` on the tenant's own database (`domain_spec.domain.id`).


## Validation Pattern

```python
async def handle_match(tenant: str, payload: dict[str, Any]) -> dict[str, Any]:
    validated = MatchPayload.model_validate(payload)  # Raises ValidationError
    # Use validated.query, validated.match_direction, etc.
```

```

## Admin Subaction Registration (CONTRACT-23)

`handle_admin` dispatches on a `subaction` key. Two rules:

1. **Resolve it through `_require_key()`** — never `payload.get("subaction")`. A missing
   key must raise, not fall through to a default branch.
2. **Names are `snake_case`** — matching `[a-z][a-z0-9_]*`. No camelCase, no dots, no
   spaces.

```python
# ✅
subaction = _require_key(payload, "subaction", "admin", tenant)
if subaction == "trigger_gds_job":
    ...

# ❌
subaction = payload.get("subaction", "describe")   # silent default
if subaction == "triggerGDSJob":                   # not snake_case
```
