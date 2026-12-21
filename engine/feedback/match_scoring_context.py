"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [feedback]
tags: [feedback, outcomes, scoring-context, packet-store]
owner: engine-team
status: active
--- /L9_META ---

engine/feedback/match_scoring_context.py
The scoring context CEG itself served for one candidate of one match.

An outcome names a match (``match_id`` = the ``query_id`` the engine returned)
and a candidate, and carries no scores. ``scoring_context_for_candidate`` reads
them from CEG's own audited response to that match
(``PacketStore.get_match_response``), so what an outcome is attributed to is
what the engine served, not what a caller says it served.

``contradicts_outcome`` and ``fingerprint_with_context`` are how the outcome
writer applies one (``engine/handlers.py`` ``_recorded_scoring_context``,
flag ``outcome_fingerprint_from_recorded_match_enabled``): a context that
disagrees with what the outcome itself states is not used, and one that is
used replaces the caller's scores with the recorded ones.

Pure: no I/O, no settings, no domain spec. The caller supplies the id
property (or properties) that identify a candidate node, resolved the way the
outcome writer resolves them. Every unusable record yields ``None``: a
candidate that was not recommended in that match has no scoring context, and a
record that cannot be read exactly is not guessed at.
"""

from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from collections.abc import Sequence

    from engine.packet.packet_store import RecordedMatch

# The shapes handle_match writes into a response's ``evaluation`` block. The one
# definition: engine/handlers.py compiles its ``_EVALUATION_ID_PATTERN`` /
# ``_SPEC_DIGEST_PATTERN`` (OUTCOME-BIND) from these.
EVALUATION_ID_PATTERN = r"^e_[0-9a-f]{64}$"
SPEC_DIGEST_PATTERN = r"^sha256:[0-9a-f]{64}$"
_EVALUATION_ID = re.compile(EVALUATION_ID_PATTERN)
_SPEC_DIGEST = re.compile(SPEC_DIGEST_PATTERN)


class MatchScoringContext(BaseModel):
    """What one recorded match says about one recommended candidate.

    ``dimension_weights`` is the effective weight per active dimension, and is
    filled only when the match recorded it: a response without an
    ``evaluation`` block reports the caller's requested weights in
    ``scoring_meta.weights_used``, which are not the coefficients the score
    used. Then it is empty and ``weights_recorded`` is False.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    active_dimensions: list[str]
    dimension_scores: dict[str, float]
    dimension_weights: dict[str, float]
    weights_recorded: bool
    spec_digest: str | None
    evaluation_id: str | None
    candidate_count: int
    candidate_rank: int | None
    match_packet_id: str


class _UnusableRecordError(ValueError):
    """The recorded body cannot be read exactly, so no context is taken from it."""


