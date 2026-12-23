# ADR-115: a pack's tier table can limit the distance to a candidate

**Status:** Accepted
**Date:** 2026-12-23
**Decision owner:** operator (approved design decisions V1, V2, V8, V9 and V12 on 2026-12-23)

## Context

`geodecay` ranks a nearer candidate higher and excludes nobody. A pack could not say that the
distance worth covering depends on a value of the request, such as the weight of a load. The design
was accepted on 2026-12-01 in
[viability-rule-2026-11-30.md](../campaigns/last-mile-11-30-26/viability-rule-2026-11-30.md) and
its response vocabulary was frozen the same day. No code existed.

## Decision

1. A pack may declare `parametergroups`. A group is a table of tiers (a key, a limit and an optional
   plateau), the bounds a caller may move within, the request field holding the key, and the request
   fields holding the origin. Every number and every member name is the pack's.
2. Between two tiers the limit and the plateau are interpolated on the key. Below the first tier and
   above the last one, that tier applies. The limit may not decrease as the key rises.
3. A request may send its own tiers under the group's name. Any caller may, within the pack's bounds.
   A value outside them is clamped and reported. A table that is invalid is refused as a whole, the
   pack's table is used, and the reason is reported. The match always runs.
4. A new gate type, `georadius`, excludes a candidate farther from the origin than the limit. It
   follows `nullbehavior` for a candidate without coordinates, `pass` by default.
5. A `geodecay` dimension that names a group scores 1 up to the plateau, then falls linearly to 0 at
   the limit. Without a limit it scores as before.
6. The response reports each group under `parameter_groups.<name>`.
7. A pack is refused when a group's own table breaks these rules, when no georadius gate enforces a
   group in a direction it covers, or when a gate or dimension names a group it cannot use.

## What the design left open

- **A candidate without coordinates.** The design covers a missing key value only. Such a candidate
  is kept, because dropping it would hide a match nobody measured. It scores 0 on distance. The
  report counts how many of the returned candidates that is.
- **A request without coordinates.** No limit can be applied, so the report is `refused` with reason
  `origin_absent`.
- **A request without a key value.** The design applies no limit. The report is `refused` with reason
  `load_weight_absent`, beside the frozen `load_weight_absent: true`. So `applied`, `defaulted` and
  `clamped` always mean that a limit was enforced.

Both reasons are additions to the frozen list. That list already tells a consumer to treat an unknown
reason as `refused`.

## Flag

`match_parameter_groups_enabled`, off by default. Off, a group and its georadius gates are not in
force: the Cypher, its parameters and the response are those of the same pack without them.

## Consequences

- The published DomainSpec schema is 2.2.0, a minor version: every spec that validated still
  validates.
- There are 11 gate types.
- The key field is not a `queryschema` field, because a declared field is bound on every match,
  flag or no flag. The group names it instead, and prohibited factors are checked against it.
- Net-back scoring (design step B) is not part of this decision.
