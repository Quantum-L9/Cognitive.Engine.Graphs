<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, lane, contract-impact]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-FND: impact of a contract change

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01.

Brief-SHA256: 8b1741191ddd5a1a3451e44139a95f653b39806a8ce6b4db6abf6a9646976fcd

## Objective

An offline reader that turns the dependency records of the Semantic Compiler, and l9-conformance receipts, into graph
facts, so that the graph can answer: which products does a change to this contract touch, by which path, and how well
is each link supported?

It is `tools/lower_contract_impact.py`. It reads files and writes `sync` batches, an account and, on request, an
answer. It sends nothing.

## Acceptance criteria

| Id | Criterion | Shown by |
|---|---|---|
| AC-1 | A contract used by one product directly and by one through a binding, and not by a third: exactly the first two are named, each with its path | unit `a_change_names_the_direct_and_the_bound_product…`; integration `the_graph_names_exactly…` |
| AC-2 | Every edge comes from a compiler output or a receipt and names its digest; no resolution, no source text, no guess from names | unit `every_edge_names_the_digest…`, `the_tool_opens_no_file_but…`, `a_similar_name_makes_no_link` |
| AC-3 | Version 1 and version 2 stay apart | unit `two_versions_of_a_contract…`; integration `a_new_version_touches_only…` |
| AC-4 | A receipt is evidence about one exact subject; its grade is kept | unit `a_receipt_is_evidence…`, `only_the_canonical_grade…`; integration `a_receipt_is_stored…` |
| AC-5 | An answer states what it covers; a product outside is not observed | unit `an_answer_states_what_it_covers…` |
| AC-6 | Any order, any repeat: the same facts; older never replaces newer | unit `any_order…`, `an_older_compilation…`, `nodes_of_separate_runs…`; integration `an_older_compilation_loaded_last…` |
| AC-7 | A digest that does not verify, or an unknown schema, is refused by name | unit `a_document_that_does_not_verify…`, `an_unknown_schema…` |
| AC-8 | Loaded through CEG's `sync` action under a pack apart from `l9-ops`; PlasticOS answers are equal before and after | integration, all; `plasticos_answers_the_same…` |
| AC-9 | What each source emits, where it is published, what it cannot answer, and the pin kinds with owners | this document |
| AC-10 | A required product without a record is unknown, and the limits are visible | unit `a_required_product_without_a_record…`, `without_a_product_manifest…`, `what_the_compiler_accepts…`; `limits` in every answer |

## The sources

Read at l9-semantic-compiler-engine `f5bd4e8` (0.26.0) and l9-conformance `6b7bd96` (0.5.1).

| Document | Written by, to | What it states | Its digest | What it cannot answer |
|---|---|---|---|---|
| `l9.semantic-compiler.package-artifact-manifest/v1` | `package-build`, `<out>/package/evidence/artifact-manifest.yaml` | The product, the contracts it offers, and one `consumed_packages` record for each direct package: product, manifest digest, contracts, behavior contracts with digests | Canonical JSON of the document | Layers below the direct packages. Requirements nobody answered. When it was built |
| `l9.product-manifest/v1` | the same command, `<out>/product/product-manifest.yaml` | `capabilities.requires` with contract references, `relationships.products`, and the same records | Canonical JSON without its own `manifest_digest`; the package manifest names this digest | Who provides an unanswered requirement |
| `l9.conformance-closure/v3` | `birth-closure`, `<out>/conformance/closure.json` | The package digest, the same records with `dir`, and the product's source revision | The bytes of the file | As the package manifest, and it offers no contract list |
| `l9-conformance/conformance-receipt@1` to `@5` | the conformance runner | One exact subject, the authority, the grade and the verdict | Canonical JSON without `receipt_digest` and `receipt_identity` | `@1` to `@3` name no compiled package, so they attach to none |

