<!-- L9_META
l9_schema: 1
origin: l9-template
engine: graph
layer: [docs, contracts]
tags: [L9_TEMPLATE, contracts]
owner: platform
status: active
/L9_META -->

<!-- L9_TEMPLATE: true -->
# L9 Domain Spec Versioning Contract

## Rule
Domain spec YAMLs use semantic versioning with stage suffixes that indicate
how the spec was produced. The version drives schema migration behavior.

## Version Format
```

{major}.{minor}.{patch}-{stage}

```

## Stages (in order)
| Stage | Meaning | Who/What Creates It |
|-------|---------|-------------------|
| `seed` | Auto-generated from CRM field scan | ENRICH schema discovery (Phase 0) |
| `discovered` | Fields added by enrichment passes | ENRICH convergence loop (Phase 1-2) |
| `inferred` | Derived fields added by inference | ENRICH inference engine (Phase 2-4) |
| `proposed` | Native graph decisions authored, awaiting review | CEG graph domain owner |
| `reviewed` | Human-reviewed and approved | Human approval |
| `production` | Deployed and active | Release process |

EIE discovery/enrichment supplies evidence and purpose-specific enrichment
proposals, not CEG match, gate, scoring or graph-policy authority. A CEG domain
owner explicitly authors those native decisions; EIE never auto-promotes them.

## Example Progression
```

0.1.0-seed         → CRM scan: name, city, phone, notes, category
0.2.0-discovered   → Enrichment added: materials_handled, process_types, contamination_tolerance
0.3.0-inferred     → Inference added: material_grade, facility_tier, buyer_class
0.4.0-proposed     → CEG graph owner authored native decisions, awaiting human review
1.0.0-reviewed     → Human approved all proposed changes
1.0.0-production   → Deployed to graph engine
1.1.0-discovered   → New enrichment cycle discovered: moisture_tolerance

```

## Field Metadata on Discovered/Inferred Fields
```yaml
- name: material_grade
  type: enum
  values: [A, B+, B, C, D]
  managed_by: computed                    # "api" | "computed" | "enrichment" | "gds"
  derived_from: [materials_handled, contamination_tolerance, process_types]
  discovery_confidence: 0.85
  auto_proposed: true
```


## BANNED

```python
# ❌ No version-less specs
domain:
  id: plasticos
  # version: ???     ← MISSING — every spec MUST have a version

# ❌ No arbitrary version strings
  version: "latest"     # WRONG
  version: "v2"         # WRONG — use semver
  version: "2026-03-01" # WRONG — use semver with stage
```


## Identity (CEG-IDENT-01 / CEG-DBNAME-01, decided 2026-10-22)

One customer, one directory, one versioned spec, one database:

```
tenant_id == domain.id == domains/<tenant_id>/spec.yaml == Neo4j database name
```

- The **tenant id** carried by a packet (`packet.tenant.org_id`) is the spec id
  the loader resolves (`domains/<tenant_id>/spec.yaml`, directory name is the
  lookup key) and the database the driver binds. There is no mapping layer,
  table or alias between the three; a payload `domain` that differs from the
  packet tenant is rejected, not translated.
- **Grammar** (`engine.utils.security.validate_tenant_id`, applied by the loader
  before any path is built and by the driver before `CREATE DATABASE`): the
  Neo4j 5 database-name grammar, lowercase only — 3 to 63 characters, starts
  with a letter, then only letters, digits, dots (`.`) and dashes (`-`), and
  never starting with `system`. Regex after the lowercase requirement:
  `^[a-z][a-z0-9.-]{2,62}$`. Neo4j would lowercase a mixed-case name and accept
  an underscore; this contract refuses both so the identifier is byte-identical
  on every node.
- **Vertical templates are provenance, not tenants.** A shipped pack such as
  `roofing-company` is the template it is named after. A customer spec derived
  from it records that origin and nothing else:

```yaml
domain:
  id: acme.roofing          # the tenant id, the directory, the database
  name: Acme Roofing
  version: 1.0.0-reviewed
  template:                 # REQUIRED on customer specs; absent on shipped verticals
    id: roofing-company
    version: 1.2.0-production
    source: crm-scan        # optional: what produced the first revision
```

### Identity BANNED

```yaml
# ❌ tenant ids outside the grammar (refused by the loader before disk is touched)
domain:
  id: Acme_Roofing          # uppercase and underscore
  id: systemacme            # reserved prefix
  id: ab                    # under 3 characters

# ❌ a vertical name reused as a tenant id for a second customer
#    (two customers, one directory, one database — the contract forbids it)
# ❌ any tenant→domain or tenant→database mapping in code, config or payload
```

## Migration Rules

- `seed` → `discovered`: ADD columns only. Never drop.
- `discovered` → `inferred`: ADD computed columns. Set `managed_by: computed`.
- Any stage → `production`: Requires human review OR auto-approval (Autonomous tier).
- Major version bump: Breaking ontology change (node/edge type renamed or removed).
- Minor version bump: New fields, gates, or scoring dimensions added.
- Patch version bump: Threshold/parameter tuning only.

