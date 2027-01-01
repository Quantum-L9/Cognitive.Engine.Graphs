# Runbook: closed-loop activation (CEG learning from outcomes)

Turns on, in order, the flags that let CEG attach the scoring context it served to
an outcome, learn weight candidates from those outcomes, and admit or revert a
candidate by an approver's decision. Every flag named here ships off (or ships
on where stated) and is switched per environment; nothing in this runbook is run
by an agent.

Sources: `docs/campaigns/closed-loop-intelligence-12-20-26/REPORT.md` ("Operator
actions"), `docs/FEATURE_GATES.md` (WP3 "Outcome fingerprint from the recorded
match", §34 "Approved admission", "Outcome id constraint ensure"),
`engine/packet/packet_store.sql` (the `match_query_id` backfill).

Each step lists the switch, a verification to run before the next step, and how to
turn it back. Stop at the first verification that does not hold.

Environment variables are case-insensitive (`engine/config/settings.py`,
`case_sensitive=False`); they are written here in upper case.

## Preconditions

- CEG at a release that contains #836 (Gate actor scope of the recorded-match read
  and outcome linkage) and #837 (`outcome_id` constraint ensure). Without #836 a
  Gate-routed outcome whose packet actor is not its organization finds no recorded
  match (`scoring_context: none`). Verify on the deployed image:
  `grep -c "def _row_actor" engine/packet/packet_store.py` (from 2.9.0 on, #981) prints a
  non-zero count, and `grep -c outcome_id_constraint_ensure_enabled engine/config/settings.py`
  prints a non-zero count.
- The PacketStore's PostgreSQL 16. A release brings it: the container
  `cognitive-engine-graphs-postgres` (staging `cognitive-engine-graphs-staging-postgres`)
  declared in `.l9/deployment.yaml`. The secret store must hold `PACKET_STORE_DSN` for
  that environment before the release, or the release stops before anything is replaced:
  `postgresql://ceg_app:<password>@<container>:5432/packet_store`, with a password of
  32 to 128 letters, digits, `_` or `-` (`openssl rand -hex 32`), different per
  environment. `ceg_app` is a member of `l9_product`, owns nothing and is no superuser.
  From 2.9.0 on the string is enough to start storing: `PACKET_STORE_ENABLED` is on by default. "As the owner" below means the superuser
  `postgres` over the socket inside that container (`psql -U postgres -d packet_store`);
  it has no usable password.
- Neo4j 5.18. The admission and outcome constraints are node property uniqueness
  constraints. The Neo4j Cypher manual does not mark them Enterprise-only (it marks
  existence constraints so); every test ran on Neo4j 5.18 Enterprise, so Community is
  NOT RUN. (Correction: an earlier campaign note suggested these constraints need
  Enterprise; #826's description as merged states the accurate position above.)

## 1. PacketStore on

Check first that the container's log ends its last start with `L9_PACKET_STORE_READY`.
`L9_PACKET_STORE_FAIL` names what is wrong. It does not stop a CEG release.

Switch: `PACKET_STORE_ENABLED=true` on every CEG instance that serves `match` and
`outcomes` for the tenant (`PACKET_STORE_DSN` is there already, see Preconditions).

`POSTGRES_DSN` is a separate switch and not needed here. Set to the same string, it
opens CEG's compliance audit pool, which writes the audit log to `packet_audit_log`,
and it meets one of the conditions of live GDPR erasure. CEG starts without the pool
when the server is down.

Verify (PostgreSQL, as the owner), after one match:

```sql
SELECT count(*) FROM packet_store
WHERE action = 'match' AND packet_type = 'response' AND created_at > now() - interval '10 minutes';
```

Expect at least 1. The match must be Gate-routed, and the CEG log must hold zero `PacketStore.persist failed` lines: CEG v2.5.1 (`d7a9a12f`) loses every Gate-routed match (foreign lineage parent) and must not be used to activate the loop.

Back: `PACKET_STORE_ENABLED=false`.

## 2. Re-apply `engine/packet/packet_store.sql`

Nothing to run where l9-deploy runs the database: the container applies the file and
the `ceg_app` role at every start, and a release that carries a changed file recreates
the container on its volume (`tools/declare_packet_store.py` puts the file into the
contract). Elsewhere, run the file as the owner against the PacketStore database. It is
idempotent; it adds the `match_query_id` column (catalog-only, no table rewrite), its insert
trigger and `idx_ps_match_query`.

Verify:

```sql
SELECT
  (SELECT count(*) FROM information_schema.columns
    WHERE table_name = 'packet_store' AND column_name = 'match_query_id') AS column_present,
  (SELECT count(*) FROM pg_trigger WHERE tgname = 'packet_store_match_query_id') AS trigger_present,
  (SELECT count(*) FROM pg_indexes WHERE indexname = 'idx_ps_match_query') AS index_present;
```

Expect `1, 1, 1`. After one new match, its row has `match_query_id` set:

```sql
SELECT match_query_id FROM packet_store
WHERE action = 'match' AND packet_type = 'response'
ORDER BY created_at DESC LIMIT 1;
```

Back: none needed (the column is nullable and read only under the WP3 flag).

## 3. Backfill older match responses (batched)

A database that l9-deploy created has had the column from its first row, so the check
below already gives 0; skip to it. Elsewhere, rows stored before step 2 have a null
`match_query_id` and are not found. Backfill
them as the owner, in batches, repeating until a batch updates 0 rows (the
statement is the one documented beside the column in `packet_store.sql`, bounded):

```sql
UPDATE packet_store
SET match_query_id = envelope->'payload'->'data'->>'query_id'
WHERE packet_id IN (
  SELECT packet_id FROM packet_store
  WHERE action = 'match' AND packet_type = 'response' AND match_query_id IS NULL
    AND envelope->'payload'->'data'->>'query_id' ~ '^q_[0-9a-f]{12}$'
  LIMIT 10000
);
```

Verify:

```sql
SELECT count(*) FROM packet_store
WHERE action = 'match' AND packet_type = 'response' AND match_query_id IS NULL
  AND envelope->'payload'->'data'->>'query_id' ~ '^q_[0-9a-f]{12}$';
```

Expect 0. Back: none needed.

## 4. Record effective weights at match time

Switch: `MATCH_EVALUATION_COORDINATES_ENABLED=true` (and keep
`MATCH_DIMENSION_PROJECTION` on, its shipped value). Without it an outcome still
gets the served scores but no recorded weights.

Verify: a new match response's `scoring_meta.weights_used` is present in the stored
row:

```sql
SELECT envelope->'payload'->'data'->'scoring_meta'->'weights_used' IS NOT NULL AS weights_recorded
FROM packet_store WHERE action = 'match' AND packet_type = 'response'
ORDER BY created_at DESC LIMIT 1;
```

Back: `MATCH_EVALUATION_COORDINATES_ENABLED=false`.

## 5. Ensure the `outcome_id` constraint without a per-write schema statement

Switch: `OUTCOME_ID_CONSTRAINT_ENSURE_ENABLED=true`, before any client sends
`outcome_id` concurrently to a new domain database. Off, concurrent first keyed
outcomes can deadlock on the schema lock and lose the outcome (#837).

Verify (Neo4j, the tenant's database), after one keyed outcome:

```cypher
SHOW CONSTRAINTS YIELD name WHERE name STARTS WITH 'ceg_outcome_id_' RETURN name;
```

Expect one row. Back: `OUTCOME_ID_CONSTRAINT_ENSURE_ENABLED=false`.

## 6. Outcome linkage to the PacketStore

Switch: `OUTCOME_PERSISTENCE_ENABLED=true`.

Verify, after one outcome citing a stored match. Until step 7 is on, that outcome must
carry `match_packet_id`, the `packet_id` of the stored match row in `packet_store`:
without it no row is linked. Step 7 links the recorded match by itself.

```sql
SELECT outcome_jsonb->>'outcome_id' FROM packet_store
WHERE outcome_jsonb IS NOT NULL ORDER BY created_at DESC LIMIT 1;
```

Back: `OUTCOME_PERSISTENCE_ENABLED=false`.

## 7. Outcome scoring context from the recorded match (WP3)

Only after steps 1 to 6 hold, and only on a release with #836.

Switch: `OUTCOME_FINGERPRINT_FROM_RECORDED_MATCH_ENABLED=true`.

Verify: send one outcome with `match_id` and `candidate_id` of a candidate the match
served, and no fingerprint. The reply carries `scoring_context: "recorded"`, and:

```cypher
MATCH (o {outcome_id: $outcome_id})
RETURN o.scoring_context_source, o.scoring_context_match_packet_id, o.scoring_context_weights_recorded;
```

Expect `ceg_recorded_match`, the match row's `packet_id`, `true`. For a Gate-routed
caller, also confirm the stored row's actor and organization:

```sql
SELECT actor_tenant, org_id FROM packet_store WHERE packet_id = $match_packet_id::uuid;
```

A reply of `none` for a served candidate means the row was not found: check steps
2 and 3 and the release (#836). Back:
`OUTCOME_FINGERPRINT_FROM_RECORDED_MATCH_ENABLED=false`.

## 8. Gate and the consumers

From the campaign report, in this order:

1. Gate: grant `outcomes` to the Odoo key (a Gate grant; the operator's).
2. CEG `MATCH_EVIDENCE_GAP_FIELDS_ENABLED=true` (with `MATCH_CONSUMER_CONTRACT_ENABLED`,
   shipped on) before any Odoo run relies on named fields. Verify: each ranked row of a
   new match carries `evidence_gaps`.
3. EIE `L9_ENRICHMENT_SWEEP_FOCUS_FIELDS_ENABLED=true` before Odoo
   `plasticos.gate.sweep_focus_fields_enabled`, or EIE rejects every focused candidate
   as `invalid_candidate`. Verify: a focused sweep's stats carry
   `targets_dropped_unfocused`.
4. Odoo `plasticos.gate.match_rematch_auto_enabled` only after the rematch has been
   watched by hand.

Back: each switch off, in reverse order.

## 9. Weight admission (WP5)

### Preflight: one `DimensionWeight` per dimension

Before the first admission in a tenant database:

```cypher
MATCH (dw:DimensionWeight)
WITH dw.tenant AS tenant, dw.dimension AS dimension, count(*) AS nodes
WHERE nodes > 1
RETURN tenant, dimension, nodes;
```

Expect no rows. With a row, the identity constraint
`ceg_dimension_weight_identity` cannot be created and every admission is refused
until the duplicates are repaired (by the operator; no tool here merges them).

### Switch

A proposal to admit needs `FEEDBACK_ENABLED=true` and
`SIGNAL_WEIGHT_VALUE_LIFT_ENABLED=true` (both default on since founder decisions
D1/D2, 2026-12-31), and a pack with
`feedbackloop.enabled` and `feedbackloop.signal_weights.enabled`.
`SIGNAL_WEIGHT_DIMENSION_SCORES_ENABLED` (default on since founder decisions
D1/D2, 2026-12-31) governs only the older presence
rule: value lift reads the recorded scores without it, and a presence candidate is
never admissible (`no_evidence`).

`LEARNED_WEIGHT_ADMISSION_ENABLED=true`. `LEARNED_WEIGHT_AUTO_APPLY_ENABLED` and
`FEEDBACK_BOOST_PROPAGATION_ENABLED` stay off.

### Admit (approver's decision, per candidate)

**No production route yet.** CEG's `/v1/execute` accepts only packets Gate authored
(`L9_ENFORCE_GATE_ONLY_INGRESS`, on by default), and Gate never routes `admin`
(`engine/handlers.py`, HEALTH-01). The payloads below therefore need a CEG outside staging and
production with that check off. The production route is the founder's decision
(`docs/campaigns/commercial-intelligence-convergence-01-12-22-26/REPORT.md` section 7). No reply
returns the `recalculation_id`; read it from the recorded recalculation in Neo4j.

Make the first admission on a database singly. Two concurrent first admissions can leave an
orphaned index (a Neo4j fault seen on 5.18.1); CEG then refuses every admission and names the
index and the repair.

`admin` action, payload:

```json
{"subaction": "apply_weight_proposal",
 "recalculation_id": "<id>", "dimensions": ["<dimension>"],
 "approver": "<name>", "reason": "<why>"}
```

Name only dimensions whose recorded candidate has `evidence_status: value_lift`: one
other dimension refuses the whole request (`evidence_not_value_lift`) and nothing is
written.

The caller needs `admin:write`; `approver` and `reason` are statements of the
caller, not an authenticated identity.

Verify: the reply is `weights_admitted` with `persisted: true`, and:

```cypher
MATCH (c:DimensionWeightChange {change_id: $change_id})
RETURN c.change_kind, c.dimension, c.prior_weight, c.new_weight;
SHOW CONSTRAINTS YIELD name
WHERE name IN ['ceg_dimension_weight_identity', 'ceg_weight_admission_key'] RETURN name;
```

Expect `admission` rows with the candidate's weights, and both constraints. The next
match's `scoring_meta.weights_used` reflects the admitted multipliers.

### Revert

```json
{"subaction": "apply_weight_proposal",
 "revert_recalculation_id": "<id>", "dimensions": ["<dimension>"],
 "approver": "<name>", "reason": "<why>"}
```

Verify: `weights_reverted`, a `DimensionWeightChange` with `change_kind: 'revert'`,
and the next match's `weights_used` equal to those before the admission.

Back: `LEARNED_WEIGHT_ADMISSION_ENABLED=false` (the subaction's recalculation forms
then answer `disabled`; admitted weights stay until reverted).

## Order at a glance

1 PacketStore → 2 DDL → 3 backfill → 4 evaluation coordinates → 5 `outcome_id`
constraint ensure → 6 outcome persistence → 7 recorded-match scoring context (after
#836) → 8 Gate and consumers → 9 weight admission (preflight first).