**Where they are published: nowhere central.** A producer's files exist where its command ran. l9-conformance keeps 16
receipts in its tree, all graded `candidate_authority_rehearsal`; none is canonical. Exactly one carries a
`consumed_packages` record. A feed is a separate decision; until there is one, this reader runs on files somebody
hands it.

**Measured on real output.** The compiler's own invented products (`tests/test_recursive_composition.py`: a chain of three
and a shared dependency, a rebuilt lowest layer, and one build with its package left out) and the 16 receipts were read
in a container. Every digest verified and the paths were the ones that test builds. None of it is committed here.

## The input contract

One JSON object per document, in JSON Lines:

```json
{"schema": "<a schema above>", "path": "<file under --root>", "digest": "sha256:…",
 "publication": {"run_id": "…", "published_at": "2026-12-31T00:00:00Z"}}
```

The producers state no time, so the publication does. That is the only order there is: a rebuild of old source that is
published later counts as newer. Two compilations of one product at one time are refused.

A receipt repeats the records of the package it judged, from `@4` on. They are not read as a compilation: a late run
over an old package would then look newer than the current one.

## The facts

Proposed names. They stay in this lane's own pack, `tests/fixtures/l9_facts/contracts/pack/spec.yaml`.

| Node | Key | Meaning |
|---|---|---|
| `CompiledProduct` | product reference | A product, whatever its build |
| `CompiledPackage` | manifest digest | One compiled package |
| `CompilationObservation` | digest of product, package, run and time | One publication of one package |
| `SemanticContract` | the exact reference | A contract or behavior contract. Two versions are two nodes |
| `DependenceStatement` | digest of its observation and content | "This product rests on this contract", with path, digests, support, time and evidence |
| `ConformanceReceipt` | receipt identity | One receipt with its grade as stated |

Edges: `OBSERVATION_OF`, `COMPILED_TO`, `BOUND_TO`, `USES_CONTRACT`, `OFFERS_CONTRACT`, `ON_CONTRACT`, `STATED_BY`,
`ATTESTS`.

- **"Through a binding"** means: the product was compiled against a package that itself uses the contract. The two
  records are joined by the manifest digest and by nothing else. There is one statement for each direct package a contract
  is reached through, with the shortest path.
- **Nodes are immutable.** Properties follow from the key. A new compilation is a new observation with its own
  statements, so load order cannot matter.
- **Status** is read from stored observations. `confirmed`: the product's newest observation states it. `unconfirmed`: an
  older one does and the newest does not; nothing shows that it ended. Nothing is ever `retired` here: a missing record can
  mean that a package was not given, so no compilation declares its list complete.
- **Support** is `bound` or `required_without_record`. The second is a requirement whose provider is unknown.
- `confidence` is the constant 1.0, because the row contract wants a number. It says the digest was checked.

## Limits an answer carries

- Records are direct. A package whose own manifest was not supplied is listed under `layers_not_read`.
- Without a product manifest, `requirements_stated` is false and unanswered requirements are unknown, not none.
- The compiler accepts two providers of one contract, and one shared package at two digests. Both are listed under
  `irregularities`. Its owner is correcting this.
- `node-build`, `implementation-build` and `repo-contracts` take no consumed packages, so such products state none.

## Pins that matter for a contract change, and their owners

A contract change also reaches consumers that no compiler record names. An earlier measurement on the staging graph
(Cursor-Governance #2501, "Second slice") found that the graph named callers a Foundation change does not affect and missed
the pins that count. This lane reads none of them. The first three are in the documents above; the rest need their owner.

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

## Imports

From `tools/lower_topology_packets.py`: `canonical`, `sha256`, `write_jsonl`, `MAX_BATCH`. From `tools/path_policy.py`: the
root checks. `write_jsonl` stamps the tag of the campaign it was written for next to this lane's tag; only the tool's local
output carries it.

## Write paths

`tools/lower_contract_impact.py`, `tests/fixtures/l9_facts/contracts/**`, `tests/unit/test_lower_contract_impact.py`,
`tests/integration/test_l9_facts_contracts.py` and this file.
