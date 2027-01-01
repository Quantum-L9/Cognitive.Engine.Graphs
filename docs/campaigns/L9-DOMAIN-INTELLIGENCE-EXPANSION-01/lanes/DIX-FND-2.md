<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [campaign, l9-domain-intelligence-expansion-01, lane, contract-impact]
owner: engine-team
status: active
/L9_META -->

# Lane DIX-FND-2: what a contract change touches, and how well each link is supported

Campaign: L9-DOMAIN-INTELLIGENCE-EXPANSION-01.

Brief-SHA256: 8b1741191ddd5a1a3451e44139a95f653b39806a8ce6b4db6abf6a9646976fcd

The second of three pull requests, stacked on DIX-FND-1. `--contract REF` answers for one contract. The answer and its
evidence are lowered too, so that DIX-FND-3 can ask the graph.

## Acceptance criteria covered here

| Id | Criterion | Shown in `tests/unit/test_contract_impact_answer.py` by |
|---|---|---|
| AC-1 | Used directly by one product, through a binding by another, and not by a third: exactly the first two are named, each with its path | `a_change_names…` |
| AC-3 | A change to version 2 does not touch a consumer of version 1 | `two_versions…` |
| AC-4 | A receipt is evidence about one exact subject; its grade is kept, and only `canonical` is canonical | `a_receipt_is_evidence…`, `only_the_canonical_grade…` |
| AC-5 | An answer states what it covers; a product outside is not observed | `an_answer_states…` |
| AC-6, answer | An older compilation never replaces a newer one | `an_older_compilation…`, `a_late_rebuild…` |
| AC-7 | The same refusals for closures, receipts and product manifests | `a_document_that_does_not_verify…`, `documents_that_disagree…` |
| AC-10 | An unmet requirement, an unread layer and the limits are visible | `an_unmet_requirement…`, `a_layer_whose_manifest…` |

## The sources this part adds

Read at l9-semantic-compiler-engine `f5bd4e8` and l9-conformance `6b7bd96`. DIX-FND-1 describes the package manifest.

| Document | Written to | What it states | Its digest | What it cannot answer |
|---|---|---|---|---|
| `l9.conformance-closure/v3` | `birth-closure`, `<out>/conformance/closure.json` | The package digest, that package's records with `dir`, the source revision | The bytes of the file | As the package manifest; it lists no offered contract |
| `l9.product-manifest/v1`, schema `semantics/product_manifest.schema.yaml` of Quantum-L9/.github at `41df652` | `product-build`, `product-manifest.yaml` | `capabilities.requires[]`: a capability and its contracts | Canonical JSON without `manifest_digest`; the package manifest names it | Which product would provide it |
| `l9-conformance/conformance-receipt@1` to `@5` | the conformance runner | One exact subject, its authority, grade and verdict | Canonical JSON without its digest and identity | `@1` to `@3` name no package, so they attach to none |

None is published centrally. l9-conformance keeps 16 receipts in its tree: all are graded `candidate_authority_rehearsal`,
none is canonical, and one repeats a `consumed_packages` record.

The tool was run on the compiler's own invented products (`tests/test_recursive_composition.py`: a chain, a shared
dependency, a rebuilt lowest layer, a build without its package) and on those receipts, in a container. Every digest
verified. None of it is committed here.

## Decisions

- **"Through a binding"** means: compiled against a package that itself uses the contract. Records are joined by manifest
  digest and by nothing else. There is one path for each direct package a contract is reached through, the shortest.
- **Status**, in the words of answer format v1: `confirmed` when the product's newest observation states it,
  `unconfirmed` when only an older one does. Nothing shows that an unconfirmed one ended. Nothing is `retired` here,
  because no compilation declares its list complete. "Newest" goes by `observed_micros`, the stated time in full.
  `offered_by` uses the same two words: an offer that the newest build no longer makes is `unconfirmed`. It
  names every package that offers the contract at the last time one did, so two when two builds state that time.
- **An unmet requirement is no dependence.** It is shown in the account and the answer and is never stored as a link. It
  reads "requires this capability under this contract, no package seen", holds for that build only, and names no
  provider. `relationships.products` is not read. Without a product manifest, or without its `capabilities`, it is unknown.
- **A receipt is not a compilation**, though `@4` repeats the records. A late run over an old package would otherwise look
  newer than the current one.
- **One observation states a fact once.** The key of a statement names no document, so a manifest and a closure of one build
  and one publication give one statement, in one run or in two. `evidence_refs` names every document that was read for it;
  the graph has them on the edges.

The digest of a behavior contract is stored as `contract_digest` of the statement that names it.

New names: `DependenceStatement`, `ConformanceReceipt`; `OFFERS_CONTRACT`, `ON_CONTRACT`, `STATED_BY`,
`ATTESTS`.