### Tenant association mapping and approved relevance (QM.POC0.TENANT_ASSOCIATION_MAPPING.004, D-6)

These are semantic changes, never parameter tuning:

| Change | Bump |
|---|---|
| Add, change or remove an `observedfrom` entry, or move it to another endpoint | minor |
| Add, change or remove an edge's `evidencerelevance` | minor (not patch) |
| Add `refnamespace` to a node label that has no synced nodes yet | minor |
| Change or remove a label's `refnamespace` once nodes exist under it | major — it renames every node identity of that label |
| Rename or remove the target edge type of an observed endpoint | major |

### Typed property shapes (typed sync contract, 2026-11-11)

The `list` / `map` property types are a purely additive schema change: every
spec that validated before validates unchanged. In a spec:

| Change | Bump |
|---|---|
| Declare a property a sync endpoint already carries (e.g. a childsync field as `list<map>`) | minor |
| Add a `list<primitive>` property, or a `list<map>` consumed by a new childsync | minor |
| Change a declared property's type or its `items` / `properties` (e.g. `list<string>` → `list<map>`, a map member becomes `required`) | major — producers' rows that conformed are refused |
| Remove a map member or a declared property producers send | major |

PlasticOS 1.4.0 declares `Facility.processed_polymers` (minor).

`evidencerelevance` reaches scoring only from a `-reviewed` or `-production`
spec (D-8b). A spec carrying `observedfrom` or `evidencerelevance` is promoted
to `-production` only after human review.

