<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-m2-adaptive-graph-intelligence, first-proof, m2-l0, withdrawal]
owner: engine-team
status: active
/L9_META -->

# First proof — changed, then contradicted or withdrawn, evidence (CEG-M2-ADAPTIVE-GRAPH-INTELLIGENCE)

**What this is.** The concrete first M2 proof, mapped onto mechanisms that exist on CEG
`main` `6e593ce0`. It names every point where current behaviour would make the proof
fail, and separates what CEG can assert locally from what needs the EIE–Gate–CEG rail.
This is a design for later lanes. No test or pack is changed by lane M2-L0. Evidence
citations use the abbreviations of [CENSUS.md](CENSUS.md); EIE facts marked
**(EIE CTO)** were relayed by the campaign CTO and not independently read in this lane.

## The six steps

1. New evidence enters (EIE acquires it).
2. Gate transports it.
3. CEG materializes it.
4. Reevaluation changes ranking in the independently expected direction.
5. The evidence is contradicted or withdrawn.
6. CEG stops relying on it, while independent observed truth and history stay intact.

## Fixture

The proof needs both of the following at once. **No committed fixture has both today.**

- A *ranking-sensitive related fact*. AG-SLICE-1 `action-proof`
  (`tests/fixtures/action_graph/action-proof/spec.yaml`) has this: test A11 reverses
  ranking through `CommercialContext.value_at_stake` with the candidates' scalars fixed
  (`tests/integration/action_graph/test_evaluation_real_graph.py:206-222`).
- The *two-writer contract* (`F_provenance`, `sync_version`, `line_provenance`), plus an
  authorized inference rule. synthneutral (`tests/fixtures/test_only_packs/synthneutral/spec.yaml`)
  has this: Station declares the provenance companions (`:35-48`) and
  `infer_geography_from_postal_code`.

The gap is that action-proof declares no provenance companion, no `sync_version` and no
`plugins.inference_rules`, while synthneutral scores only `max_load` (`:113-121`), so its
inferred `region` can never move ranking.

**Failure point F0 (fixture).** Proposed resolution, a TEST_ONLY pack change in a later
lane, not here. Preferred: extend **synthneutral**, so that EIE's existing cartridge and
rail tenancy apply (EIE CTO: rail isolation is per entity within tenants `plasticos` and
`synthneutral` only). Add one score dimension or gate that reads the rule output
`region`, for example a `region` match term against a Request field, so that the
inferred value changes ranking among two Stations whose own scalars stay fixed.
Alternative for the CEG-local leg only: give action-proof's `CommercialContext` the
companions `value_at_stake_provenance` and `sync_version`. Either change re-pins the
digests recorded in `TEST_ONLY.json` (and, for synthneutral, EIE's cartridge
counterpart).

## Step-by-step mapping

