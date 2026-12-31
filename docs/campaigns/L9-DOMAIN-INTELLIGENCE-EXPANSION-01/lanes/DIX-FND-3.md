<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, lane, contract-impact]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-FND-3: the graph answers what a contract change touches

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01.

Brief-SHA256: 8b1741191ddd5a1a3451e44139a95f653b39806a8ce6b4db6abf6a9646976fcd

The last of three pull requests. It adds a test pack, `tests/fixtures/l9_facts/contracts/pack/spec.yaml`,
and proves the facts on a real graph. It also lists the pins that no compiler record names.

## Acceptance criteria covered here

| Id | Criterion | Shown by |
|---|---|---|
| AC-1, AC-3, AC-4, AC-6 on the graph | The same answers as the tool, through `sync` and the bounded `subgraph` read, in any load order and however the documents are split into loads | `tests/integration/test_l9_facts_contracts.py` |
| AC-8 | A pack apart from `l9-ops`; PlasticOS answers are equal before and after, and its tenant refuses every batch | the same file, `plasticos_answers…`; `tests/unit/test_contract_impact_pack.py` |
| AC-10, rest | Two providers of one contract, and one shared package at two digests, are listed under `irregularities` | `what_the_compiler_accepts…` in `tests/unit/test_contract_impact_answer.py` |
| AC-9 | What each source emits, where it is published and what it cannot answer; the pin kinds with owners | DIX-FND-1 and DIX-FND-2 for the sources; below for the pins |

## How the graph answers

Producers publish each product for itself, so a load usually holds one document. The answer is therefore not stored. It is
derived when it is asked for, by `ask_graph` in the tool, from links that every document writes about its own product: its
direct use of a contract, and its bindings. They are joined by digest, as the tool joins them. The reads go through the
engine's bounded `subgraph` action, which is off by default (`SUBGRAPH_READ_ENABLED`).

- **The bound:** three bindings unless asked otherwise; the engine allows at most its own `subgraph_max_hops`. When the last
  hop held a package, `bound_reached` is true. `cut` is true when a read hit its row limit. Either one means that further
  products may follow, and that a status may be unknown: the newest package may state the dependence by a way that was not
  read. Such a row has a null status, never `unconfirmed`.
- **`match`** has the direction `direct_contract_users`: products whose own document states the use. That is complete in every
  load. `stated_by_newest_observation` is 1 for `confirmed`, 0 for `unconfirmed` and 0.5 for not known.
- A `DependenceStatement` of more than one binding records what one load could derive. It is stored as evidence of that load,
  and no answer rests on it.

Status is read from stored observations, never from a ranking score. The words are those of the fact status contract v1,
`docs/campaigns/l9-domain-operationalization-01-12-26-26/lanes/CEG-PACK-CURRENTNESS.md` at commit
`b86f8b6dacb71304a0d737bfec92ed1bfb7e8580`. As there, a status that is absent means not known: when the read of a product's
observations was cut, the newest may be missing and `status` is null; so it is after a partial read of the links, above.
When two builds of one product state the same time, nobody can tell which is newer: what only one of them states has a null
status, in the tool and in the graph. A product none of whose publications is loaded is
listed under `without_observation`. The engine's own status field is not used; it is off by default. These names enter `l9-ops` only through a pack revision of its owner.

What the compilations leave unknown is in the tool's account, not in the graph: a reader of the graph alone sees which products
were observed (`CompilationObservation`), and not which layers or requirements are open.

## Which evidence covers each link, and when a reading is complete

Where a reading is not complete, a missing link means not known. It never means that the link does not exist.

| Link | Evidence that states it | A complete reading |
|---|---|---|
| `OBSERVATION_OF`, `COMPILED_TO` | Package manifest or conformance closure, with the publication in the index | One document, for that one publication. Never for all publications of a product: no source lists them |
| `BOUND_TO`, `USES_CONTRACT` | Package manifest or conformance closure; both carry the same records | One document of that package, for the packages the compiler was given. A requirement without its package is not among them, and three commands take no packages at all (`limits` in the account) |
| `OFFERS_CONTRACT` | Package manifest only | The manifest of that package. After a closure alone, the offers are not known |
| `ON_CONTRACT`, `STATED_BY`, one binding | As `USES_CONTRACT` | One document of that observation |
| `ON_CONTRACT`, `STATED_BY`, more bindings | Derived from the records of several packages | None in one load: it holds what that load could join. `ask_graph` joins the stored links instead, up to its bound |
| `ATTESTS` | Conformance receipt `@4` or `@5`; `@1` to `@3` name no package | None: no source lists all receipts of a package |

## Pins that matter for a contract change, and their owners

A contract change also reaches consumers that no compiler record names. An earlier measurement on the staging graph
(Cursor-Governance #2501, "Second slice") found that the graph named callers a Foundation change does not affect and missed
the pins that count. The first three kinds are in the documents this lane reads; the rest
need their owner, and nothing here reads them a second way.

| Kind of pin | Why it matters for a contract change | Owner | Today |
|---|---|---|---|
| Consumed package at a manifest digest | The consumer was compiled against that contract | Semantic Compiler | Read here |
| Behavior contract digest in a record | The meaning a consumer was compiled for | Semantic Compiler | Read here |
| Authority revision in a manifest or receipt | Which Foundation revision the product was judged by | Semantic Compiler, l9-conformance | Kept as a property; not a dependency edge |
| Authority lock (`semantics.lock.yaml`): revision and digest of each catalog | The exact Foundation files a product compiles from | Content: Semantic Compiler. As a repository fact: Topology packet producer | Not in the graph |
| Recorded Foundation releases of the conformance runner | Which releases it can judge as admitted | l9-conformance; as a fact: Topology packet producer | Not in the graph |
| Revision pins in JSON and YAML configuration | A tool or bundle is fetched at that revision | Packet producer extracts; the L9 domain CTO's lowering tool lowers | Reported by the measurement as found by packet search, not lowered |
| Bundle locks and generated projections | Their bytes derive from a Foundation revision | The generator that writes them; as a fact: packet producer | Not in the graph |
| Vendored copies of authority files | They go stale without any reference changing | The repository that holds the copy; as a fact: packet producer | Not in the graph |
| Exact versions of runtime dependencies | An installer takes that build of a provider | Packet producer (package claims) | Repository-level only |
| Workflow and action references at a commit | They pin CI code, not a contract: named by the graph, usually not affected | Packet producer, L9 domain CTO's lowering tool | Lowered; needs its kind and revision shown |
| Shell clones and fetches at a revision, and templates | They run the pinned tool with no declared dependency | Packet producer | Not in the graph |
| Readers of a moving branch | They take the change at once and pin nothing | Packet producer | Not in the graph |
| Organization rulesets | They apply a workflow with no file in the repository | Owner of the organization settings; no feed exists | Not in the graph |
