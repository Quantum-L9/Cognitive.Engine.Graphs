# ADR-114: edge predicates can compare the matched relationship with the request

**Status:** Accepted
**Date:** 2026-12-23
**Decision owner:** operator (approved the `engine/config/schema.py` change on 2026-12-23)

## Context

A traversal gate asks whether the candidate has a relationship to a target node, and its
`edgepredicates` narrow which relationship counts (`docs/FEATURE_GATES.md` §38). A predicate could
only test a fixed value (`equals`) or that a string is not empty (`present`).

A relationship that stores a specification, such as an accepted form or an accepted range, could
therefore not be compared with what the request carries. A pack could only copy the range onto the
candidate node, where a candidate with several relationships can match by mixing the values of two
of them.

## Decision

1. `EdgePredicateSpec` gains two forms. Exactly one of the four forms is set.

   ```yaml
   edgepredicates:
     - {property: form, equals_param: form}
     - {property_min: mfi_min, property_max: mfi_max, contains_param: mfi}
   ```

   ```cypher
   ($form IS NULL OR rel.form = $form)
   ($mfi IS NULL OR ((rel.mfi_min IS NULL OR rel.mfi_min <= $mfi)
                 AND (rel.mfi_max IS NULL OR $mfi <= rel.mfi_max)))
   ```

2. Every predicate of a gate reads the one `rel` its `EXISTS` binds, so all of them hold for the
   same relationship.
3. Bounds are inclusive. A null query field never excludes, and neither does a null bound. A
   relationship whose `equals_param` property is null matches no given value.
4. The query field is guarded inside its own clause and is not an operand of the gate, so
   `nullbehavior: fail` does not reject a request that omits it. The compiler still lists it in
   `last_null_checked_params`, so an omitted field appears in `query_evidence_gaps`.
5. A pack is refused, at load and again at compile, when the parameter is not a declared
   `queryschema` field, when a property is not declared on the edge, or when a bound or the field
   compared with it is not `int` or `float`. An undeclared field would never be bound, and a
   mistyped comparison is null in Cypher and drops every candidate without a word. A derived
   parameter is not accepted: only `queryschema` fields are bound to null when a request omits them.
6. Prohibited factors cover every name an edge predicate carries: the property, both bounds and the
   query field. The property of an `equals` or `present` predicate was not checked before and is now.
7. Names pass `sanitize_label()`. Values travel only as query parameters.

## No new feature flag

`docs/contracts/FEATURE_FLAG_DISCIPLINE.md` asks for a flag per behaviour change. This one is inert
until a pack declares one of the new forms, so the pack is the switch, and removing the predicate
from the pack is the rollback. The existing `buyer_line_identity_enabled` still removes every edge
predicate when it is off. Decision 6 follows `prohibited_factor_full_coverage`.

## Consequences

- The published DomainSpec schema is 2.1.0, a minor version: every spec that validated still
  validates.
- Every shipped pack compiles to the same bytes as before.
  `tests/unit/test_edge_predicate_params.py` holds the digests recorded before this change.
- `domain-admission-rules.json` gains `ADM-MODEL-EDGE-PREDICATE-FORM` and
  `ADM-XREF-EDGE-PREDICATE-DECLARED`.
- No shipped pack uses the new forms yet. A pack that adopts them does so in its own change.
