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

This module only builds Cypher and shapes rows. Labels, types and properties pass ``sanitize_label``;
every value is a parameter its caller binds.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from engine.utils.security import sanitize_label

CONFIRMED, UNCONFIRMED, RETIRED = "confirmed", "unconfirmed", "retired"
_BY_LEVEL = {2: CONFIRMED, 1: UNCONFIRMED, 0: RETIRED}
OBSERVER = "{observer}"
RAW_KEY = "fact_status_raw"
STATUS_KEY = "fact_status"
RETIRED_KEY = "retired_candidates"
GAPS_KEY = "fact_status_gaps"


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
    # (edge type, label) from the candidate to the node that names the observation; None: the candidate does.
    observer_edge: tuple[str, str] | None
    # ``$`` references of the bound text before and after the observation in an ``evidence_ref``, and of the cap.
    prefix_head: str
    prefix_tail: str
    cap: str


def _observer(plan: FactPlan) -> str:
    prop = sanitize_label(plan.observer_property)
    if plan.observer_edge is None:
        return f"candidate.{prop}"
    edge_type, label = plan.observer_edge
    return f"head([(candidate)-[:{sanitize_label(edge_type)}]->(fs_o:{sanitize_label(label)}) | fs_o.{prop}])"


def _edges(plan: FactPlan) -> str:
    where = f" WHERE {plan.target_filter}" if plan.target_filter else ""
    return f"(candidate)-[rel:{sanitize_label(plan.edge_type)}]->(t:{sanitize_label(plan.target_label)}){where}"


def facts_expression(plan: FactPlan) -> str:
    """The candidate's facts, best status first, one map per target; at most ``cap`` of them.

    Each fact cites its best edge: the live one the newest observation states, else the newest live one,
    else the one withdrawn last.
    """
    prefix = f"{plan.prefix_head} + {_observer(plan)} + {plan.prefix_tail}"
    return (
        f"COLLECT {{ MATCH {_edges(plan)} WITH t, rel, {prefix} AS fs_prefix "
        "WITH t, rel, CASE WHEN coalesce(rel._withdrawn, false) THEN 0 "
        "WHEN coalesce(left(rel.evidence_ref, size(fs_prefix)) = fs_prefix, false) THEN 2 ELSE 1 END AS fs_level "
        "ORDER BY fs_level DESC, coalesce(rel._withdrawn_version, rel.evidence_version, -1) DESC, rel.evidence_ref "
        "WITH t, head(collect({level: fs_level, evidence_ref: rel.evidence_ref, version: rel._withdrawn_version, "
        "reason: rel._withdrawn_reason, at: rel._withdrawn_at})) AS fs_best "
        f"RETURN fs_best {{.*, id: toString(t.{sanitize_label(plan.target_id)})}} AS fs_fact "
        f"ORDER BY fs_fact.level DESC, fs_fact.id LIMIT {plan.cap} }}"
    )


def retired_query(plan: FactPlan) -> str:
    """Candidates that hold facts the gate asks for, every one of them retired, in id order; at most ``cap``."""
    identity = sanitize_label(plan.candidate_id)
    pattern, _, _ = _edges(plan).partition(" WHERE ")
    where = f"WHERE {plan.target_filter} " if plan.target_filter else ""
    label = sanitize_label(plan.candidate_label)
    return (
        f"MATCH {pattern.replace('(candidate)', f'(candidate:{label})', 1)} {where}"
        "WITH candidate, max(CASE WHEN coalesce(rel._withdrawn, false) THEN 0 ELSE 1 END) AS fs_live "
        f"WHERE fs_live = 0 WITH candidate ORDER BY candidate.{identity} ASC LIMIT {plan.cap} "
        f"RETURN candidate.{identity} AS candidate_id, {facts_expression(plan)} AS {RAW_KEY} ORDER BY candidate_id ASC"
    )


def fact_status(facts: Any, target_label: str, limit: int) -> dict[str, Any] | None:
    """The row's ``fact_status``; None when no fact was read, which means the status is not known."""
    if not isinstance(facts, list) or not facts:
        return None
    shown = []
    for fact in facts[:limit]:
        entry: dict[str, Any] = {
            "object": {"label": target_label, "id": fact["id"]},
            "status": _BY_LEVEL[fact["level"]],
            "evidence_ref": fact["evidence_ref"],
        }
        if fact["level"] == 0:
            entry["withdrawn"] = {key: fact[key] for key in ("version", "reason", "at")}
        shown.append(entry)
    # Facts arrive best first, so a cut never changes the row's own status.
    return {"status": shown[0]["status"], "facts": shown, "truncated": len(facts) > limit}


def attach(
    candidates: list[Any], retired: list[dict[str, Any]] | None, plan: FactPlan, *, limit: int
) -> tuple[dict[str, Any], list[str]]:
    """Put ``fact_status`` on each ranked row; return the response keys to add and what could not be read.

    ``retired`` is the second read, None when it failed. A sync may land between the two reads. A row that ranked on a
    live fact and is retired in the second read is then named in the gaps and carries no status, and is not listed as
    retired either: neither read is stated as if it held for both.
    """
    gaps: list[str] = [] if retired is not None else [RETIRED_KEY]
    ended = {str(row["candidate_id"]): row for row in (retired or [])[:limit]}
    for row in candidates:
        if not isinstance(row, dict):
            continue
        status = fact_status(row.pop(RAW_KEY, None), plan.target_label, limit)
        node = row.get("candidate")
        identity = str(node.get(plan.candidate_id)) if isinstance(node, dict) else ""
        moved = ended.pop(identity, None) is not None and (status is None or status["status"] != RETIRED)
        if status is None or moved:
            gaps.append(identity)
        else:
            row[STATUS_KEY] = _typed(status, plan.edge_type)
    if retired is None:
        return {}, gaps
    rows = [
        {
            "candidate": {plan.candidate_id: row["candidate_id"]},
            STATUS_KEY: _typed(fact_status(row[RAW_KEY], plan.target_label, limit), plan.edge_type),
        }
        for row in ended.values()
    ]
    return {RETIRED_KEY: {"rows": rows, "truncated": len(retired) > limit}}, gaps


def _typed(status: dict[str, Any] | None, edge_type: str) -> dict[str, Any] | None:
    if status is not None:
        status["facts"] = [{"type": edge_type, **fact} for fact in status["facts"]]
    return status
