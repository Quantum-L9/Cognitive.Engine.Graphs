<!-- L9_META
l9_schema: 1
origin: engine-specific
engine: graph
layer: [docs]
tags: [evidence, lane-d, relationship, observed-association, gds, louvain, communitymatch, plasticos]
owner: engine-team
status: active
/L9_META -->

# Lane D: closed-load relationships on the PlasticOS pack, from sync to match score

Evidence for EIE gate G3 (UP-9) and for the combined A+B+D qualification. It records
what CEG does with the relationship mapping the operator admitted for **staging
qualification** on 2026-12-20. It activates nothing: every flag named here ships off,
and no deployed pack is changed by this repository.

- Witness: `tests/integration/test_plasticos_relationship_intelligence.py`, run on
  Neo4j 5.18 enterprise with GDS through testcontainers on 2026-12-20. `pytest -s`
  prints the tables below.
- Pack: the shipped PlasticOS design pack plus the mapping in
  `tests/fixtures/plasticos_relationship_mapping.py`.

## The mapping

| Declaration | Value |
|---|---|
| Facility node endpoint `refnamespace` | `res.partner` |
| Relationship endpoint | `/v1/sync/transacted-with`, `TRANSACTED_WITH`, `Facility` to `Facility`, `UNWINDMERGE` |
| `observedfrom` | `{provider: odoo, fromobjecttype: res_partner, toobjecttype: res_partner, associationcategory: PLASTICOS_LOAD, associationtypeid: 1}` |

The design pack file does not carry these lines yet. Its bytes are hash-pinned
(`tests/fixtures/test_only_packs/TEST_ONLY.json` and four unit tests) and the open
pull request #804 changes the same pins, so the file edit is a follow-up stacked on
#804. Until then the fixture module is the one place the values live.

Consequence of `refnamespace`: the Facility endpoint accepts only ids of the form
`res.partner:<id>`. Odoo already sends that form (IB-Odoo_19 gate-integration ADR-005).

## Staging flag set used by the witness

`relationship_sync_enabled`, `observed_association_required`,
`gds_tenant_scoped_projection_enabled`, `gds_projection_evidence_filter_enabled`,
`gds_projection_qualified_evidence_enabled`, `communitymatch_singleton_as_unknown_enabled`.

Relationship withdrawal is not exercised here. It is covered on a real graph by
`tests/integration/m2_relationship_withdrawal/` and
`tests/integration/test_withdrawn_edges_excluded_real_graph.py`.

## What was observed

Graph: two supplier sites (101, 102), two buyers with trade history (201, 202; four
observed positive relationships), a cold-start buyer near the request with strong
credit (301), a cold-start buyer with the same evidence as 201 (302), a buyer whose
only relationship is negative (303), and another tenant's two facilities in the same
database with a relationship into 201.

| Check | Result |
|---|---|
| Relationship rows as EIE sends them are admitted; a replay writes nothing | 5 edges after two identical batches |
| R11: the relationship reaches its consumer | 101, 102, 201 and 202 share one community; 201 and 202 score 0.92 on `community_match` |
| R12: no community spans tenants | the two tenants' community ids are disjoint; the job reports 2 tenants |
| Negative evidence joins nobody | 303 is a one-member community |
| R13: a facility with no qualified relationship is unknown, not a mismatch | 301, 302 and 303 score 0.5 with the singleton flag, 0.2 without it |

Match rows for a PET request carrying the trading community (rank, score, `community_match`):

| Facility | Before Louvain | After, staging flags | After, singleton flag off |
|---|---|---|---|
| 301 cold start, strong | 1, 0.5482, 0.5 | 1, 0.5482, 0.5 | 1, 0.5182, 0.2 |
| 201 historical | 2, 0.3137, 0.5 | 2, 0.3557, 0.92 | 2, 0.3557, 0.92 |
| 202 historical | 3, 0.3137, 0.5 | 3, 0.3557, 0.92 | 3, 0.3557, 0.92 |
| 302 cold start, equal evidence | 4, 0.3137, 0.5 | 4, 0.3137, 0.5 | 4, 0.2837, 0.2 |
| 303 negative only | 5, 0.3137, 0.5 | 5, 0.3137, 0.5 | 5, 0.2837, 0.2 |

## Reading

- With the staging flags, publishing relationships changes the score of facilities
  that have them (+0.042) and of no other facility. Without the singleton flag every
  facility with no relationship loses 0.03.
- The historical partner's lead over an otherwise equal new buyer is the community
  term only: `w_community` 0.1 times (0.92 minus 0.5) = 0.042. The other dimensions of
  the direction sum to 0.9, so a new buyer that is better on them outranks it (301).
- The signal reaches a match only when the request carries `community_id`. A request
  without it scores 0.5 for every candidate, as before any relationship existed.

## Not established here

- Whether any deployment declares `louvain_community`, sets these flags, or runs on
  Neo4j Enterprise 5.7+ (the relationship uniqueness constraint needs it): UNKNOWN,
  operator-held.
- Whether `TRANSACTED_WITH` should influence live matching, and at what weight (OD-25
  question 4). That is decided at the combined qualification.
- Real-world lift. The graph above is synthetic.
- `facility_similarity`: the pack's job declares no `writeproperty`, `SIMILAR_TO` is
  not in the ontology, and the `nodeSimilarity` projection is not tenant-scoped. It is
  not qualified by this lane's first change.
