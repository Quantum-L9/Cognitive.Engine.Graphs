<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, lane, contract-impact]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-FND-1: read and store the compiler's dependency records

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01.

Brief-SHA256: 8b1741191ddd5a1a3451e44139a95f653b39806a8ce6b4db6abf6a9646976fcd

Lane DIX-FND is three pull requests, by the CTO's ruling on size. This one reads, verifies and stores. DIX-FND-2 adds what a
contract change touches, how well each link is supported and which requirements are unmet. DIX-FND-3 adds the graph.

## Acceptance criteria covered here

| Id | Criterion | Shown in `tests/unit/test_lower_contract_impact.py` by |
|---|---|---|
| AC-2 | Every edge comes from a compiler output and names its digest; no resolution, no source text, no guess from names | `every_edge_names…`, `the_tool_opens_no_file_but…`, `a_similar_name…` |
| AC-3, facts | Two versions of a contract are two contracts | `two_versions…` |
| AC-5, account | What was read is stated; a product outside is not observed | `the_account_states…` |
| AC-6 | Any order, any repeat: the same facts; older never replaces newer | `any_order…`, `an_older_compilation…`, `nodes_of_separate_runs…` |
| AC-7 | A digest that does not verify, or an unknown schema, is refused by name | the last section of the file |

## The source

`l9.semantic-compiler.package-artifact-manifest/v1`, read at l9-semantic-compiler-engine `f5bd4e8` (0.26.0). `package-build`
writes it to `<out>/package/evidence/artifact-manifest.yaml`. Its digest is that of its canonical JSON. It is published nowhere
central, so the tool runs on files it is handed. It holds one record for each direct package a product
consumes, and the contracts it offers. It does not state lower layers, requirements nobody answered, or when it was built.

## Decisions

- **Order is publication time**, given in the index, because the producer states none. A late rebuild of old source
  therefore counts as newer. The account says so under `limits` and shows the source revision beside the time where the
  index states it. The stated time is kept to the microsecond: `observed_micros` gives the order, `observed_epoch` stays whole
  seconds. A finer time is refused. Two compilations of one product at one time are both kept: neither is
  known as the newer, and DIX-FND-3 says what that means for a status.
- **Nodes are immutable.** Properties follow from the key, so load order cannot matter.
- **A contract is its exact reference.** Nothing parses a version. The digest of a behavior contract is not read here;
  DIX-FND-2 reads and stores it, and also what a package offers.

Proposed names: `CompiledProduct`, `CompiledPackage`, `CompilationObservation`, `SemanticContract`; `OBSERVATION_OF`,
`COMPILED_TO`, `BOUND_TO`, `USES_CONTRACT`. Imported from `tools/lower_topology_packets.py`: `canonical`,
`sha256`, `write_jsonl`, `MAX_BATCH`.
