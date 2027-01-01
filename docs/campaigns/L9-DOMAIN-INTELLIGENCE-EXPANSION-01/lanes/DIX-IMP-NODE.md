<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, lane, contract-impact]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-IMP-NODE: the contract reader takes node manifests

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01.

One repair of `tools/lower_contract_impact.py` (lanes DIX-FND-1 to DIX-FND-3). No new reader, no change of the pack or the engine.

## What was wrong

1. A node manifest (`l9.semantic-compiler.node-artifact-manifest/v1`) was refused as an unknown schema. Without it, a node
   that was built against a package was not among the products a change of that package's contract touches.
2. A consumer that only a product manifest's `relationships` names gave no link, which is right, and no word, which is not.

## Rules

| Case | Links | What the answer says |
|---|---|---|
| The product manifest that the node manifest names is supplied and carries `provenance.consumed_packages` | One per record, read by the code that reads a package manifest's records. Evidence: the product manifest | Nothing more |
| That product manifest is not supplied | None | `dependencies_not_read`: "dependencies not read", with the digest that is missing |
| A product manifest of this product is supplied, with another digest | None; the join is refused | The same, with both digests |
| It is the right one and has no `consumed_packages` | None | The same: the compiler is older than 0.27.0, or was given no package. The two cannot be told apart |

- **Digest of a node:** SHA-256 over the canonical form of the whole document. Its field `manifest_digest` names the product
  manifest. A product manifest is refused, as before, unless its own field and the recomputed digest are the same.
- **What a node offers:** its `behavior_contracts`, its `actions` and the `port_ref` of each bound port.
- **Status:** when the newest build of a node was not read, an older use has the status null, not `unconfirmed`.
- **Declared relations:** `product_relations` in the answer holds one row each: "stated in a product manifest, not used as a
  link", with `consumer`, `contract_ref`, `provider`, `relation` and the document. With the relation `provide_to` the named
  product is the consumer; with every other one it is the product of the manifest. `contract_stated_in` says whether the
  relation itself names the contract or only `capabilities.requires` of the same manifest; both are null when neither does.
  A row without a contract is left out only when its provider is known to offer contracts and not this one. A row is also
  left out when the records of the same build already are the link.

## Shown by

`tests/unit/test_contract_impact_nodes.py`; on a real graph `test_a_node_is_found_through_the_product_manifest_it_names` in
`tests/integration/test_l9_facts_contracts.py`.

The compiler's own example, a node built against one package, was built with the compiler. Both versions of the reader read
its files and were asked for the contract that the node uses:

| Supplied | Before | After |
|---|---|---|
| Package, node and product manifest | Refused: unknown schema | The node is touched, `confirmed` |
| Package and product manifest | Not touched, nothing said | Not touched; the relation is shown with consumer, contract and provider |
| Package and node manifest | Refused | Not touched; dependencies not read: product manifest not supplied |
| Package, node, and the product manifest of a build without the package | Refused | Not touched; join refused, both digests |
| The node and product manifest of a build without the package | Refused | Not touched; dependencies not read: no records; the contract is required and no package was seen |

Answers from package manifests, closures and receipts differ in exactly one sentence. All 1,023 combinations of ten such
documents, five contracts each, were written before and after: the rows are byte-identical, and the account and the answers
are byte-identical once that sentence is exchanged. It is the one under `limits` that said that node-build takes no consumed
packages. That is wrong since compiler 0.27.0, so it was corrected everywhere.

## Limits

- The graph holds no trace of a node whose dependencies were not read, as it holds none of other unread layers: that is in
  the tool's account and answer. `ask_graph` therefore gives an older use of such a node `unconfirmed`, not null.
- The closure of a node (`l9.conformance-closure/v1`) has no field for consumed packages and is not read.
