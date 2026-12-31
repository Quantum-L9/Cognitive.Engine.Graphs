"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [utils]
tags: [fact-status, currentness, withdrawal, cypher, match]
owner: engine-team
status: active
--- /L9_META ---

FACT-STATUS: what a match says about the evidence behind the facts its gate read
(``match_fact_status_enabled`` and a pack's ``factstatus`` block; FEATURE_GATES "Fact status").

A fact is every edge of a traversal gate's type from the candidate to one target. Its status is read
from those edges and from the newest observation the pack names, and decides nothing:

* ``confirmed``: a live edge is stated by that newest observation;
* ``unconfirmed``: a live edge exists and that observation does not state it, which does not say it ended;
* ``retired``: every edge is withdrawn (relationship-evidence withdrawal, contract v1).

A fact may rest on a second edge, the one to the node that names the observation. Both are read, and the fact has
the weaker status of the two, so a change of one before the other never shows a state the source did not state.

This module only builds Cypher and shapes rows. Labels, types and properties pass ``sanitize_label``;
every value is a parameter its caller binds.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from engine.utils.security import sanitize_label
from engine.utils.withdrawn_edges import live_edge

CONFIRMED, UNCONFIRMED, RETIRED = "confirmed", "unconfirmed", "retired"
_BY_LEVEL = {2: CONFIRMED, 1: UNCONFIRMED, 0: RETIRED}
OBSERVER = "{observer}"
RAW_KEY = "fact_status_raw"
STATUS_KEY = "fact_status"
RETIRED_KEY = "retired_candidates"
GAPS_KEY = "fact_status_gaps"
RESERVED_PARAMETERS = frozenset({"fs_head", "fs_tail", "fs_cap"})


@dataclass(frozen=True)
class FactPlan:
    """One direction's fact: the gate's edge and target, and where its newest observation is named."""

    candidate_label: str
    candidate_id: str
    edge_type: str
    target_label: str
    target_id: str
    # The gate's own predicate over ``t``, its operand already bound; "" when it filters nothing.
    target_filter: str
    observer_property: str
    # (edge type, label, id property) from the candidate to the node that names the observation; None: the
    # candidate names it. The fact then rests on this edge too: it is no better than the weaker of the two.
    observer_edge: tuple[str, str, str] | None
    # The text before and after the observation in an ``evidence_ref``.
    prefix_head: str
    prefix_tail: str
    # Most facts and rows reported.
    limit: int
    # Whether the gate skips withdrawn edges, so that no ranked row is a retired one.
    live_only: bool = False

    @property
    def parameters(self) -> dict[str, Any]:
        """The values both statements bind, under names a pack may not use (``RESERVED_PARAMETERS``)."""
        # One more than the limit, so a cut is seen and stated.
        return {"fs_head": self.prefix_head, "fs_tail": self.prefix_tail, "fs_cap": self.limit + 1}


_BEST_FIRST = (
    "ORDER BY fs_level DESC, coalesce({0}._withdrawn_version, {0}.evidence_version, -1) DESC, {0}.evidence_ref"
)
_CITED = (
    "level: fs_level, evidence_ref: {0}.evidence_ref, version: {0}._withdrawn_version, "
    "reason: {0}._withdrawn_reason, at: {0}._withdrawn_at"
)


def _level(edge: str) -> str:
    return (
        f"CASE WHEN coalesce({edge}._withdrawn, false) THEN 0 "
        f"WHEN coalesce(left({edge}.evidence_ref, size(fs_prefix)) = fs_prefix, false) THEN 2 ELSE 1 END AS fs_level"
    )


def _fact_pattern(plan: FactPlan, candidate: str) -> str:
    edge_type, label = sanitize_label(plan.edge_type), sanitize_label(plan.target_label)
    return f"({candidate})-[rel:{edge_type}]->(t:{label})"


def _observer_pattern(edge: tuple[str, str, str]) -> str:
    edge_type, label = sanitize_label(edge[0]), sanitize_label(edge[1])
    return f"(candidate)-[hop:{edge_type}]->(fs_o:{label})"


def facts_expression(plan: FactPlan) -> str:
    """The candidate's facts, best status first, one map per target; at most ``cap`` of them.

    Each fact cites its best edge: the live one the newest observation states, else the newest live one, else the one
    withdrawn last. With an observer edge, the best one of those comes beside it under ``hop``.
    """
    observed = sanitize_label(plan.observer_property)
    prefix = f"$fs_head + {{0}}.{observed} + $fs_tail AS fs_prefix"
    if plan.observer_edge is None:
        observer = f"WITH {prefix.format('candidate')}, null AS fs_hop "
        joint = "fs_fact.level"
    else:
        identity = sanitize_label(plan.observer_edge[2])
        observer = (
            f"MATCH {_observer_pattern(plan.observer_edge)} WITH hop, fs_o, {prefix.format('fs_o')} "
            f"WITH hop, fs_o, fs_prefix, {_level('hop')} {_BEST_FIRST.format('hop')} LIMIT 1 "
            f"WITH fs_prefix, {{{_CITED.format('hop')}, id: toString(fs_o.{identity})}} AS fs_hop "
        )
        joint = "CASE WHEN fs_fact.hop.level < fs_fact.level THEN fs_fact.hop.level ELSE fs_fact.level END"
    where = f" WHERE {plan.target_filter}" if plan.target_filter else ""
    return (
        f"COLLECT {{ {observer}MATCH {_fact_pattern(plan, 'candidate')}{where} "
        f"WITH t, rel, fs_hop, {_level('rel')} {_BEST_FIRST.format('rel')} "
        f"WITH t, fs_hop, head(collect({{{_CITED.format('rel')}}})) AS fs_best "
        f"RETURN fs_best {{.*, id: toString(t.{sanitize_label(plan.target_id)}), hop: fs_hop}} AS fs_fact "
        f"ORDER BY {joint} DESC, fs_fact.id LIMIT $fs_cap }}"
    )


def edge_level(plan: FactPlan, number: int) -> str:
    """The level of the fact that the stored edge ``r`` is part of, null when ``r`` is no edge of ``plan``.

    For readers that return edges and not candidates. It is the status ``facts_expression`` gives the same fact: the best
    evidence of each edge, and the weaker of the two edges where the fact rests on two. The observer edge itself stands
    for all of the candidate's facts, so it has the best one's. ``number`` keeps the prefix parameters of several plans
    apart (``edge_parameters``). Expects ``r``, ``candidate`` (its start) and ``fs_end`` (its end).
    """
    observed = sanitize_label(plan.observer_property)
    prefix = f"$fs_head_{number} + {{0}}.{observed} + $fs_tail_{number} AS fs_prefix"
    start, end = f"candidate:{sanitize_label(plan.candidate_label)}", f"fs_end:{sanitize_label(plan.target_label)}"
    best = "ORDER BY fs_level DESC LIMIT 1"
    fact = f"MATCH {_fact_pattern(plan, 'candidate')}"
    is_fact = f"WHEN r:{sanitize_label(plan.edge_type)} AND {start} AND {end} THEN "
    if plan.observer_edge is None:
        read = f"WITH {prefix.format('candidate')} {fact} WHERE t = fs_end WITH {_level('rel')} RETURN fs_level {best}"
        return f"CASE {is_fact}head(COLLECT {{ {read} }}) END"
    observer = (
        f"MATCH {_observer_pattern(plan.observer_edge)}{{0}} WITH hop, fs_o, {prefix.format('fs_o')} "
        f"WITH hop, fs_o, fs_prefix, {_level('hop')} {_BEST_FIRST.format('hop')} LIMIT 1 "
        f"WITH fs_prefix, fs_level AS fs_hop {fact}{{1}} WITH fs_hop, {_level('rel')} "
        f"WITH CASE WHEN fs_hop < fs_level THEN fs_hop ELSE fs_level END AS fs_level RETURN fs_level {best}"
    )
    hop_type, hop_label = sanitize_label(plan.observer_edge[0]), sanitize_label(plan.observer_edge[1])
    is_hop = f"WHEN r:{hop_type} AND {start} AND fs_end:{hop_label} THEN "
    return (
        f"CASE {is_fact}head(COLLECT {{ {observer.format('', ' WHERE t = fs_end')} }}) "
        f"{is_hop}head(COLLECT {{ {observer.format(' WHERE fs_o = fs_end', '')} }}) END"
    )


def edge_parameters(plans: list[FactPlan]) -> dict[str, str]:
    """The prefix parameters ``edge_level`` reads, for every plan under its own number."""
    heads = {f"fs_head_{number}": plan.prefix_head for number, plan in enumerate(plans)}
    return heads | {f"fs_tail_{number}": plan.prefix_tail for number, plan in enumerate(plans)}


def status_of(level: int | None) -> str | None:
    """The contract's word for a level; None when it is not known."""
    return None if level is None else _BY_LEVEL[level]


def retired_query(plan: FactPlan) -> str:
    """Candidates that hold facts the gate asks for, every one of them retired, in id order; at most ``cap``."""
    identity = sanitize_label(plan.candidate_id)
    candidate = f"candidate:{sanitize_label(plan.candidate_label)}"
    where = f"WHERE {plan.target_filter} " if plan.target_filter else ""
    ended = "fs_live = 0"
    if plan.observer_edge is not None:
        live = live_edge("hop")
        ended += f" OR NOT EXISTS {{ {_observer_pattern(plan.observer_edge)} WHERE {live} }}"
    return (
        f"MATCH {_fact_pattern(plan, candidate)} {where}"
        "WITH candidate, max(CASE WHEN coalesce(rel._withdrawn, false) THEN 0 ELSE 1 END) AS fs_live "
        f"WHERE {ended} WITH candidate ORDER BY candidate.{identity} ASC LIMIT $fs_cap "
        f"RETURN candidate.{identity} AS candidate_id, {facts_expression(plan)} AS {RAW_KEY} ORDER BY candidate_id ASC"
    )


def ended_query(plan: FactPlan) -> str:
    """The ids that ``retired_query`` would list, read before the ranking; at most ``cap``, in the same order."""
    candidate = f"candidate:{sanitize_label(plan.candidate_label)}"
    asked = f"{plan.target_filter} AND " if plan.target_filter else ""
    where = f" WHERE {plan.target_filter}" if plan.target_filter else ""
    pattern = _fact_pattern(plan, "candidate")
    ended = f"NOT EXISTS {{ {pattern} WHERE {asked}{live_edge('rel')} }}"
    if plan.observer_edge is not None:
        hop = _observer_pattern(plan.observer_edge)
        ended += f" OR NOT EXISTS {{ {hop} WHERE {live_edge('hop')} }}"
    return (
        f"MATCH {_fact_pattern(plan, candidate)}{where} WITH DISTINCT candidate WHERE {ended} "
        f"RETURN candidate.{sanitize_label(plan.candidate_id)} AS candidate_id ORDER BY candidate_id ASC LIMIT $fs_cap"
    )


def fact_status(facts: Any, plan: FactPlan) -> dict[str, Any] | None:
    """The row's ``fact_status``; None when no fact was read, which means the status is not known."""
    if not isinstance(facts, list) or not facts:
        return None
    entries: list[dict[str, Any]] = []
    for fact in facts:
        hop = fact.get("hop")
        sides = [(plan.edge_type, plan.target_label, fact)]
        if hop is not None and plan.observer_edge is not None:
            sides.insert(0, (plan.observer_edge[0], plan.observer_edge[1], hop))
        # Both edges come from one statement, so both report its one status: the weaker of the two.
        level = min(side["level"] for _, _, side in sides)
        gone = max((s for _, _, s in sides if s["level"] == 0), key=lambda s: s["version"] or -1, default=None)
        for edge_type, label, side in sides:
            entry = {"type": edge_type, "object": {"label": label, "id": side["id"]}, "status": _BY_LEVEL[level]}
            entry["evidence_ref"] = side["evidence_ref"]
            if gone is not None:
                entry["withdrawn"] = {key: gone[key] for key in ("version", "reason", "at")}
            entries.append(entry)
    # Facts arrive best first, so a cut never changes the row's own status.
    return {"status": entries[0]["status"], "facts": entries[: plan.limit], "truncated": len(entries) > plan.limit}


def _retired_rows(ended: dict[str, dict[str, Any]], plan: FactPlan) -> tuple[list[dict[str, Any]], list[str]]:
    """The retired list's rows, and the ids of those that cite nothing or returned during the read."""
    rows: list[dict[str, Any]] = []
    unread: list[str] = []
    for identity, row in ended.items():
        status = fact_status(row[RAW_KEY], plan)
        if status is None or status["status"] != RETIRED:
            unread.append(identity)
        else:
            rows.append({"candidate": {plan.candidate_id: row["candidate_id"]}, STATUS_KEY: status})
    return rows, unread


def _returned(
    before: list[dict[str, Any]], retired: list[dict[str, Any]], ranked: set[str], plan: FactPlan
) -> list[str]:
    """What was retired before the ranking and is now in neither list: it came back in between."""
    listed = ranked | {str(row["candidate_id"]) for row in retired}
    gone = [identity for row in before[: plan.limit] if (identity := str(row["candidate_id"])) not in listed]
    # The first read was cut and the second was not, so one that came back may be among those cut.
    return gone + ([RETIRED_KEY] if len(before) > plan.limit >= len(retired) else [])


def attach(
    candidates: list[Any],
    retired: list[dict[str, Any]] | None,
    plan: FactPlan,
    before: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Put ``fact_status`` on each ranked row; return the response keys to add and what could not be read.

    ``before`` (``ended_query``) is read ahead of the ranking and ``retired`` after it, None when either failed. A sync
    may land in between, or while the ranking is read. A row that ranked on a live fact and is retired in the same or
    the next read is then named in the gaps and carries no status, and is not listed as retired either: neither read
    is stated as if it held for both. A candidate that came back too late to be ranked is named there too.
    """
    gaps: list[str] = [] if retired is not None else [RETIRED_KEY]
    ended = {str(row["candidate_id"]): row for row in (retired or [])[: plan.limit]}
    ranked: set[str] = set()
    for row in candidates:
        if not isinstance(row, dict):
            continue
        status = fact_status(row.pop(RAW_KEY, None), plan)
        node = row.get("candidate")
        identity = str(node.get(plan.candidate_id)) if isinstance(node, dict) else ""
        ranked.add(identity)
        late = status is not None and status["status"] == RETIRED
        moved = plan.live_only if late else identity in ended
        ended.pop(identity, None)
        if status is None or moved:
            gaps.append(identity)
        else:
            row[STATUS_KEY] = status
    if retired is None:
        return {}, gaps
    rows, unread = _retired_rows(ended, plan)
    gaps += unread + _returned(before or [], retired, ranked, plan)
    return {RETIRED_KEY: {"rows": rows, "truncated": len(retired) > plan.limit}}, gaps