| # | Step | Mechanism today | CEG-local assertion (real Neo4j, handler path) | Rail-required assertion (EIE runs) | Failure points today |
|---|---|---|---|---|---|
| 1 | New evidence | EIE graph-sync intent, an enriched row with `F_provenance: enriched` and `sync_version` = intent seq (EIE CTO, O). CEG-local: a hand-built enriched row into `handle_sync`. | — (the input is constructed) | EIE emits the intent for the tenant and entity | **F1:** the M16 refusal rejects every enriched batch while the two-writer contract is not live (default on, S:529; H:2117). The proof must run with `sync_provenance_precedence_enabled` on (S:519), which also makes `sync_version` mandatory on versioned rows (RC:1553-1556). |
| 2 | Gate transport | EIE SDK `execute(idempotency_key=…)` (EIE CTO, O) → Gate → CEG chassis `sync` | none (CEG cannot see Gate) | the packet reaches CEG once; Gate dedups a replay | **F2:** CEG cannot observe Gate's dedup and does not read a packet idempotency key (no `idempotency` in `chassis/*.py`). Only `sync_version` is CEG-visible. |
| 3 | Materialization | `handle_sync` → declared projection → precedence Cypher (G:70-85) → `_versioned_write` (G:167-194) | stored value, `F_provenance = enriched`, `sync_version = n`; `synced_count` 1 (H:2233-2265) | same, read back from the rail's CEG graph | **F3:** with the trigger on, `_schedule_graph_inference` runs only on node syncs of ≤500 ids (H:2440-2443, T:58); the proof entity must be a synced node, not a relationship. |
| 3b | Graph inference (trigger) | `evaluate_and_record` → obligation `pending` → `deliver` (T:770-930) | obligation `decision = emit`, `status = pending`, then `accepted` on a recording Gate double; inferred field written back only when EIE returns it | EIE accepts the inference result at intake, and later writes back the enriched `region` | **F4:** the trigger needs `graph_inference_feedback_enabled` and `graph_inference_trigger_enabled` (both default off, S:615, S:1298) plus declared rules. **F5:** `accepted` is intake only (GE:215-241); consumption and persistence are not observable in CEG. |
| 4 | Reevaluation changes ranking | the next `handle_match` reads the changed graph (no push) | order of two fixed-scalar candidates reverses in the independently computed direction; scores equal the oracle (A11 pattern) | the same order after the rail write-back | **F0** (fixture, above). **F6:** the response carries no spec digest or effective weights (GAP-4); the proof records them caller-side, as A19 does. **F7:** with the knownness flag off, an unknown input looks like a present zero (GAP-1); keep inputs known, or turn the AG-04R flag on in the proof configuration and say so. |
| 5a | Contradiction | an observed row for the same field (observed beats enriched), or an enriched row at `sync_version` n+1 with a different value | the stored value is the new one; a lower version is refused as `stale_sync_version` (H:2244-2258) | EIE supersedes the intent (state `superseded`); a source writes the observed value | none on existing mechanisms, given F1's flag configuration |
| 5b | Withdrawal | **none for a governed scalar.** EIE never sends null (EIE CTO, O: G5 "no clears"; `admitted_fields` drops None). CEG's governed null never clears (G:73). Lines only: writer-scoped delete (G:755-809, flag default off, S:540). | for lines only: the writer's dropped line is gone and foreign lines are retained (`tests/integration/test_two_writer_lines.py::test_w2_…`) | — | **F8 (blocking):** scalar withdrawal is not representable. It needs a cross-owner retraction-marker contract decision. Until then the first proof uses 5a (contradiction) and records 5b as blocked. |
| 6a | CEG stops relying on it | the next match reads the contradicting value | ranking returns to the pre-step-1 order (or the newly expected order), with scores equal to the oracle | the same on the rail | none for direct field evidence once 5a holds |
| 6b | Dependent inference stops | the rule re-evaluates on the new input. If it no longer fires: `no_findings`, pending retired, `accepted_*` kept, **nothing emitted** (T:404-431) | obligation `no_findings`; no emission; **the enriched inferred field written back earlier is still stored** | EIE keeps its own retraction local (EIE CTO, I: `convergence_controller.py:640-657`) | **F9 (blocking for "stops relying" on inferred values):** CEG never retracts an accepted finding, and the earlier writeback stays in the graph and keeps influencing ranking if it is a score input. The proof must either pin this as the current behaviour (expected result "still relied on") or wait for the retraction lane (CENSUS M2-L3). |
| 6c | Observed truth intact | precedence: enriched never overwrites observed (G:70-85) | the independent observed field (e.g. an observed `postal_code` or `max_load`) is byte-identical before and after steps 1–5 | same on the rail | none under precedence on. **F10:** with precedence off (the default) last write wins (S:518), so observed truth is not protected. |
| 6d | History intact | append-only outcomes (H:3965-3986), weight changes (`engine/feedback/signal_weights.py:35-38`), packet store and audit | an outcome recorded after step 4 keeps its match fingerprint after step 5; the step-4 caller-side reproduction record still reproduces against a snapshot | EIE intent history (`superseded` state) | **F11:** node values are overwritten in place, so the graph holds no prior value. "History" means the outcome fingerprint, the packet store and the caller-side record, not a graph valid-time history. State this in the proof rather than implying more. |

## Proof configuration (CEG flags)

| Flag | Value for the proof | Why |
|---|---|---|
| `sync_provenance_precedence_enabled` | true | F1, F10; observed-over-enriched, versioned writes |
| `sync_declared_projection_enabled` | true (default) | required by precedence (S:500) |
| `sync_writer_scoped_line_delete_enabled` | true if the pack declares `line_provenance` | the boot check refuses precedence without it on such a domain (S:68-88) |
| `sync_writer_node_provenance` | maps the node label to its writer | an unset map fails closed (`writer_node_unmapped`, S:547) |
| `graph_inference_feedback_enabled`, `graph_inference_trigger_enabled` | true for steps 3b and 6b | F4 |
| `match_consumer_knownness_missing_evidence_enabled` | state it explicitly either way | F7 |

The activation stays inside the isolated proof environment. Nothing here proposes a
default change.