def _finite_number(value: Any) -> float | None:
    """A finite int or float as a float; a bool, a string, None or NaN/inf is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _finite_map(value: Any, what: str) -> dict[str, float]:
    """A ``{name: finite number}`` map; raises when any key or value is anything else.

    The rule of the outcome writer's ``fingerprint.dimension_scores`` check
    (engine/handlers.py ``_outcome_feedback_fields``): one bad entry refuses
    the whole map, because a map with holes would be stored as if complete.
    """
    if not isinstance(value, dict):
        msg = f"{what} is not a map"
        raise _UnusableRecordError(msg)
    numbers: dict[str, float] = {}
    for name, raw in value.items():
        number = _finite_number(raw)
        if not isinstance(name, str) or number is None:
            msg = f"{what} holds an entry that is not a finite number"
            raise _UnusableRecordError(msg)
        numbers[name] = number
    return numbers


def _same_id(stored: Any, candidate_id: Any) -> bool:
    """Whether a stored id property equals ``candidate_id`` the way Cypher's ``=`` decides it.

    The outcome writer finds the candidate with ``c.<id property> = $candidate_id``:
    strings equal strings, numbers equal numbers, and a string never equals a
    number. A bool is neither here, so ``True`` is not the id ``1``.
    """
    if isinstance(stored, bool) or isinstance(candidate_id, bool):
        return False
    if isinstance(stored, str) and isinstance(candidate_id, str):
        return stored == candidate_id
    if isinstance(stored, (int, float)) and isinstance(candidate_id, (int, float)):
        return stored == candidate_id
    return False


def _is_candidate(row: dict[str, Any], candidate_id: Any, id_properties: Sequence[str]) -> bool:
    node = row.get("candidate")
    if not isinstance(node, dict):
        return False
    return any(_same_id(node.get(name), candidate_id) for name in id_properties)


def _is_recommended(row: dict[str, Any]) -> bool:
    """A row the match ranked: it has a finite score and is not marked ineligible or abstained.

    A gate-excluded row (reported for diagnosis, ``eligible`` false, no score)
    and a row withheld for insufficient evidence (``abstained``) were returned
    but not recommended.
    """
    if row.get("eligible") is False or row.get("abstained"):
        return False
    return _finite_number(row.get("score")) is not None


def _evaluation(data: dict[str, Any]) -> tuple[str, str] | None:
    """``(evaluation_id, spec_digest)`` of the body; None without a block; raises for a malformed one."""
    block = data.get("evaluation")
    if block is None:
        return None
    evaluation_id = block.get("evaluation_id") if isinstance(block, dict) else None
    spec_digest = block.get("spec_digest") if isinstance(block, dict) else None
    if (
        not isinstance(evaluation_id, str)
        or not isinstance(spec_digest, str)
        or _EVALUATION_ID.fullmatch(evaluation_id) is None
        or _SPEC_DIGEST.fullmatch(spec_digest) is None
    ):
        msg = "evaluation block is not an (evaluation_id, spec_digest) pair"
        raise _UnusableRecordError(msg)
    return evaluation_id, spec_digest


def _context(recorded: RecordedMatch, candidate_id: Any, id_properties: Sequence[str]) -> MatchScoringContext | None:
    data = recorded.data
    rows = data.get("candidates")
    scoring_meta = data.get("scoring_meta")
    if not isinstance(rows, list) or not isinstance(scoring_meta, dict):
        msg = "body has no candidates list or no scoring_meta map"
        raise _UnusableRecordError(msg)

    served = [row for row in rows if isinstance(row, dict)]
    matches = [row for row in served if _is_candidate(row, candidate_id, id_properties)]
    if len(matches) != 1 or not _is_recommended(matches[0]):
        return None
    row = matches[0]
    recommended = [item for item in served if _is_recommended(item)]
    rank = next(index for index, item in enumerate(recommended, start=1) if item is row)

    raw_scores = row.get("dimension_scores")
    dimension_scores = {} if raw_scores is None else _finite_map(raw_scores, "dimension_scores")

    # Effective weights were recorded only with the evaluation block (see MatchScoringContext).
    evaluation = _evaluation(data)
    dimension_weights = {} if evaluation is None else _finite_map(scoring_meta.get("weights_used"), "weights_used")

    total = data.get("total_candidates")
    candidate_count = len(recommended)
    if isinstance(total, int) and not isinstance(total, bool) and total >= candidate_count:
        candidate_count = total
    return MatchScoringContext(
        active_dimensions=sorted(dimension_scores or dimension_weights),
        dimension_scores=dimension_scores,
        dimension_weights=dimension_weights,
        weights_recorded=evaluation is not None,
        spec_digest=None if evaluation is None else evaluation[1],
        evaluation_id=None if evaluation is None else evaluation[0],
        candidate_count=candidate_count,
        candidate_rank=rank,
        match_packet_id=recorded.packet_id,
    )


def scoring_context_for_candidate(
    recorded: RecordedMatch,
    candidate_id: Any,
    *,
    id_properties: Sequence[str],
) -> MatchScoringContext | None:
    """The scoring context the recorded match holds for ``candidate_id``, or None.

    ``id_properties`` are the node properties that identify a candidate of the
    recorded match direction (``engine/handlers.py`` ``_candidate_id_property``
    per candidate label; ``entity_id`` with ``spec_declared_candidate_id`` off).
    A served row exposes them inside its ``candidate`` map.

    None when the body is not a match body, when no recommended row or more
    than one row is that candidate, when a recorded score or weight is not a
    finite number, or when the ``evaluation`` block is present but malformed.

    ``candidate_rank`` is the 1-based position among the recommended rows, in
    served order. ``candidate_count`` is the body's ``total_candidates`` when it
    is a usable count, otherwise the number of recommended rows.
    """
    names = [name for name in id_properties if isinstance(name, str) and name]
    if not names:
        return None
    try:
        return _context(recorded, candidate_id, names)
    except _UnusableRecordError:
        return None


# Where an outcome node's scoring context came from (node property
# ``scoring_context_source``), and the reply word for each.
SOURCE_RECORDED_MATCH = "ceg_recorded_match"
SOURCE_CALLER = "caller"
SOURCE_NONE = "none"
REPLY_BY_SOURCE = {SOURCE_RECORDED_MATCH: "recorded", SOURCE_CALLER: "caller", SOURCE_NONE: "none"}


def contradicts_outcome(
    context: MatchScoringContext,
    *,
    recorded_direction: Any,
    claimed_direction: Any,
    claimed_spec_digest: Any,
    claimed_evaluation_id: Any,
) -> str | None:
    """Why ``context`` must not be attached to an outcome that states these things, or None.

    The outcome may name the evaluation it answers (``spec_digest``,
    ``evaluation_id``) and the direction it was matched in
    (``fingerprint.match_direction``). A stated value that differs from the
    recorded match's is a contradiction: scoring context from one spec revision,
    evaluation or direction is never mixed into an outcome that names another.
    A value the outcome does not state, or the record does not hold, decides
    nothing.
    """
    if (
        isinstance(claimed_spec_digest, str)
        and context.spec_digest is not None
        and claimed_spec_digest != context.spec_digest
    ):
        return "spec_digest_mismatch"
    if (
        isinstance(claimed_evaluation_id, str)
        and context.evaluation_id is not None
        and claimed_evaluation_id != context.evaluation_id
    ):
        return "evaluation_id_mismatch"
    if claimed_direction is not None and claimed_direction != recorded_direction:
        return "match_direction_mismatch"
    return None


def fingerprint_with_context(fingerprint: dict[str, Any], context: MatchScoringContext) -> dict[str, Any]:
    """The caller's fingerprint with CEG's own record in place of its scoring claims.

    The record is authoritative for ``dimension_scores``, ``active_dimensions``
    and ``candidate_count``: they replace whatever the caller sent. A record
    without per-dimension scores removes the caller's, because the match served
    none. ``dimension_weights`` is replaced only when the match recorded the
    effective weights; otherwise the caller's value, normally absent, stays.
    Every other key (``gates_passed``, ``match_direction``, ``was_selected``)
    is the caller's, unchanged. The input is not modified.
    """
    merged = dict(fingerprint)
    merged["active_dimensions"] = list(context.active_dimensions)
    merged["candidate_count"] = context.candidate_count
    if context.dimension_scores:
        merged["dimension_scores"] = dict(context.dimension_scores)
    else:
        merged.pop("dimension_scores", None)
    if context.weights_recorded:
        merged["dimension_weights"] = dict(context.dimension_weights)
    return merged
