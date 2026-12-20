"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [feedback]
tags: [feedback, signal-weights, scoring]
owner: engine-team
status: active
--- /L9_META ---

Signal weight calculator for outcome-based weight learning.
Computes dimension weights from historical outcome correlations,
with 95% confidence intervals and dampening toward neutral.

Two definitions of "the dimension's outcomes" exist (FEATURE_GATES §36):

* presence (default): outcomes that recorded any score for the dimension;
* value (``signal_weight_value_lift_enabled``): outcomes whose recorded score
  for the dimension is at or above the median recorded score, compared with
  every outcome that recorded one, and qualified by ``OutcomeFeedback``.
"""

from __future__ import annotations

import logging
import math
import statistics
from typing import Any
from uuid import uuid4

from engine.config.outcome_vocabulary import outcome_node_label
from engine.config.schema import DomainSpec
from engine.config.settings import settings
from engine.graph.driver import GraphDriver
from engine.models.outcomes import decode_outcome_map, encode_outcome_map
from engine.scoring.feedback import OutcomeFeedback, outcome_classes
from engine.utils.security import sanitize_label

logger = logging.getLogger(__name__)

_Z_95 = 1.96

# Value lift reads the same bounded window as admin ``score_feedback``
# (engine/handlers.py): the most recent outcomes, newest first.
OUTCOME_WINDOW_LIMIT = 500

# CEG-462: one transaction per recalculation, so its records,
# and any weights it applies, commit together or not at all. DimensionWeightChange
# is append-only: nothing in the engine updates or deletes it. datetime() uses the
# statement clock, so every record of one recalculation has the same recorded_at.
_CHANGE_RECORD_FIELDS = """
            tenant: $tenant, dimension: row.dimension, recalculation_id: $recalculation_id,
            prior_weight: prior_weight, new_weight: row.weight,
            confidence: row.confidence, ci_width: row.ci_width, lift: row.lift, sample_size: row.sample_size,
            outcome_count: $outcome_count, win_count: $win_count, method: $method"""

_CHANGE_RETURN = """
        RETURN count(c) AS written
        """

# Value lift only (``signal_weight_value_lift_enabled``). A held row (no usable
# evidence: no recorded score, minimums unmet, uniform scores, or the lift and
# OutcomeFeedback's discriminability disagree) keeps the weight read in this
# statement, so the record and, when applied, the weight cannot move; a learned
# weight is never reset to the baseline for want of data. Only a dimension with
# nothing stored takes ``row.weight``, the baseline. The evidence the candidate
# rests on is created with the record (it stays append-only: nothing is SET on
# it); an absent value is an absent property.
_HELD_WEIGHT = "row {.*, weight: CASE WHEN row.hold AND prior_weight IS NOT NULL THEN prior_weight ELSE row.weight END}"
EVIDENCE_PROPERTIES = (
    "evidence_status",
    "evidence_window_size",
    "evidence_sample_size",
    "evidence_success_count",
    "evidence_failure_count",
    "evidence_group_size",
    "evidence_group_success_count",
    "evidence_median",
    "evidence_group_rule",
    "evidence_discriminability",
    "evidence_minimums_met",
    "evidence_conflict",
    "evidence_unqualified_weight",
)
_EVIDENCE_RECORD_FIELDS = "".join(f",\n            {name}: row.evidence.{name}" for name in EVIDENCE_PROPERTIES)

_CANDIDATE_CHANGE_PRIOR = """
        UNWIND $rows AS row
        OPTIONAL MATCH (dw:DimensionWeight {dimension: row.dimension, tenant: $tenant})
        WITH row, head(collect(dw.weight)) AS prior_weight"""

_CHANGE_CREATE = """
        CREATE (c:DimensionWeightChange {"""
_CANDIDATE_CHANGE_STAMP = """,
            applied: false, recorded_at: datetime()"""
_CHANGE_CREATE_END = """
        })"""

# An unapplied recalculation: the prior weight is read, never written, and no
# DimensionWeight node is created.
_CANDIDATE_CHANGE_CYPHER = (
    _CANDIDATE_CHANGE_PRIOR
    + _CHANGE_CREATE
    + _CHANGE_RECORD_FIELDS
    + _CANDIDATE_CHANGE_STAMP
    + _CHANGE_CREATE_END
    + _CHANGE_RETURN
)

_CANDIDATE_CHANGE_EVIDENCE_CYPHER = (
    _CANDIDATE_CHANGE_PRIOR
    + """
        WITH """
    + _HELD_WEIGHT
    + """ AS row, prior_weight"""
    + _CHANGE_CREATE
    + _CHANGE_RECORD_FIELDS
    + _CANDIDATE_CHANGE_STAMP
    + _EVIDENCE_RECORD_FIELDS
    + _CHANGE_CREATE_END
    + _CHANGE_RETURN
)

# An applied recalculation: one write transaction, two statements. The lock must
# be its own statement; inside one, the planner may cache dw.weight before the
# MERGE and record a stale prior (CI run 43130108743). FEATURE_GATES §34.
_APPLIED_LOCK_CYPHER = """
        UNWIND $rows AS row
        MERGE (dw:DimensionWeight {dimension: row.dimension, tenant: $tenant})
        SET dw._weight_lock = true
        REMOVE dw._weight_lock
        RETURN count(dw) AS locked
        """

_APPLIED_CHANGE_PRIOR = """
        UNWIND $rows AS row
        MATCH (dw:DimensionWeight {dimension: row.dimension, tenant: $tenant})
        WITH row, dw, dw.weight AS prior_weight"""

_APPLIED_CHANGE_SET = """
        SET dw.weight = row.weight,
            dw.confidence = row.confidence,
            dw.ci_width = row.ci_width,
            dw.updated_at = datetime(),
            dw += row.dimension_property"""
_APPLIED_CHANGE_STAMP = """,
            applied: true, recorded_at: datetime()"""

_APPLIED_CHANGE_CYPHER = (
    _APPLIED_CHANGE_PRIOR
    + _APPLIED_CHANGE_SET
    + _CHANGE_CREATE
    + _CHANGE_RECORD_FIELDS
    + _APPLIED_CHANGE_STAMP
    + _CHANGE_CREATE_END
    + _CHANGE_RETURN
)

_APPLIED_CHANGE_EVIDENCE_CYPHER = (
    _APPLIED_CHANGE_PRIOR
    + """
        WITH """
    + _HELD_WEIGHT
    + """ AS row, dw, prior_weight"""
    + _APPLIED_CHANGE_SET
    + _CHANGE_CREATE
    + _CHANGE_RECORD_FIELDS
    + _APPLIED_CHANGE_STAMP
    + _EVIDENCE_RECORD_FIELDS
    + _CHANGE_CREATE_END
    + _CHANGE_RETURN
)

# WP5 admission and revert (``learned_weight_admission_enabled``, FEATURE_GATES
# §34; logic in engine/feedback/weight_admission.py). The statements live here
# so this module stays the only writer of DimensionWeightChange. A candidate
# row is only read: an admission or a revert is a NEW applied row carrying the
# candidate's recalculation_id, a ``change_kind`` and who approved it.
ADMISSION_LOCK_CYPHER = _APPLIED_LOCK_CYPHER

# What the lock cannot give by itself, the database enforces. Schema statements,
# so each runs in its own transaction, never with the write, and only when the
# constraint is absent (ADMISSION_CONSTRAINTS_PRESENT_CYPHER).
# * One DimensionWeight per (tenant, dimension): with nothing stored there is no
#   node to lock, and without this two concurrent MERGEs each create one. Under
#   the constraint the second MERGE waits for the first and matches its node.
# * One admission and one revert per candidate and dimension: the second writer
#   of an admission key is refused.
DIMENSION_WEIGHT_IDENTITY_CONSTRAINT = "ceg_dimension_weight_identity"
ADMISSION_CONSTRAINTS: dict[str, str] = {
    DIMENSION_WEIGHT_IDENTITY_CONSTRAINT: (
        "CREATE CONSTRAINT ceg_dimension_weight_identity IF NOT EXISTS "
        "FOR (dw:DimensionWeight) REQUIRE (dw.tenant, dw.dimension) IS UNIQUE"
    ),
    "ceg_weight_admission_key": (
        "CREATE CONSTRAINT ceg_weight_admission_key IF NOT EXISTS "
        "FOR (c:DimensionWeightChange) REQUIRE c.admission_key IS UNIQUE"
    ),
}
ADMISSION_CONSTRAINTS_PRESENT_CYPHER = "SHOW CONSTRAINTS YIELD name WHERE name IN $names RETURN name"
# Asked before the identity constraint is created: the server refuses to create
# it over duplicates, and that refusal would count against the shared breaker.
DUPLICATE_DIMENSION_WEIGHTS_CYPHER = """
        MATCH (dw:DimensionWeight)
        WITH dw.tenant AS tenant, dw.dimension AS dimension, count(*) AS nodes
        WHERE nodes > 1
        RETURN count(*) AS duplicated
        """

# Every record of one recalculation of the tenant: its candidates
# (``change_kind`` absent) and the admissions and reverts made from them.
RECALCULATION_RECORDS_CYPHER = """
        MATCH (rec:DimensionWeightChange {tenant: $tenant, recalculation_id: $recalculation_id})
        RETURN properties(rec) AS record
        """

# The stored weight of each dimension, the newest change applied to it (by any
# recalculation, admission or revert) and the admission history of this
# recalculation. Inside the admission transaction it runs after the lock, so it
# reads committed state.
ADMISSION_STATE_CYPHER = """
        UNWIND $dimensions AS dimension
        OPTIONAL MATCH (dw:DimensionWeight {dimension: dimension, tenant: $tenant})
        WITH dimension, count(dw) AS stored_nodes, collect(dw.weight) AS stored_weights
        OPTIONAL MATCH (applied:DimensionWeightChange {tenant: $tenant, dimension: dimension})
        WHERE applied.applied = true
        WITH dimension, stored_nodes, stored_weights, applied
        ORDER BY applied.recorded_at DESC
        WITH dimension, stored_nodes, stored_weights,
             head(collect(applied {.change_id, .change_kind, .recalculation_id})) AS latest_applied
        OPTIONAL MATCH (prev:DimensionWeightChange {
            tenant: $tenant, recalculation_id: $recalculation_id, dimension: dimension
        })
        WHERE prev.change_kind IS NOT NULL
        RETURN dimension, stored_nodes, stored_weights, latest_applied,
               collect(prev {
                   .change_kind, .change_id, .approver, .prior_weight, .new_weight,
                   .prior_confidence, .prior_ci_width, recorded_at: toString(prev.recorded_at)
               }) AS changes
        """

# The applied write (_APPLIED_CHANGE_CYPHER) with a compare-and-set: a row is
# written only while the stored weight still equals the one the decision was
# made on (``row.expected_weight``; null means nothing stored). The prior
# confidence and interval are recorded so a revert restores what was replaced.
_ADMISSION_CHANGE_PRIOR = """
        UNWIND $rows AS row
        MATCH (dw:DimensionWeight {dimension: row.dimension, tenant: $tenant})
        WITH row, dw, dw.weight AS prior_weight, dw.confidence AS prior_confidence, dw.ci_width AS prior_ci_width
        WHERE (prior_weight IS NULL AND row.expected_weight IS NULL) OR prior_weight = row.expected_weight"""

_ADMISSION_RECORD_FIELDS = """
            tenant: $tenant, dimension: row.dimension, recalculation_id: $recalculation_id,
            prior_weight: prior_weight, new_weight: row.weight,
            confidence: row.confidence, ci_width: row.ci_width, lift: row.lift, sample_size: row.sample_size,
            outcome_count: row.outcome_count, win_count: row.win_count, method: row.method,
            prior_confidence: prior_confidence, prior_ci_width: prior_ci_width,
            change_kind: $change_kind, change_id: $change_id, admission_key: row.admission_key,
            reverts_change_id: row.reverts_change_id, approver: $approver, reason: $reason"""

ADMISSION_CHANGE_CYPHER = (
    _ADMISSION_CHANGE_PRIOR
    + _APPLIED_CHANGE_SET
    + _CHANGE_CREATE
    + _ADMISSION_RECORD_FIELDS
    + _APPLIED_CHANGE_STAMP
    + _CHANGE_CREATE_END
    + """
        RETURN c.dimension AS dimension, prior_weight, c.new_weight AS new_weight
        """
)

# Latest recalculation: the newer of the last applied weight and the last change record.
_LAST_RECALC_WITH_RECORDS = """OPTIONAL MATCH (dw:DimensionWeight {tenant: $tenant})
        WITH max(dw.updated_at) AS last_applied
        OPTIONAL MATCH (c:DimensionWeightChange {tenant: $tenant})
        WITH last_applied, max(c.recorded_at) AS last_recorded
        WITH CASE
            WHEN last_recorded IS NULL THEN last_applied
            WHEN last_applied IS NOT NULL AND last_applied > last_recorded THEN last_applied
            ELSE last_recorded
        END AS last_recalc"""


def dimension_scores_key(dimension_name: str) -> str:
    """The text a stored ``dimension_scores`` value holds for one recorded dimension.

    CEG-FEEDBACK-1 (FEATURE_GATES §36): the outcome writer stores
    ``fingerprint.dimension_scores`` through the RU-005 codec
    (``encode_outcome_map``: sorted-key JSON) because Neo4j cannot hold a map
    property. A dimension name is a sanitized label (``[A-Za-z_][A-Za-z0-9_]*``)
    and every stored score is a finite number, so the quoted key followed by the
    codec's key separator occurs in the stored text exactly when that dimension
    was recorded; a longer name ending in this one is preceded by a name
    character, not a quote. Derived from the codec itself, so a codec change
    moves the key with it.
    """
    safe_dim = sanitize_label(dimension_name)
    encoded = encode_outcome_map({safe_dim: 0})
    return encoded[1 : encoded.rindex("0")]


def _dimension_presence_predicate(dimension_name: str) -> str:
    """WHERE fragment: the outcome recorded a score for this dimension.

    Off (``signal_weight_dimension_scores_enabled``, default): the legacy
    ``o.<dim>_score`` property, which no engine writer sets. On: that property
    or the dimension's key in the stored ``dimension_scores`` text, the shape
    the outcome handler writes.
    """
    # Validated here so this helper is safe on its own, not only via its callers (C-009).
    safe_dim = sanitize_label(dimension_name)
    legacy = f"o.{safe_dim}_score IS NOT NULL"
    if not settings.signal_weight_dimension_scores_enabled:
        return legacy
    return f"({legacy} OR o.dimension_scores CONTAINS $dimension_key)"


def learned_weights_applied() -> bool:
    """Whether a recalculation writes ``DimensionWeight.weight`` (CEG-462).

    Only ``learned_weight_auto_apply_enabled`` (the operator's decision) applies
    a weight. ``learned_weight_change_record_enabled`` decides whether history is
    kept, never whether a weight moves.
    """
    return settings.learned_weight_auto_apply_enabled


async def _apply_recalculation(tx: Any, parameters: dict[str, Any]) -> None:
    """Managed write transaction: lock every target DimensionWeight, then read priors and write."""
    await (await tx.run(_APPLIED_LOCK_CYPHER, parameters)).consume()
    await (await tx.run(_APPLIED_CHANGE_CYPHER, parameters)).consume()


async def _apply_recalculation_with_evidence(tx: Any, parameters: dict[str, Any]) -> None:
    """The same transaction for a value-lift recalculation: held rows keep their weight, evidence is recorded."""
    await (await tx.run(_APPLIED_LOCK_CYPHER, parameters)).consume()
    await (await tx.run(_APPLIED_CHANGE_EVIDENCE_CYPHER, parameters)).consume()


def _recalculation_method(*, value_lift: bool = False) -> str:
    """Name of the calculation that produced a recorded weight, so a record can be reproduced."""
    ci = "agresti_coull" if settings.signal_weight_proportion_ci else "legacy_lift_ci"
    lift = "value_lift" if value_lift else "outcome_lift"
    return f"{lift}/{ci}/v1"


def _finite_score(value: Any) -> float | None:
    """A recorded dimension score as a finite float, by ``OutcomeFeedback``'s admission rule; else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


async def read_recent_outcomes(
    graph_driver: GraphDriver,
    outcome_label: str,
    tenant: str,
    *,
    limit: int = OUTCOME_WINDOW_LIMIT,
    database: str | None = None,
) -> list[dict[str, Any]]:
    """The tenant's bounded outcome window, ``dimension_scores`` decoded.

    The one read behind admin ``score_feedback`` (``engine/handlers.py``) and
    the value-lift recalculation: tenant-scoped, newest first, at most
    ``limit`` records, ``dimension_scores`` projected under
    ``outcome_schema_unified`` and decoded with ``decode_outcome_map``.
    ``database`` is the tenant's own unless the caller names another (the
    handler passes the bound domain's). The bound travels as ``$limit``.
    """
    label = sanitize_label(outcome_label)
    unified_schema = bool(settings.outcome_schema_unified)
    dimension_projection = ", o.dimension_scores AS dimension_scores" if unified_schema else ""
    outcome_cypher = f"""
        MATCH (o:{label})
        WHERE o.tenant = $tenant
        RETURN o.outcome AS outcome, o.candidate_id AS candidate_id,
               o.match_id AS match_id, o.value AS value{dimension_projection}
        ORDER BY o.created_at DESC
        LIMIT $limit
        """
    records = await graph_driver.execute_query(
        outcome_cypher,
        parameters={"tenant": tenant, "limit": int(limit)},
        database=tenant if database is None else database,
    )
    if not unified_schema:
        return [dict(rec) for rec in records]
    return [{**rec, "dimension_scores": decode_outcome_map(rec.get("dimension_scores"))} for rec in records]


def _lift_ci_width(wins: int, n: int, base_win_rate: float) -> float:
    """95% CI width of the dimension win rate, expressed on the lift scale.

    RU-027 / CEG-COR-116: the interval belongs to the proportion
    ``p = wins / n``, not to the lift. It uses the Agresti-Coull form of
    ``1.96 * sqrt(p (1 - p) / n)`` (``z^2 / 2`` pseudo-wins and pseudo-losses),
    so it is non-zero at ``p`` = 0 or 1 and shrinks as ``n`` grows for any lift,
    including lift >= 1; dividing by ``base_win_rate`` maps it onto the lift scale.
    """
    z2 = _Z_95 * _Z_95
    n_adj = n + z2
    p_adj = (wins + z2 / 2.0) / n_adj
    proportion_width = _Z_95 * math.sqrt(p_adj * (1.0 - p_adj) / n_adj)
    return proportion_width / base_win_rate


class SignalWeightCalculator:
    """
    Calculates signal/dimension weights based on outcome correlation.

    For each scoring dimension type, computes:
      w_i = P(positive_outcome | dimension_i group) / P(positive_outcome) x frequency_factor

    The dimension group is the outcomes that recorded the dimension (default),
    or, under ``signal_weight_value_lift_enabled``, the outcomes whose recorded
    score for it is at or above the median, against those that recorded one.

    Stores weights as properties on DimensionWeight configuration nodes in Neo4j.
    """

    def __init__(self, graph_driver: GraphDriver, domain_spec: DomainSpec) -> None:
        self._driver = graph_driver
        self._spec = domain_spec
        self._weight_spec = domain_spec.feedbackloop.signal_weights
        self._db = domain_spec.domain.id

    async def recalculate_weights(self) -> dict[str, float]:
        """
        Query the domain's outcome nodes (feedbackloop.outcome_node_label), compute win rates per dimension config,
        update DimensionWeight nodes in Neo4j.

        Returns mapping of dimension name to computed weight.
        """
        outcome_label = sanitize_label(outcome_node_label(self._spec, "signal weight recalculation"))

        # Step 1: Get total outcome counts
        totals_cypher = f"""
        MATCH (o:{outcome_label})
        WHERE o.tenant = $tenant
        RETURN count(o) AS total,
               sum(CASE WHEN o.outcome = 'success' THEN 1 ELSE 0 END) AS wins
        """
        totals = await self._driver.execute_query(
            totals_cypher,
            parameters={"tenant": self._db},
            database=self._db,
        )

        total_outcomes = totals[0]["total"] if totals else 0
        total_wins = totals[0]["wins"] if totals else 0

        if total_outcomes == 0:
            return self._baseline_weights()

        if settings.signal_weight_value_lift_enabled:
            return await self._recalculate_value_lift(outcome_label, total_outcomes, total_wins)

        base_win_rate = total_wins / total_outcomes if total_outcomes > 0 else 0.0

        # Step 2: For each scoring dimension, compute correlation with wins
        weights: dict[str, float] = {}
        weight_details: dict[str, dict[str, Any]] = {}
        for dim in self._spec.scoring.dimensions:
            detail = await self._compute_dimension_weight(
                dim.name,
                base_win_rate,
                total_outcomes,
                outcome_label,
            )
            weights[dim.name] = detail["weight"]
            weight_details[dim.name] = detail

        # Step 3: Store weights in Neo4j (with confidence metadata)
        await self._store_weights(weight_details, outcome_count=total_outcomes, win_count=total_wins)

        logger.info(
            "Recalculated %d dimension weights for domain=%s",
            len(weights),
            self._db,
        )
        return weights

    async def _compute_dimension_weight(
        self,
        dimension_name: str,
        base_win_rate: float,
        total_outcomes: int,
        outcome_label: str,
    ) -> dict[str, float]:
        """Compute weight for a single dimension based on outcome correlation.

        Returns a dict with keys: weight, confidence, ci_width, lift, sample_size.
        """
        # Validated again here so this helper is safe on its own, not only via its callers (C-009).
        outcome_label = sanitize_label(outcome_label)
        safe_dim = sanitize_label(dimension_name)

        # Outcomes that recorded this dimension (presence, not a high score; the
        # value-based group is _compute_value_lift_weight).
        dim_cypher = f"""
        MATCH (o:{outcome_label})
        WHERE o.tenant = $tenant AND {_dimension_presence_predicate(safe_dim)}
        WITH count(o) AS dim_total,
             sum(CASE WHEN o.outcome = 'success' THEN 1 ELSE 0 END) AS dim_wins
        RETURN dim_total, dim_wins
        """
        dim_parameters: dict[str, Any] = {"tenant": self._db}
        if settings.signal_weight_dimension_scores_enabled:
            dim_parameters["dimension_key"] = dimension_scores_key(safe_dim)
        result = await self._driver.execute_query(
            dim_cypher,
            parameters=dim_parameters,
            database=self._db,
        )

        dim_total = result[0]["dim_total"] if result else 0
        dim_wins = result[0]["dim_wins"] if result else 0

        return self._lift_weight(
            dim_wins=dim_wins,
            dim_total=dim_total,
            base_win_rate=base_win_rate,
            frequency_ratio=dim_total / total_outcomes if total_outcomes > 0 else None,
        )

    def _no_signal(self, sample_size: int) -> dict[str, float]:
        """No evidence for a dimension: the baseline weight with confidence 0.

        Under value lift the row is held, so the stored weight, when there is
        one, replaces this baseline (``_recalculate_value_lift``, ``_HELD_WEIGHT``).
        """
        return {
            "weight": self._weight_spec.baseline_weight,
            "confidence": 0.0,
            "ci_width": 1.0,
            "lift": 1.0,
            "sample_size": sample_size,
        }

    def _lift_weight(
        self,
        *,
        dim_wins: int,
        dim_total: int,
        base_win_rate: float,
        frequency_ratio: float | None,
    ) -> dict[str, float]:
        """Weight from a dimension group's win count: lift, frequency factor, CI, dampening, clamp.

        Shared by both definitions of the dimension group (presence and value),
        so they differ only in which outcomes are counted. ``frequency_ratio``
        is the share of outcomes carrying the dimension (None: no adjustment).
        """
        if dim_total == 0 or math.isclose(base_win_rate, 0.0, abs_tol=1e-9):
            return self._no_signal(dim_total)

        dim_win_rate = dim_wins / dim_total
        lift = dim_win_rate / base_win_rate

        # Frequency adjustment: penalize rare signals
        frequency_factor = 1.0
        if self._weight_spec.frequency_adjustment and frequency_ratio is not None:
            # Sigmoid-like scaling: penalizes dimensions present in <10% of outcomes
            frequency_factor = min(1.0, frequency_ratio * 10.0)

        # Confidence interval calculation (95% CI)
        sample_size = max(dim_total, 1)
        if settings.signal_weight_proportion_ci:
            ci_width = _lift_ci_width(dim_wins, sample_size, base_win_rate)
        else:
            ci_width = 1.96 * math.sqrt(lift * (1.0 - min(lift, 1.0)) / sample_size)
        confidence = 1.0 - min(ci_width, 1.0)

        # Dampening: blend toward 1.0 when confidence is low
        if self._weight_spec.confidence_dampening:
            dampened_weight = 1.0 + (lift - 1.0) * confidence * frequency_factor
        else:
            dampened_weight = lift * frequency_factor

        # Clamp to configured bounds
        clamped = max(
            self._weight_spec.min_weight,
            min(self._weight_spec.max_weight, dampened_weight),
        )

        return {
            "weight": clamped,
            "confidence": round(confidence, 6),
            "ci_width": round(ci_width, 6),
            "lift": round(lift, 6),
            "sample_size": dim_total,
        }

    async def _recalculate_value_lift(
        self, outcome_label: str, total_outcomes: int, total_wins: int
    ) -> dict[str, float]:
        """Value-based recalculation (``signal_weight_value_lift_enabled``, FEATURE_GATES §36).

        One bounded read of recorded outcomes; ``OutcomeFeedback`` qualifies
        every dimension from the same records. Who applies a weight is
        unchanged: ``_store_weights`` records candidates unless auto-apply is on.
        """
        records = await read_recent_outcomes(self._driver, outcome_label, self._db)
        analysis = OutcomeFeedback(records).compute_feedback().get("dimension_analysis", {})

        weight_details: dict[str, dict[str, Any]] = {}
        for dim in self._spec.scoring.dimensions:
            weight_details[dim.name] = self._compute_value_lift_weight(dim.name, records, analysis.get(dim.name))

        held = [name for name, detail in weight_details.items() if detail["hold"]]
        if held:
            # A held dimension (no usable evidence, or a conflict) keeps its stored
            # weight; one that has none stays at the baseline. The writing statement
            # reads the stored weight again, so this value only feeds the return.
            stored = await self._stored_weights()
            for name in held:
                weight_details[name]["weight"] = stored.get(name, self._weight_spec.baseline_weight)

        await self._store_weights(weight_details, outcome_count=total_outcomes, win_count=total_wins)

        logger.info(
            "Recalculated %d dimension weights by value lift for domain=%s window=%d held=%d",
            len(weight_details),
            self._db,
            len(records),
            len(held),
        )
        return {name: detail["weight"] for name, detail in weight_details.items()}

    def _compute_value_lift_weight(
        self,
        dimension_name: str,
        records: list[dict[str, Any]],
        analysis: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Weight for one dimension from the scores recorded for it (value, not presence).

        Scored population: the window's outcomes with a finite recorded score
        for the dimension. Dimension group: those whose score is at or above the
        median of that population (ties at the median are in the group). When
        more than half of the scores tie at the lowest value the median is that
        value and "at or above" would be everyone, so the group is then the
        scores strictly above it (``evidence_group_rule``); a two-valued
        dimension is thereby split the same way whichever value is the commoner.
        The lift compares the group's success rate with the scored population's,
        so outcomes that recorded no score for the dimension are on neither side.

        No signal (``no_recorded_scores``, ``minimums_not_met``,
        ``uniform_scores``): no recorded score, ``OutcomeFeedback``'s minimums
        unmet (fewer than ``MIN_OUTCOMES`` outcomes, or a class below its
        per-class minimum), or every recorded score equal. Conflict
        (``evidence_conflict``): the lift's direction and the sign of
        ``OutcomeFeedback``'s discriminability disagree. All four are held:
        confidence 0 and the stored weight kept (the baseline only when nothing
        is stored), so too little data never resets a learned weight.

        Returns the legacy keys plus ``hold`` and ``evidence`` (the properties
        recorded on the ``DimensionWeightChange``). A held row's ``weight`` is
        filled in by the caller and read again by the writing statement.
        """
        safe_dim = sanitize_label(dimension_name)
        positive_class, negative_class = outcome_classes()

        scored: list[tuple[float, Any]] = []
        for record in records:
            dimension_scores = record.get("dimension_scores")
            if not isinstance(dimension_scores, dict):
                continue
            score = _finite_score(dimension_scores.get(safe_dim))
            if score is not None:
                scored.append((score, record.get("outcome")))

        median = statistics.median([score for score, _ in scored]) if scored else None
        group = [(score, outcome) for score, outcome in scored if median is not None and score >= median]
        group_rule = "at_or_above_median" if scored else None
        if scored and len(group) == len(scored):
            above = [(score, outcome) for score, outcome in scored if median is not None and score > median]
            if above:
                group, group_rule = above, "above_median"
        scored_wins = sum(1 for _, outcome in scored if outcome == positive_class)
        group_wins = sum(1 for _, outcome in group if outcome == positive_class)
        discriminability = analysis.get("discriminability") if analysis else None
        minimums_met = discriminability is not None

        evidence: dict[str, Any] = {
            "evidence_window_size": len(records),
            "evidence_sample_size": len(scored),
            "evidence_success_count": scored_wins,
            "evidence_failure_count": sum(1 for _, outcome in scored if outcome == negative_class),
            "evidence_group_size": len(group),
            "evidence_group_success_count": group_wins,
            "evidence_median": median,
            "evidence_group_rule": group_rule,
            "evidence_discriminability": discriminability,
            "evidence_minimums_met": minimums_met,
            "evidence_conflict": False,
        }

        def _result(detail: dict[str, float], status: str, *, hold: bool = False) -> dict[str, Any]:
            evidence["evidence_status"] = status
            return {**detail, "hold": hold, "evidence": evidence}

        # No usable evidence is not evidence for the baseline: the row is held.
        if not scored:
            return _result(self._no_signal(0), "no_recorded_scores", hold=True)
        if discriminability is None:
            return _result(self._no_signal(len(group)), "minimums_not_met", hold=True)
        if len(group) == len(scored):
            # Still everyone after the tie rule: every recorded score is equal.
            return _result(self._no_signal(len(group)), "uniform_scores", hold=True)

        detail = self._lift_weight(
            dim_wins=group_wins,
            dim_total=len(group),
            base_win_rate=scored_wins / len(scored),
            frequency_ratio=len(scored) / len(records),
        )
        lift = detail["lift"]
        agrees = (
            math.isclose(lift, 1.0, abs_tol=1e-9)
            or (lift > 1.0 and discriminability > 0.0)
            or (lift < 1.0 and discriminability < 0.0)
        )
        if agrees:
            return _result(detail, "value_lift")
        # The two readings of the same records point in different directions:
        # record both, move nothing. The weight is filled in by the caller.
        evidence["evidence_conflict"] = True
        evidence["evidence_unqualified_weight"] = detail["weight"]
        return _result({**detail, "confidence": 0.0}, "evidence_conflict", hold=True)

    async def _stored_weights(self) -> dict[str, float]:
        """The stored ``DimensionWeight.weight`` values that are finite numbers, by dimension."""
        rows = await self._driver.execute_query(
            """
        MATCH (dw:DimensionWeight {tenant: $tenant})
        RETURN dw.dimension AS dimension, dw.weight AS weight
        """,
            parameters={"tenant": self._db},
            database=self._db,
        )
        stored: dict[str, float] = {}
        for row in rows:
            weight = _finite_score(row.get("weight"))
            if weight is not None:
                stored[row["dimension"]] = weight
        return stored

    async def _store_weights(
        self,
        weight_details: dict[str, dict[str, Any]],
        *,
        outcome_count: int = 0,
        win_count: int = 0,
    ) -> None:
        """Store computed weights as DimensionWeight nodes in Neo4j with confidence metadata.

        CEG-462 (FEATURE_GATES §34): with the change record, one transaction per
        recalculation; the weights move only under auto-apply. Without the record,
        auto-apply is the legacy overwrite and otherwise nothing is written.
        """
        apply = learned_weights_applied()
        if not settings.learned_weight_change_record_enabled:
            if apply:
                await self._overwrite_weights(weight_details)
            else:
                logger.warning(
                    "Weight recalculation for domain=%s neither applied nor recorded "
                    "(learned_weight_change_record_enabled and learned_weight_auto_apply_enabled both off)",
                    self._db,
                )
            return
        if not weight_details:
            return
        recalculation_id = str(uuid4())
        # Value lift (signal_weight_value_lift_enabled) is the only producer of evidence.
        with_evidence = any("evidence" in detail for detail in weight_details.values())
        rows: list[dict[str, Any]] = [
            {
                "dimension": dim_name,
                "weight": detail["weight"],
                "confidence": detail["confidence"],
                "ci_width": detail["ci_width"],
                "lift": detail["lift"],
                "sample_size": detail["sample_size"],
                # The legacy per-dimension copy, as a property map: keys travel as data, not Cypher text.
                "dimension_property": {f"{sanitize_label(dim_name)}_weight": detail["weight"]},
            }
            for dim_name, detail in weight_details.items()
        ]
        if with_evidence:
            for row, detail in zip(rows, weight_details.values(), strict=True):
                row["hold"] = bool(detail.get("hold", False))
                # An absent value (no median, no discriminability) is an absent property.
                row["evidence"] = {key: value for key, value in detail.get("evidence", {}).items() if value is not None}
                if row["hold"]:
                    # A held weight is the one read inside the statement; its legacy copy stays as stored.
                    row["dimension_property"] = {}
        parameters: dict[str, Any] = {
            "rows": rows,
            "tenant": self._db,
            "outcome_count": outcome_count,
            "win_count": win_count,
            "recalculation_id": recalculation_id,
            "method": _recalculation_method(value_lift=with_evidence),
        }
        if apply:
            transaction = _apply_recalculation_with_evidence if with_evidence else _apply_recalculation
            await self._driver.execute_write(transaction, parameters, database=self._db)
        else:
            candidate_cypher = _CANDIDATE_CHANGE_EVIDENCE_CYPHER if with_evidence else _CANDIDATE_CHANGE_CYPHER
            await self._driver.execute_query(candidate_cypher, parameters=parameters, database=self._db)
        logger.info(
            "Recorded %d dimension weight changes for domain=%s recalculation_id=%s applied=%s",
            len(rows),
            self._db,
            recalculation_id,
            apply,
        )

    async def _overwrite_weights(self, weight_details: dict[str, dict[str, Any]]) -> None:
        """Legacy write (record off, auto-apply on): overwrite, no history."""
        for dim_name, detail in weight_details.items():
            safe_name = sanitize_label(dim_name)
            cypher = f"""
            MERGE (dw:DimensionWeight {{dimension: $dimension, tenant: $tenant}})
            SET dw.weight = $weight,
                dw.confidence = $confidence,
                dw.ci_width = $ci_width,
                dw.updated_at = datetime(),
                dw.{safe_name}_weight = $weight
            RETURN dw.dimension AS dimension
            """
            await self._driver.execute_query(
                cypher,
                parameters={
                    "dimension": dim_name,
                    "tenant": self._db,
                    "weight": detail["weight"],
                    "confidence": detail["confidence"],
                    "ci_width": detail["ci_width"],
                },
                database=self._db,
            )

    async def should_recalculate(self) -> bool:
        """Check if recalculation threshold met (outcome count since last recalc)."""
        if not settings.learned_weight_change_record_enabled and not learned_weights_applied():
            # CEG-462: the result could be neither applied nor recorded.
            return False
        outcome_label = sanitize_label(outcome_node_label(self._spec, "signal weight recalculation check"))

        # CEG-462: an unapplied recalculation does not move dw.updated_at, so the
        # latest change record also marks a recalculation; without it every
        # outcome past the threshold would recalculate (and record) again.
        last_recalc = (
            _LAST_RECALC_WITH_RECORDS
            if settings.learned_weight_change_record_enabled
            else "OPTIONAL MATCH (dw:DimensionWeight {tenant: $tenant})\n        WITH max(dw.updated_at) AS last_recalc"
        )
        cypher = f"""
        {last_recalc}
        MATCH (o:{outcome_label})
        WHERE o.tenant = $tenant
          AND (last_recalc IS NULL OR o.created_at > last_recalc)
        RETURN count(o) AS new_outcomes
        """
        result = await self._driver.execute_query(
            cypher,
            parameters={"tenant": self._db},
            database=self._db,
        )

        new_outcomes = result[0]["new_outcomes"] if result else 0
        return new_outcomes >= self._weight_spec.min_outcomes_for_recalculation

    async def get_current_weights(self) -> dict[str, float]:
        """Read current DimensionWeight nodes from graph."""
        cypher = """
        MATCH (dw:DimensionWeight {tenant: $tenant})
        RETURN dw.dimension AS dimension, dw.weight AS weight
        """
        results = await self._driver.execute_query(
            cypher,
            parameters={"tenant": self._db},
            database=self._db,
        )

        weights: dict[str, float] = {}
        for record in results:
            # WP5: a reverted first admission leaves the node without a weight; that is nothing stored.
            if record["weight"] is not None:
                weights[record["dimension"]] = record["weight"]

        if not weights:
            return self._baseline_weights()

        return weights

    def _baseline_weights(self) -> dict[str, float]:
        """Return baseline weights for all scoring dimensions."""
        return {dim.name: self._weight_spec.baseline_weight for dim in self._spec.scoring.dimensions}
