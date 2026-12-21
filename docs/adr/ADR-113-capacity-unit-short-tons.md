# ADR-113: `capacity_tons_month` is US short tons per month

**Status:** Accepted
**Date:** 2026-12-19
**Decision owner:** operator (decision of 2026-12-19, business-constellation audit of the same date)
**Counterparts:** Enrichment.Inference.Engine ADR-013; IB-Odoo_19 ADR-012 amendment (e)

## Context

Three repositories read and write the facility property `capacity_tons_month`, and none of them
agreed on its unit.

- CEG stated no unit. The PlasticOS pack said "Monthly processing capacity in tons".
- EIE's cartridge declared `unit: t/month`, the metric tonne, from revision 0.6.0
  (operator decision of 2026-11-13).
- Odoo stores capacity in pounds per month and sends `pounds / 2000` to the graph, a US short ton.

`engine/handlers.py` `_capacity_evidence` subtracts `capacity_tons_month` from the request's
`volume_tons` with no conversion. A value EIE supplied as 100 metric tonnes reached Odoo as
220462 lb and returned to the graph as 110.231 under the same property name.

## Decision

1. `capacity_tons_month` is **US short tons (2000 lb) per month**. This is the unit of the graph
   property, whoever writes it.
2. The request's `volume_tons`, the other operand of capacity evidence, is **US short tons**.
3. The PlasticOS pack states both: `unit: short_ton/month` on `Facility.capacity_tons_month` and
   `unit: short_ton` on queryschema `volume_tons`. The pack version is 1.6.1.
4. `capacity_evidence` is added to the draft match-response schema, which it was missing from,
   with the same statement.

`PropertySpec.unit` and `QueryFieldSpec.unit` already exist in `engine/config/schema.py`. No schema
or engine code changes: the engine still compares the declared values as given and converts nothing.
A writer must send the declared unit.

## Consequences

- The numeric tests of capacity evidence are unit-free and do not change.
  `tests/unit/test_plasticos_capacity_units.py` locks the declared units.
- The pack bytes changed, so the pins that bind them moved in the same commit: the test-only pack
  and `tests/fixtures/test_only_packs/TEST_ONLY.json` (r11), the predecessor golden
  `tests/fixtures/native_authoring_predecessor_f8d933.json`, and the three version assertions.
- EIE publishes a new cartridge revision declaring `short_ton/month`, and refreshes its CEG
  snapshot and pair record against this pack.
- Odoo already sends short tons to the graph. Its enrichment conversion and sweep candidate change
  to the same unit.

## Not decided here

- The other `*_tons` properties of the pack (`SupplyOpportunity.available_tons`, the
  `volume_tons` of `MaterialIntake`, `BuyerDemand` and `TRANSACTED_WITH`) keep their undeclared
  unit. The operator decision names `capacity_tons_month` only.
- `facility.capacity.available_lbs_month` in the pack's feature catalog stays in pounds.
- `docs/GRAPH-architecture.md` shows an illustrative `capacity` property in kg/month. It is not
  this property and is left as written.

## Operator actions

- The in-repo pack is design material. The served pack is the one an operator publishes
  (`docs/runbooks/domain-pack-publish.md`); it carries this declaration once republished.
- Capacities EIE wrote to a graph before its cartridge changed are in metric tonnes. Count them,
  read-only, before deciding whether to reconcile:

  ```cypher
  MATCH (f:Facility)
  WHERE f.capacity_tons_month IS NOT NULL AND f.capacity_tons_month_provenance = 'enriched'
  RETURN f._tenant AS tenant, count(f) AS enriched_capacity_values
  ```

  A metric value read as short tons understates the capacity by about 9.3 % (2000 / 2204.62262185).
