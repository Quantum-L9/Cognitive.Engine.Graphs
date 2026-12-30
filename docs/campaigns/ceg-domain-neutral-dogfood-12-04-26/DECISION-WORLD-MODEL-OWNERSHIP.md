<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, ceg-domain-neutral-dogfood, cross-owner-decision, topology, memory, world-model]
owner: engine-team
status: active
/L9_META -->

# Cross-owner decision: who realizes the operational L9 world model (CEG-DN-D1)

**Status:** Decided by the Founder on 2026-12-30: Option C with Option B's fact-class split. The
decision and its fact-class table are in [section 0](#0-decision). Sections 1 to 6 are the proposal as
prepared on 2026-12-04, kept as the record; where they differ, section 0 wins. This file changes no
ADR in another repository: Topology ADR-0021 and ADR-0041 and Memory ADR-095 are reconciled by their
own owners, who cite the table here.

**Evidence basis.** `l9-constellation-topology` `main` `1adca2d`, `l9-meta-injector` checkout
as of 2026-12-04, CEG `main` `7e7911e`. Topology paths below are relative to that repository.

## 0. Decision

The Founder's words, 2026-12-30 (UTC), typed in session `session_0144YsS3ovewKjSa6ApLH5cK`:

> Adopt CEG-DN-D1 Option C with Option B's fact-class split.
>
> CEG owns the operational graph and current-state fact lifecycle. Memory owns institutional
> knowledge, decisions, experience and lessons. State owns execution continuity. Topology remains the
> canonical structural evidence producer. EIE owns evidence acquisition, qualification and inference.
>
> Reconcile Topology ADR-0021, ADR-0041, Memory ADR-095 and affected downstream contracts through
> their owners. Preserve completeness, provenance, ordering, idempotency, retirement, restoration and
> historical evidence safeguards.
>
> No competing world model service. Preserve and harvest relevant l9-wip specifications. Do not
> delete historical work.

### Fact classes

One owner decides the lifecycle of each class: whether a fact is current, retired or restored. Everyone
else may cite the fact by its key and never decides that.

| Fact class | Evidence comes from | Lifecycle owner | Realized today | CEG realizes it when |
|---|---|---|---|---|
| Repositories, capabilities, artifacts and their revisions | Topology Packets | **CEG** | nobody: ADR-0041 assigned it to Memory, which never built it and holds none; CEG holds none live | the checks below pass for this class |
| Relationships between them (provides, depends on) | Topology Packets | **CEG** | nobody, as above; CEG supersedes evidence behind default-off flags, on test data only | the checks below pass for this class |
| Values EIE infers or enriches about them | EIE, with its evidence and qualification | **CEG** for currentness; EIE for how a value was reached | nobody, for L9 | CEG realizes its class above, and EIE's writes are on for the tenant |
| Current findings and deployed releases, as state of a repository | CI, assurance and deployment receipts | **CEG** | nobody; no feed exists | a feed exists and the checks below pass |
| Decisions, experience, lessons, institutional knowledge | people and agents, through Memory's admission | **Memory** | Memory | never |
| The admitted Strategic Plan | Memory | **Memory** | Memory | never; CEG may hold a read model with opaque keys and kinds, no text and no names |
| Execution continuity: sessions, checkpoints, obligations | the executing session | **State** | State | never |

"Historical evidence" of a CEG-owned fact stays with the fact: a retired or superseded edge is marked,
not deleted.

### What a class must prove before CEG realizes it

The Founder's decision sets the owner. It does not say that CEG's machinery for the job exists. For
Topology's facts there is nothing to move, only to build. Checked by Memory's owner on 2026-12-30, the
hosted Memory holds no Topology entity, relationship or claim that they could find, it never built scope
observation or restoration, and it refuses a plan that carries scope observations. So no such fact is
current, retired or restored anywhere today, and nobody should expect Memory to supply that meanwhile.
CEG may call a class realized only when it has all of these on a real graph:

1. **Completeness.** Absence retires a fact only inside a scope the evidence declares complete. Topology
   measures completeness per repository and interpretation family, so CEG decides per family, not per
   repository. A packet that does not say it is complete retires nothing.
2. **Provenance.** Every current fact names the packet, publication and revision it came from.
3. **Ordering.** An older publication never replaces a newer one.
4. **Idempotency.** Sending the same evidence again changes nothing.
5. **Retirement and restoration.** A retired fact can be read as retired, and evidence that returns
   restores it under the same key.
6. **Atomicity.** A scope is applied whole or not at all.
7. **Tenant isolation.** PlasticOS answers are equal with the machinery on.

They are generic mechanisms behind default-off flags, with no L9 meaning in `engine/` (ADR-112). Items
2 and 4 are proved for the `l9-ops` pack on a container, and supersession of restated relationships
with them. Items 1, 5 for absence, and 6 across batches are not built. [CENSUS.md](CENSUS.md) section C
lists the gaps.

### What this does not wait for, and what it does

- A first `l9-ops` sync does not wait: it writes facts and their evidence and retires nothing.
- Superseding evidence that a newer packet states again does not need completeness.
- Retiring on absence waits for item 1, which needs Topology's packet to carry coverage (finding 3).
- The S4 result, "no demonstrated leverage", stands as recorded and is not rescored. The decision
  settles who owns the facts, not whether the ranking is useful.

### Harvest, nothing deleted

| Source | What to reuse |
|---|---|
| `l9-wip` branches `node-l9-world-model` and `extract/world-model` | specifications of currentness, retirement and restoration, as input to the generic mechanisms; not a service |
| `l9-constellation-topology` at `76ffd44a035cdb57ec6c438452356dfb03703981`: `reconcile_scope`, scope observations and their tests | the reconciliation cases, as acceptance cases for item 1 |
| CEG `engine/sync/idea_portfolio.py` | revision chain, compare-and-set state node, whole-delta transaction (CENSUS section C) |

## 1. Question

The operator proposes:

- **CEG** holds the *operational* L9 world model: current repositories, capabilities,
  dependencies, evidence and findings, and their currentness.
- **Memory** holds *institutional* knowledge: decisions, experience, lessons. It does not
  duplicate topology facts.

Topology ADR-0041 and ADR-0021 assign downstream realization of those facts to Memory.
Which party should realize each principle, and when should the change take effect?

## 2. Current decision (what is in force)

| Principle | Realized by today | Evidence |
|---|---|---|
| Stateless compilation | Topology | `docs/adr/0041-scope-aware-currentness-and-retirement.md:79-82`; `docs/adr/0021-internalize-publication-planning-and-memory-lowering.md:97` |
| Scope-aware completeness | Meta asserts coverage (Meta ADR-100); Topology carries it; Memory judges it | `0041:131-147`, `0041:157-175` |
| Multi-source support | Topology's input model | `0041:100-101`; `ARCHITECTURE.md:26-30` |
| Atomic reconciliation | Memory, at admission | `0041:83-87` |
| Retirement and restoration | Memory (archive per Memory ADR-095; restoration is a separate operation) | `0041:177-211` |
| Durable owner of published topology facts | Memory | `0021:41-43`; `ARCHITECTURE.md:107` |
| Publication form | Document only: `publication-plan.json`, `intents/memory-ingest.json`, `manifest.json` | `docs/publication-boundary.md:40-41`, `:125-132` |

CEG has no Topology consumer today. The only Topology mention in CEG is a repository list in
`docs/github-ruleset-diagnostics.md:89`.

## 3. Findings the Topology owner should see regardless of the outcome

These are findings only. They are not repaired here.

1. **ADR-0041's status is inconsistent.** The ADR reads "Accepted on merge" (`0041:3-6`), but
   `ADR_INDEX.md:49` and `docs/adr/README.md:8` list it as Proposed.
2. **Implementation has moved toward what the ADR rejects** (inferred). ADR-0041 says
   Topology "decides neither currentness nor retirement" (`0041:91-92`) and rejects
   prior-state snapshots in planning (`0041:259-261`). Yet:
   - `publication/scope_observation.py:51-66` takes a `PreviousAcceptedVector` and runs
     `reconcile_scope`;
   - plan contract 1.1.0 carries a per-fact `disposition` (`publication/contracts.py:21`,
     `:288-293`).

   The CLI path passes no observations (`cli.py:606-609`, `plan.py:439-447`).
3. **Scope coverage is not lowered into the Topology Packet.** The packet has no
   `scope_coverage_records` domain (`packets/topology_packet.py:22`, packet 1.1.0), although
   Meta Repository Model Packet 1.2.0 carries coverage (`packets/repository_model.py:115-125`
   in Meta).

Finding 3 limits any downstream realizer, Memory or CEG: without lowered coverage, absence
cannot be read as retirement.

## 4. Options

| | A. Memory realizes; CEG reads snapshots | B. CEG realizes current state; Memory receives decisions and lessons only | C. One authority per fact class, with both publication targets |
|---|---|---|---|
| Topology ADR change | None | Successor supersedes the downstream-owner parts of 0021 and 0041 | Successor adds a fact-class authority table |
| Topology publication | `memory.ingest` intents only | A destination-neutral (or `ceg.*`) intent family plus a CEG contract mirror (`0021:71-74` pattern) | Each plan candidate carries an authority field; effect keys unchanged if the field stays outside them |
| CEG must build | A read-only snapshot adapter, with no lifecycle | Atomic scope-observation admission, ordering, archive and restore as keyed lifecycle states, provenance | Same as B, for the classes CEG owns |
| Memory must build | All of `0041:233` (still unbuilt) | Ingest for decision and lesson records only | B's narrower scope, plus a rule that it never decides lifecycle for classes it does not own |
| Main risk | Memory becomes a topology database, which the operator wants to avoid | CEG takes on lifecycle machinery it does not have yet (see the CENSUS gap table) | Double admission and drift between the two sides |
| ADR-112 | Unaffected | The L9 world model must be a domain pack, never engine code | Same as B |

**Unchanged under every option:**

- planning stays pure (`0041:79-82`, `0021:45-48`, `0021:93-105`);
- the coverage flow (`0041:157-175`);
- the retirement gate logic (`0041:135-151`) and the stale-observation rule (`0041:153-155`). Only who executes them moves;
- effect and observation keys (`0041:199-221`, ADR-0025);
- no Neo4j or Graphiti client inside Topology (`0020:44-46`).

## 5. Recommendation

1. **Decide the direction now; realize it after demonstrated utility.**
   - Adopt **C, with B's fact-class split** as the target. CEG is authoritative for
     current-state facts and their lifecycle (currentness, retirement, restoration). Memory is
     authoritative for decisions, experience and lessons. Memory may cite a CEG fact by key
     but never decides its lifecycle.
   - Deciding early stops Memory from building `0041:233` capabilities that a later
     ownership change would strand.
2. **Run the dogfooding snapshot proof under Option A semantics** (no ADR change, read-only
   consumption of published Topology artifacts; see [SUCCESSOR-CAMPAIGN.md](SUCCESSOR-CAMPAIGN.md)
   S2). CEG claims no currentness or retirement from a snapshot.
3. **Gate the realization ADR on CEG evidence.** The supersession takes effect only after:
   - S4 records demonstrated leverage under the [FIRST-PROOF.md](FIRST-PROOF.md) §7 claim
     rule. A successful S3 evaluation is necessary but not sufficient: continuous
     lifecycle implementation waits for demonstrated leverage at S4 (operator direction
     2026-12-04). Existing ADR authority (Topology ADR-0041, ADR-0021) is preserved until the
     successor ADR is admitted by its owner;
   - CEG has a lane plan for the lifecycle gaps in [CENSUS.md](CENSUS.md) §C (graph-level
     retirement, scope-complete reconciliation, multi-batch atomicity, durable restoration);
   - finding 3 has a Topology plan.

## 6. Decision required, by owner

| Owner | Decision | Needed by |
|---|---|---|
| Operator | Confirm the target split (recommendation C/B) or choose A | Before Track C lanes are specified; not needed for S1–S3 |
| Topology owner | Author a successor ADR to 0041 (and the affected 0021 bullet `0021:41-43`) that names a per-fact-class durable owner. Fix the index status (finding 1). Decide on the `reconcile_scope` drift (finding 2) and the coverage lowering (finding 3). | Before CEG lifecycle lanes |
| Memory owner | Narrow ADR-095 / `0041:233` scope to institutional records under C. Confirm the "cite by key, never decide lifecycle" rule. | Same |
| CEG owner | Accept the realizer role for current-state classes. Commit the lifecycle work as generic mechanisms behind default-off flags, with no L9 semantics in `engine/` (ADR-112). | After S4 demonstrated leverage |

This closing line of the proposal said the document was advisory until the owners recorded it. The
direction is now decided (section 0); each owner still records its own part.