## CEG-local versus rail

**CEG-local (a later CEG lane: M2-L1 plus M2-L2 in [CENSUS.md](CENSUS.md)).** Real
Neo4j (disposable testcontainers), `handle_sync` and `handle_match` in process, with a
recording Gate double for step 3b. It asserts steps 3, 3b (obligation states only), 4,
5a, 6a, 6b ("emits nothing" pinned), 6c, 6d, and the tenant-negative variant (CENSUS
P08). It does not assert steps 1–2 or any EIE consumption, and it must not claim them.

**Rail-required (run by EIE).** These need EIE and Gate: the transport of step 2, EIE
intake and consumption of the step-3b result, EIE's write-back of the inferred field, and
supersession of the intent in step 5a. Precedent: EIE `tests/e2e/gate_loop/rail.py:2438-2470`
`c_graph_trigger`. Cases are fixed functions in a `CASES` map; CEG flags are set on the
`graph` service in `compose.gate_loop.yml:71-98`, which is EIE-owned and protected
(EIE CTO, O).

## Hand-off package CEG gives EIE for a rail lane (proposal)

The pack change is a later CEG lane; this lists what that lane must hand over.

1. **The TEST_ONLY pack change.** A synthneutral revision in which the inferred field
   feeds ranking (F0). It declares the rule, the `F_provenance` companions and
   `sync_version` for every field the proof writes. It carries new digests in
   `TEST_ONLY.json` with a revision note, so that EIE can update its cartridge
   counterpart.
2. **Flag names and values.** The table above, as values for the rail's `graph` service
   (mapping onto `GL_CEG_FEEDBACK`, `GL_CEG_TRIGGER` and the two-writer flags; the
   compose file stays EIE's).
3. **Expected outcomes per step,** for one entity pair within `synthneutral`:

   | After step | Obligation (CEG) | Neo4j properties (CEG graph) | Ranking |
   |---|---|---|---|
   | 1–3 | `decision = emit`, `status = pending` → `accepted` (intake) | input field = new value, `_provenance = enriched`, `sync_version = n` | unchanged until the write-back |
   | 3b write-back | next evaluation `same_findings` or `unchanged` (echo suppressed, T:220-222, T:345-350) | inferred field = finding, `_provenance = enriched` | reversed in the expected direction |
   | 5a contradiction (observed input) | the rule re-evaluates. If it no longer fires: `no_findings`, `accepted_*` kept, **no emission** | input field = observed value, `_provenance = observed`; **inferred field unchanged** (today) | if the inferred field is the score input: **still reversed** (today, F9); the target is restored order |
   | 5a contradiction (enriched, `sync_version` n+1) | as above | input = new enriched value; a lower version is refused as `stale_sync_version` | as above |

   What CEG emits when an enriched input it relied on is superseded: **nothing** today
   (T:404-431). No new graph-inference result is sent unless the rule fires with a
   different value, and no retraction is ever sent. A rail case should assert exactly
   this until a retraction contract exists.
4. **The EIE-side echo case** (CENSUS P03). A value EIE derives from a graph-seeded input
   returns as `enriched` with no graph-origin label (EIE CTO, I). The rail case records
   whether CEG re-triggers on it.

## Failure points (summary)

| ID | Where | Blocks | Resolution owner |
|---|---|---|---|
| F0 | no fixture couples inferred or versioned evidence to ranking | steps 4, 6a | CEG pack lane (+ EIE cartridge counterpart) |
| F1 | M16 refuses enriched batches unless precedence is on | step 1 | proof configuration (flags) |
| F2 | CEG cannot see Gate dedup or the EIE idempotency key | step 2 (CEG-local) | rail only |
| F3 | trigger on node syncs only, ≤500 ids | step 3b | proof design |
| F4 | trigger flags default off | step 3b | proof configuration |
| F5 | intake ack only; no consumption or persistence state | step 3b | EIE-observed on the rail |
| F6 | no served coordinates in the response (GAP-4) | step 4 reproducibility | caller-side record; M4 owner |
| F7 | unknown shown as zero with the knownness flag off | step 4 honesty | proof configuration |
| F8 | scalar withdrawal not representable | step 5b | cross-owner contract decision (EIE + CEG) |
| F9 | accepted inference never retracted; write-back persists | step 6b | CEG lane M2-L3 after F8's decision |
| F10 | precedence off ⇒ last write wins | step 6c | proof configuration |
| F11 | no graph valid-time history | step 6d | state the narrower meaning; no lane proposed |
