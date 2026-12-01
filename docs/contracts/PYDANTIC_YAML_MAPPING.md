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
# L9 Pydantic ↔ YAML Mapping Contract

## Rule
Pydantic field names are IDENTICAL to YAML keys. No aliases. No Field(alias=...).
No model_config with populate_by_name. The spelling is whatever the schema field
is (`engine/config/schema.py`); many are flatcase (`matchentities`,
`candidateprop`, `queryparam`, `nullbehavior`). Never re-spell a key: a gate key
that is not a `GateSpec` field fails validation (RU-053, flag
`gate_spec_forbid_unknown_keys`), where it used to be silently ignored.

> **Correction for sync endpoints (D-1).** `SyncEndpointSpec` and its new
> `observedfrom` / `refnamespace` keys are flatcase in the live schema, and the
> attribute name is still identical to the YAML key. See
> `FIELD_NAMES.md` → SyncEndpoint. The new keys follow their siblings; no
> naming migration is implied.

## Example: spec.yaml ↔ DomainSpec

```yaml
# YAML (domains/plasticos_domain_spec.yaml)
domain:
  id: plasticos
  name: PlasticOS
  version: "1.0.0"

matchentities:             # ← the schema field name, verbatim
  candidate:
    - label: Facility
      matchdirection: buyer_to_seller

gates:
  - name: mfi_window
    type: range
    candidateprop_min: mfi_range_min   # ← GateSpec field names, verbatim
    candidateprop_max: mfi_range_max
    queryparam: mfi
    nullbehavior: pass                 # ← NOT null_behavior (unknown key → ValidationError)
```

```python
# Python (engine/config/schema.py)
class DomainSpec(BaseModel):
    domain: DomainMetadata
    matchentities: MatchEntitiesSpec  # ← SAME as YAML key
    gates: list[GateSpec]


class GateSpec(BaseModel):
    name: str
    type: GateType
    candidateprop_min: str | None = None
    candidateprop_max: str | None = None
    queryparam: str | int | float | bool | None = None
    nullbehavior: NullBehavior = NullBehavior.PASS  # ← SAME as YAML key
```


## Property shapes: `list` and `map` (typed sync contract)

`PropertySpec.type` is one of `string | int | float | bool | datetime | date |
duration | enum | list | map`. The two shape types carry their structure in
keys that are, like every other key, the Pydantic field names verbatim:

```yaml
- {name: certifications, type: list, items: {type: string}}
- name: processed_polymers
  type: list
  items:                       # ← PropertySpec.items (ItemSpec); required iff type is list
    type: map
    properties:                # ← ItemSpec.properties / PropertySpec.properties; required iff type is map
      - {name: code, type: string, required: true}
- name: location
  type: map
  properties:
    - {name: lat, type: float}
```

```python
class ItemSpec(BaseModel):  # extra="forbid"
    type: PropertyType  # any primitive, enum or map — never list (no list of lists)
    values: list[str] | None = None
    properties: list[PropertySpec] | None = None


class PropertySpec(BaseModel):
    ...
    items: ItemSpec | None = None  # iff type == list
    properties: list[PropertySpec] | None = None  # iff type == map
```

`list<primitive>` is storable on a node. `map` and `list<map>` are wire-only:
legal on a node only as the `field` of a `childsync` on a sync endpoint that
targets that node (admission refuses any other use; Neo4j cannot store them).
Query fields and derived parameters stay scalars. The same syntax is used by
EIE.

## Graph-only properties: `graphonly`

`PropertySpec.graphonly` (default `false`) marks a declared property that lives
only in the graph and has no CRM column, such as a reviewed key promoted from a
captured extension (`xenr_<name>`, FEATURE_GATES §39b). It is an ordinary
declared property for gates, scoring and sync; the flag tells consumers (CRM
writers, exports) not to expect or write a column for it. It changes no
compiled Cypher by itself.

```yaml
- {name: grade, type: string, graphonly: true}   # ← PropertySpec.graphonly
```

```python
class PropertySpec(BaseModel):
    ...
    graphonly: bool = False  # declared field with no CRM column; no Cypher effect
```

## Scoring dimension `metadata` (typed, computation-specific)

`ScoringDimensionSpec.metadata` is a `ScoringDimensionMetadata` model
(`extra="forbid"`). Its keys are exactly the ones the scoring assembler reads,
and like every other key they are the Pydantic field names verbatim. A key the
dimension's `computation` does not read is a validation error, so a misspelled
or misplaced key is refused at load instead of being dropped.

```yaml
scoring:
  dimensions:
    - name: docking_history
      source: computed
      computation: preference_attention
      candidateprop: depot_cluster          # the candidate's community property
      weightkey: w_history
      defaultweight: 0.1
      metadata:                              # ← ScoringDimensionSpec.metadata
        success_value: docked                # required at admission; no engine default
        outcome_community_property: docking_cluster   # optional; default: candidateprop
        # success_property, outcome_relation, outcome_node — optional
    - name: cluster_bridge
      source: computed
      computation: community_bridge
      weightkey: w_bridge
      defaultweight: 0.1
      metadata:
        community_properties: [orbit_cluster, supply_cluster]   # or declare candidateprop
    - name: depot_freshness
      source: candidateproperty
      computation: temporalproximity
      candidateprop: last_seen               # the recency date property
      maxvalue: 45.0                         # decay horizon in days
      weightkey: w_freshness
      defaultweight: 0.05
      metadata:                              # read only under temporalproximity_declared_signals_enabled
        frequency_property: dock_count       # optional; counts / frequency_scale, clamped to [0, 1]
        frequency_weight: 0.25               # optional; default 0.25
        frequency_scale: 30.0                # optional; default 30.0 (the count that scores 1.0)
        acceleration_property: dock_rate_rising   # optional; true or 1 scores 1.0
        acceleration_weight: 0.15            # optional; default 0.15
```

```python
class ScoringDimensionMetadata(BaseModel):  # extra="forbid"
    success_value: str | None = None  # preference_attention
    success_property: str | None = None  # preference_attention
    outcome_relation: str | None = None  # preference_attention
    outcome_node: str | None = None  # preference_attention
    outcome_community_property: str | None = None  # preference_attention
    community_properties: list[str] | None = None  # community_bridge
    frequency_property: str | None = None  # temporalproximity
    frequency_weight: float | None = None  # temporalproximity, [0, 1]
    frequency_scale: float | None = None  # temporalproximity, > 0
    acceleration_property: str | None = None  # temporalproximity
    acceleration_weight: float | None = None  # temporalproximity, [0, 1]


class ScoringDimensionSpec(BaseModel):
    ...
    metadata: ScoringDimensionMetadata | None = None
```

A `preference_attention` dimension without `success_value` is withheld at
admission (`undeclared scoring metadata: …`, flag
`preference_attention_metadata_required_enabled`).

A `temporalproximity` dimension's recency takes the weight its declared
auxiliary signals leave (1.0 when it declares none); a weight or scale
declared without its property, or auxiliary weights summing past 1.0, is
refused by the compiler. The keys are read only under
`temporalproximity_declared_signals_enabled` (FEATURE_GATES §37).

## BANNED Patterns

```python
# ❌ No aliases
class GateSpec(BaseModel):
    nullbehavior: NullBehavior = Field(alias="nullBehavior")  # BANNED


# ❌ No re-spelled keys (the YAML key must be the field name)
class DomainSpec(BaseModel):
    match_entities: MatchEntitiesSpec  # BANNED — the field is matchentities


# ❌ No camelCase
class DomainSpec(BaseModel):
    matchEntities: MatchEntitiesSpec  # BANNED
```

```