```

## Native operator publication and revision identity

The bounded native CEG publisher (`tools/publish_domain_pack.py`) requires an explicitly supplied named reviewer, external approval reference, and exact reviewed-input SHA-256. This lane never infers auto-approval from the earlier tier/stage progression examples. It does not produce gates/scoring from EIE enrichment, require a semantic compiler, or rewrite the reviewed file to change its stage. Unsuffixed repository templates remain readable under the existing default runtime policy but cannot be published by this operator tool; publication requires an already authored `-reviewed` or `-production` version.

Published identity is `tenant_id == domain.id == <root>/<tenant_id>/current.json tenant_id == Neo4j database name`. The atomic `ceg.domain-current/v1` JSON pointer selects `<root>/<tenant_id>/revisions/<bare-sha256>/spec.yaml` plus an immutable `ceg.domain-approval/v1` `receipt.json`. The receipt binds tenant, native version, published and reviewed-input digests, named reviewer, external approval reference, timezone-aware review/assertion time, and the previous admitted digest (required null on first publication). The pointer carries `schema`, `tenant_id`, `version`, and `sha256`; pointer/receipt/YAML/version/path digests must agree.

Changed input bytes require a new native version. Forward publication refuses numeric-version or production-to-reviewed downgrades. Explicit rollback freshly validates an existing reviewed revision and changes only the atomic pointer, not its approval history. Approval receipts are unsigned operator assertions, not authenticated reviewer identities; independent authorization, approval auditing, operator store permissions, read-only runtime mounts, and cross-engine compatible-pair checks remain separately required. Runtime receipt and production-stage flags ship off without changing any existing defaults. See [native publication runbook](../runbooks/domain-pack-publish.md) for exact JSON/API contracts, admission requirements, atomicity, and rollback limits.

## Schema artifact and version

The structure of a domain spec is published as a JSON Schema (2020-12) that
other repositories pin, for example the semantic compiler's CEG target
(issue #400 B1/B2). This is the version of the *schema contract*; it is
unrelated to any spec's own `domain.version`.

| Item | Location |
|---|---|
| Authority | `engine/config/schema.py` (`DomainSpec`) |
| Declared version | `engine/config/domain_spec_schema_version.py` (`DOMAIN_SPEC_SCHEMA_VERSION`) |
| Version ledger | `engine/config/domain_spec_schema_version.py` (`DOMAIN_SPEC_SCHEMA_LEDGER`, append-only) |
| Generated artifact | `docs/contracts/data/models/domain-spec.schema.json` |
| Generator and drift check | `tools/export_domain_spec_schema.py` (`--check`) |
| Tests | `tests/contracts/test_domain_spec_schema_export.py`, `tests/contracts/test_domain_spec_schema_version_ledger.py`, `tests/contracts/test_domain_spec_schema_ledger_history.py` (unit, run in `make test`) |

The artifact's `$id` ends in `domain-spec/<version>/domain-spec.schema.json`.
The generator prints the artifact's sha256; a consumer pins the version and
that digest together. The artifact is generated, never edited by hand.

**Bump rule.** Any field change in `engine/config/schema.py` that changes the
generated schema requires, in the same change, a bump of
`DOMAIN_SPEC_SCHEMA_VERSION`, a new last entry in `DOMAIN_SPEC_SCHEMA_LEDGER`
mapping that version to the contract digest the check prints, and a
regenerated artifact (`python tools/export_domain_spec_schema.py`).

| Change to the schema | Bump |
|---|---|
| A spec that validated is now refused: field removed or renamed, field becomes required, type or enum narrows | major |
| Every spec that validated still validates: new optional field, widened type or enum | minor |
| No validation change: titles, descriptions, displayed defaults | patch |

`--check` fails in two cases. The artifact no longer matches `schema.py`
(drift). Or the contract digest (sha256 of the sorted
`DomainSpec.model_json_schema()`, without `$id`, header or comment) is not the
ledger entry of the declared version, so a regenerated artifact under an
unchanged version is refused too. The ledger must end at the declared version
and ascend by semver.

Entries are append-only. `test_domain_spec_schema_ledger_history.py` reads the
ledger at the merge base with `main` through `git show` and fails when a
published entry's digest changed, an entry was removed or the entries were
reordered; appending passes. It finds the base as `git merge-base HEAD
origin/main`, else the first parent of a pull_request or merge_group merge
commit (the Core checkout: depth 2, no `origin/main` ref), else after an
explicit `git fetch origin main`. When none works it fails and names each
attempt; it never skips. Choosing major, minor or patch stays a review
decision. The pinned Pydantic version in `uv.lock` is an
input of the export: an upgrade that changes the output also needs a
regeneration and at least a patch bump.

**What the schema does not state.** It covers structure only. Pydantic
validators (cross-references, weight ceiling), the tenant-id grammar and loader
admission (`withholding_reason`, `admission_defects`) are not expressed, so a
spec that validates against the schema can still be refused by the loader.

## 2026-12-05 correction: how a spec is produced and delivered today (issue #400 A8)

*Additive and append-only. Where this section and "Stages (in order)" or
"Example Progression" above disagree, this section is current. Code facts are
at CEG `main` `dd752ce`.*

**Nothing generates a spec today.** The "Who/What Creates It" column above
describes an intended pipeline, not running code:

- `seed`, `discovered` and `inferred` have no producer that reaches a CEG
  runtime. CEG's own CRM-to-YAML code, `engine/intake/`, is unreachable at
  runtime: `register_intake_handlers` (`engine/intake/api.py:188`) is never
  called, and `init_intake` is called only from `tests/unit/test_intake.py`.
- Its output is a proposal document, not a loadable spec.
- The EIE paths that emit a `-seed` YAML or a `-discovered` revision feed no
  spec to CEG. Issue #400 "Verified state" lists them (EIE `main` `3099f3b`).
- CEG has no handler or action that writes, registers or promotes a spec.
- The loader still accepts every stage suffix as version grammar
  (`engine/config/loader.py:140`). Accepting a suffix does not imply a producer.

**Lifecycle today:**

1. **Author.** A CEG domain owner writes the spec by hand. The semantic
   compiler's CEG target (issue #400 WS-C) does not exist yet. When it lands,
   it emits `-proposed` only.
2. **Validate.** Run
   `python tools/validate_domain.py <spec.yaml> --complete --require-reviewed`,
   adding `--receipt` for a published revision. This applies the full loader
   admission path and the rule catalogue
   `docs/contracts/data/models/domain-admission-rules.json`. Without
   `--complete`, the command runs authoring checks only.
3. **Review.** A named human reviews the spec. A stage suffix is a claim in
   the file, not an approval record.
4. **Publish.** `tools/publish_domain_pack.py` requires a named reviewer, an
   external approval reference and the reviewed-input SHA-256. It writes an
   immutable revision and receipt into the operator's pack root (see "Native
   operator publication and revision identity" above and
   `docs/runbooks/domain-pack-publish.md`).
5. **Deliver.** Delivery uses a mounted read-only volume (#400 D1). Production
   serves only the operator-owned pack root mounted at `/app/domains`
   (`docker-compose.prod.yml`, `CEG_DOMAINS_DIR`, required and read-only).
   No image ships a repository pack; `tests/architecture/` guards both.
   Under `L9_ENV=prod`, `DOMAINS_ROOT_REQUIRED_IN_PROD` (default `True`,
   `docs/FEATURE_GATES.md` §35) makes startup fail when `DOMAINS_ROOT` is unset
   or unreadable.

**Stage enforcement today:**

- Publisher and receipt mode always enforce the stage.
- Legacy-layout admission requires `-reviewed` or `-production` only when
  `DOMAIN_PRODUCTION_STAGE_REQUIRED` is on (default `False`).
- `evidencerelevance` reaches scoring only from a `-reviewed` or `-production`
  spec.

**Identity paths above.** In "Identity", `domains/<tenant_id>/spec.yaml` means
`<DOMAINS_ROOT>/<tenant_id>/spec.yaml` (the legacy layout). A published
revision is selected by `<root>/<tenant_id>/current.json`. The repository has no
top-level `domains/` directory: design packs live under
`tests/fixtures/design_packs/` and are never loaded in production (`AGENTS.md`,
2026-11-13 correction).
