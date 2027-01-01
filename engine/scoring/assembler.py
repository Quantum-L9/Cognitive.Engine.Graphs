"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [config]
tags: [scoring, assembler, cypher]
owner: engine-team
status: active
--- /L9_META ---

Scoring assembler: dimensions -> WITH clause.
Compiles scoring dimensions into Cypher WITH clause with weighted aggregation.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from typing import Any, NamedTuple

from engine.config.schema import (
    ColdStartFallback,
    ComputationType,
    DomainSpec,
    NullStrategy,
    ScoringDimensionSpec,
    dimension_metadata,
    parameter_group,
)
from engine.graph.driver import GraphDriver
from engine.utils.security import cypher_number, sanitize_label
from engine.utils.withdrawn_edges import WITHDRAWN_REL, live_edge, withdrawn_edges_excluded

logger = logging.getLogger(__name__)


class DimensionSource(NamedTuple):
    """The stored source the compiler reads for one scoring dimension (``ScoringAssembler.dimension_source``).

    ``owner`` is ``candidate``, a traversal alias, or ``None`` when the dimension has no source
    variable. ``properties`` are the stored properties read on that owner, primary first; empty
    when no single stored source exists. ``graph_computed`` marks a source whose value is produced
    inside the graph (a traversal alias, a community assignment, an embedding or ensemble score,
    a ``customcypher`` expression): nothing an outside researcher could look up.
    """

    owner: str | None
    properties: tuple[str, ...]
    graph_computed: bool

    @property
    def candidate_properties(self) -> tuple[str, ...]:
        """The stored properties read on the candidate node; none when the source is not on the candidate."""
        return self.properties if self.owner == "candidate" else ()


# Dangerous Cypher keywords that must be blocked in CUSTOMCYPHER expressions
_DANGEROUS_CYPHER_KEYWORDS = (
    "detach",  # must be before "delete" so DETACH DELETE reports detach
    "call",
    "create",
    "merge",
    "delete",
    "remove",
    "set",
    "match",
    "return",
    "with",
    "unwind",
    "foreach",
    "load",
    "using",
    "optional",
    "union",
    "apoc",
    "gds",
    "dbms",
)


def _validate_custom_expression(expression: str, dim_name: str) -> str:
    """
    Validate CUSTOMCYPHER expression for dangerous patterns.
    Raises ValueError if expression contains potentially dangerous Cypher keywords.
    """
    # Check for dangerous keywords as word boundaries
    for keyword in _DANGEROUS_CYPHER_KEYWORDS:
        keyword_re = re.compile(rf"\b{re.escape(keyword)}\b", re.IGNORECASE)
        if keyword_re.search(expression):
            msg = f"Dimension '{dim_name}': CUSTOMCYPHER expression contains forbidden keyword '{keyword}'"
            raise ValueError(msg)

    # Block comment injection
    if "//" in expression or "/*" in expression:
        msg = f"Dimension '{dim_name}': CUSTOMCYPHER expression contains comment syntax"
        raise ValueError(msg)

    # Block shell/template injection patterns
    if "$$" in expression or "${" in expression:
        msg = f"Dimension '{dim_name}': CUSTOMCYPHER expression contains injection pattern"
        raise ValueError(msg)

    return expression


@dataclass
class _CompiledDimensionTerms:
    """Dimension expressions and learned-weight coefficients for one scoring clause."""

    dimension_exprs: list[str]
    weight_entries: list[tuple[float, str]]
    active_dim_names: list[str]
    scored_names: list[str]
    rescalable: dict[int, float]
    learned_multiplier_applied: bool


def _learned_weight_query(dim_names: list[str], domain_id: str) -> tuple[str, dict[str, Any]]:
    """Cypher and parameters for DimensionWeight rows under the tenant-keyed reader flag."""
    from engine.config.settings import settings

    if settings.learned_weights_tenant_keyed:
        cypher = """
        MATCH (dw:DimensionWeight {tenant: $tenant})
        WHERE dw.dimension IN $names
        RETURN dw.dimension AS name, dw.weight AS weight
        """
        return cypher, {"names": dim_names, "tenant": domain_id}
    cypher = """
        MATCH (dw:DimensionWeight)
        WHERE dw.dimension_name IN $names AND dw.domain_id = $domain_id
        RETURN dw.dimension_name AS name, dw.weight AS weight
        """
    return cypher, {"names": dim_names, "domain_id": domain_id}


def _loaded_learned_weights(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Map query rows to dimension -> weight; a learned 0.0 is kept when renormalization is on."""
    from engine.config.settings import settings

    if settings.learned_weight_renormalization:
        # RU-023: a learned 0.0 is a weight (it takes the penalty branch), not absence.
        return {r["name"]: r["weight"] for r in results if r.get("name") and r.get("weight") is not None}
    return {r["name"]: r["weight"] for r in results if r.get("name") and r.get("weight")}


def _pareto_prefilter_metadata(pareto_candidates: list[Any] | None) -> dict[str, Any] | None:
    """Pareto pre-filter metadata, or None when Pareto is off or not applicable."""
    from engine.config.settings import settings

    if not (settings.pareto_enabled and pareto_candidates is not None and len(pareto_candidates) > 1):
        return None
    from engine.scoring.pareto import compute_pareto_front

    front = compute_pareto_front(pareto_candidates)
    logger.info(
        "Pareto pre-filter: %d/%d candidates non-dominated",
        front.front_size,
        len(pareto_candidates),
    )
    return {
        "front_size": front.front_size,
        "total_candidates": len(pareto_candidates),
        "non_dominated_ids": [c.candidate_id for c in front.non_dominated],
        "dimension_names": front.dimension_names,
    }


class ScoringAssembler:
    """Assembles scoring dimensions into Cypher WITH clause."""

    def __init__(
        self,
        domain_spec: DomainSpec,
        graph_driver: GraphDriver | None = None,
    ) -> None:
        self.domain_spec = domain_spec
        self.scoring_spec = domain_spec.scoring
        self._last_active_dims: list[str] = []
        self._last_effective_weights: dict[str, float] = {}
        self._query_params: dict[str, Any] = {}
        self._graph_driver = graph_driver
        self._learned_weights: dict[str, float] | None = None
        self._population_means: dict[str, float] = {}  # S2-01: cached population means
        self._negative_slope: float = 0.02  # S2-02: LeakyReLU alpha

    async def load_learned_weights(self) -> dict[str, float]:
        """Query DimensionWeight nodes from Neo4j for convergence loop.

        Returns a mapping of dimension_name -> learned weight adjustment factor.
        Falls back to empty dict if feedback loop is disabled or no weights exist.

        RU-022 / CEG-COR-030: the writer (``SignalWeightCalculator._store_weights``)
        keys DimensionWeight on ``{dimension, tenant}``. While
        ``settings.learned_weights_tenant_keyed`` is on (default) the reader
        filters on exactly those properties, with ``$tenant`` = the domain id;
        off emits the legacy ``dimension_name`` / ``domain_id`` reader, which
        matches nothing the writer stores.
        """
        from engine.config.settings import settings

        if not self._graph_driver:
            return {}

        fl_spec = self.domain_spec.feedbackloop
        if not fl_spec.enabled or not fl_spec.signal_weights.enabled:
            return {}

        domain_id = self.domain_spec.domain.id
        dim_names = [dim.name for dim in self.scoring_spec.dimensions]
        if not dim_names:
            return {}

        cypher, parameters = _learned_weight_query(dim_names, domain_id)
        results = await self._graph_driver.execute_query(
            cypher=cypher,
            parameters=parameters,
            database=domain_id,
        )
        loaded = _loaded_learned_weights(results)
        if settings.learned_weight_finite_read_enabled:
            self._learned_weights = self._finite_learned_weights(loaded, domain_id)
        else:
            self._learned_weights = loaded
        logger.info(
            "Loaded %d learned dimension weights for domain %s",
            len(self._learned_weights),
            domain_id,
        )
        return self._learned_weights

    @staticmethod
    def _finite_learned_weights(loaded: dict[str, Any], domain_id: str) -> dict[str, float]:
        """D5: keep only finite numeric learned weights; each one ignored is logged with its reason.

        A NaN or infinite DimensionWeight.weight cannot be emitted as a Cypher
        literal (``cypher_number`` refuses it) and has no meaning as a
        multiplier; the dimension then scores with its request / spec weight.
        """
        kept: dict[str, float] = {}
        for name, raw in loaded.items():
            if isinstance(raw, bool) or not isinstance(raw, int | float):
                logger.warning(
                    "Ignoring learned weight for dimension %s in domain %s: not a number (%s)",
                    name,
                    domain_id,
                    type(raw).__name__,
                )
                continue
            if not math.isfinite(raw):
                logger.warning(
                    "Ignoring learned weight for dimension %s in domain %s: non-finite value %r",
                    name,
                    domain_id,
                    raw,
                )
                continue
            kept[name] = float(raw)
        return kept

    def assemble_scoring_clause(
        self,
        match_direction: str,
        weights: dict[str, float],
        pareto_candidates: list[Any] | None = None,
    ) -> tuple[str, dict[str, Any] | None]:
        """Assemble WITH clause for scoring.

        Args:
            match_direction: Direction for dimension filtering.
            weights: Weight overrides keyed by weightkey.
            pareto_candidates: Optional list of ParetoCandidate for pre-filtering.

        Returns:
            Tuple of (cypher_clause, pareto_metadata).
            pareto_metadata is None if Pareto disabled or not applicable,
            otherwise contains front_size, total_candidates, non_dominated_ids.
        """
        from engine.config.settings import settings

        self._query_params = {}
        pareto_metadata = _pareto_prefilter_metadata(pareto_candidates)

        compiled = self._compile_dimension_terms(match_direction, weights)
        weight_entries = compiled.weight_entries
        if settings.learned_weight_renormalization and compiled.learned_multiplier_applied:
            self._renormalize_learned(weight_entries, compiled.rescalable)
        weight_exprs = [f"({cypher_number(w)} * {a})" for w, a in weight_entries]
        # RU-032: the monoculture check reads the coefficients actually emitted.
        coefficients = {name: w for name, (w, _a) in zip(compiled.scored_names, weight_entries, strict=True)}
        effective_weights = {name: coefficients.get(name, 0.0) for name in compiled.active_dim_names}

        self._last_active_dims = list(compiled.active_dim_names)
        self._last_effective_weights = effective_weights
        all_exprs, passthrough = self._projected_columns(compiled.dimension_exprs, compiled.active_dim_names)
        score_expr = self._build_score_expression(weight_exprs)
        if settings.score_clamp_enabled and weight_exprs:
            # D5: the composite is bounded to [0, 1] too. A learned-weight
            # penalty is a negative coefficient, so the weighted sum can fall
            # below 0; it subtracts inside the range and floors at 0.0.
            score_expr = self._clamp_expression(score_expr)

        if all_exprs:
            clause = f"WITH candidate, {all_exprs}\nWITH candidate, {passthrough}, {score_expr} AS score"
        else:
            clause = f"WITH candidate, {score_expr} AS score"

        return clause, pareto_metadata

    def _compile_dimension_terms(
        self,
        match_direction: str,
        weights: dict[str, float],
    ) -> _CompiledDimensionTerms:
        """Compile active dimension expressions and learned-weight coefficients."""
        dimension_exprs: list[str] = []
        weight_entries: list[tuple[float, str]] = []  # (coefficient, alias)
        active_dim_names: list[str] = []
        # RU-023: indices of non-penalised dimensions and their pre-learning weights.
        rescalable: dict[int, float] = {}
        learned_multiplier_applied = False

        learned = self._learned_weights or {}
        sw_spec = self.domain_spec.feedbackloop.signal_weights if learned else None

        scored_names: list[str] = []  # dimensions with a score term, in weight_entries order
        for dim in self.scoring_spec.dimensions:
            role = self._dimension_role(dim, match_direction, weights)
            if role is None:
                continue
            alias = sanitize_label(dim.name)
            dimension_exprs.append(f"{self._clamped_dimension(dim)} AS {alias}")
            active_dim_names.append(dim.name)
            if role == "observed":
                # CEG-R02: a 0-weight dimension an arbitration constraint or Pareto
                # objective names is compiled and projected for it, with no score
                # term and no learned-weight multiplier or penalty.
                continue
            pre_learning = self._request_weight(dim, weights)
            weight, penalised, multiplied = self._learned_coefficient(dim.name, pre_learning, learned, sw_spec)
            learned_multiplier_applied = learned_multiplier_applied or multiplied
            if not penalised:
                rescalable[len(weight_entries)] = pre_learning
            weight_entries.append((weight, alias))
            scored_names.append(dim.name)
        return _CompiledDimensionTerms(
            dimension_exprs=dimension_exprs,
            weight_entries=weight_entries,
            active_dim_names=active_dim_names,
            scored_names=scored_names,
            rescalable=rescalable,
            learned_multiplier_applied=learned_multiplier_applied,
        )

    def _projected_columns(self, dimension_exprs: list[str], active_dim_names: list[str]) -> tuple[str, str]:
        """The first scoring WITH's columns and the names the second WITH passes through.

        CEG-13 (``dimension_knownness_projection_enabled``): each active and
        observed-only dimension also projects ``<dim>__known``, computed here
        while its operands (traversal aliases included) are still in scope.
        Off: the dimension columns alone, byte-identical to before.
        """
        from engine.config.settings import settings

        self._last_known_aliases: dict[str, str] = {}
        exprs, names = list(dimension_exprs), [sanitize_label(n) for n in active_dim_names]
        if settings.dimension_knownness_projection_enabled:
            dims = {d.name: d for d in self.scoring_spec.dimensions}
            taken = {d.name for d in self.scoring_spec.dimensions} | self._RESERVED_COLUMNS
            for index, name in enumerate(active_dim_names):
                known_alias = self._known_alias(name, index, taken)
                taken.add(known_alias)
                exprs.append(f"{self._known_expression(dims[name])} AS {known_alias}")
                names.append(known_alias)
                self._last_known_aliases[name] = known_alias
        return ", ".join(exprs), ", ".join(names)

    # Columns the match query binds beside the dimensions (CEG-13 alias reservation).
    _RESERVED_COLUMNS: frozenset[str] = frozenset(
        {"candidate", "score", "best", "dimension_scores", "absent_sources", "dimension_known"}
    )
    _KNOWN_SUFFIX = "__known"
    _MAX_COLUMN_LEN = 64  # sanitize_label's limit

    @classmethod
    def _known_alias(cls, name: str, index: int, taken: set[str]) -> str:
        """A ``<dim>__known`` column name that is a valid label and binds no other column.

        A dimension already named ``<dim>__known``, or a name too long for the
        suffix, gets the positional ``_known_<index>`` form instead (underscored
        until unique), so a valid pack never compiles a duplicate or an invalid alias.
        """
        alias = f"{name}{cls._KNOWN_SUFFIX}"
        if len(alias) > cls._MAX_COLUMN_LEN or alias in taken:
            alias = f"_known_{index}"
        while alias in taken:
            alias = f"_{alias}"
        return sanitize_label(alias)

    @property
    def last_dimension_known_aliases(self) -> dict[str, str]:
        """``{<dim>: <dim>__known}`` the last clause projected; empty when not projected (CEG-13).

        A clause that re-projects rows after the scoring WITH (an arbitration
        ``WITH``) must pass these columns through for ``dimension_known`` to resolve.
        """
        return dict(getattr(self, "_last_known_aliases", None) or {})

    def dimension_known_projection(self) -> str | None:
        """``{<dim>: <dim>__known, ...}`` for the last assembled clause; ``None`` when not projected (CEG-13)."""
        known = getattr(self, "_last_known_aliases", None) or {}
        if not known:
            return None
        return "{" + ", ".join(f"{sanitize_label(name)}: {alias}" for name, alias in known.items()) + "}"

    # Computations whose resolved source is not a number (CEG-13): present means not null.
    _TEMPORAL_SOURCE: frozenset[ComputationType] = frozenset({ComputationType.TEMPORALPROXIMITY})
    _CATEGORICAL_SOURCE: frozenset[ComputationType] = frozenset(
        {ComputationType.COMMUNITYMATCH, ComputationType.PREFERENCEATTENTION}
    )

    @staticmethod
    def _numeric_known(operand: str) -> str:
        """A numeric operand is known when it is not null and not NaN (a non-number reads as unknown)."""
        return f"({operand} IS NOT NULL AND coalesce(NOT isNaN(toFloatOrNull({operand})), false))"

    def _known_expression(self, dim: ScoringDimensionSpec) -> str:
        """CEG-13: whether the dimension's resolved source is present and valid for its operand type.

        Uses the compiler's resolution (``_source_owner`` / ``_source_property``,
        the geodecay longitude, weightedrate's confidence). Numeric sources must
        be non-null and not NaN; temporal and categorical ones non-null. A
        dimension with no single stored source (customcypher, community_bridge,
        an unknown computation) is known when its compiled value is a number.
        """
        computation: Any = dim.computation
        owner = self._source_owner(dim) if isinstance(computation, ComputationType) else None
        prop = self._source_property(dim) if owner else None
        if not owner or not isinstance(prop, str) or not prop:
            return self._numeric_known(f"({self._compile_dimension(dim)})")
        primary = f"{owner}.{sanitize_label(prop)}"
        if computation in self._TEMPORAL_SOURCE or computation in self._CATEGORICAL_SOURCE:
            parts = [f"({primary} IS NOT NULL)"]
        else:
            parts = [self._numeric_known(primary)]
        secondary: Any = None
        if computation is ComputationType.GEODECAY:
            secondary = self._geodecay_source_longitude(dim)
        elif computation is ComputationType.WEIGHTEDRATE:
            secondary = self._weightedrate_confidence_property(dim)
        if isinstance(secondary, str) and secondary:
            parts.append(self._numeric_known(f"{owner}.{sanitize_label(secondary)}"))
        return " AND ".join(parts)

    @property
    def last_active_dimension_names(self) -> list[str]:
        """Return dimension names from the most recent assemble_scoring_clause call."""
        return list(self._last_active_dims)

    def absent_sources_expr(self) -> str:
        """Cypher list of active dimensions whose stored source is null.

        The clamped score may still be 0.0. That zero is not observed evidence;
        callers project this list beside the numeric map.
        """
        active = set(getattr(self, "_last_active_dims", []) or [])
        cases = [
            case
            for dim in self.scoring_spec.dimensions
            if dim.name in active and (case := self._absent_source_case(dim)) is not None
        ]
        if not cases:
            return "[]"
        inner = ", ".join(cases)
        return f"[x IN [{inner}] WHERE x IS NOT NULL | x]"

    def _absent_source_case(self, dim: ScoringDimensionSpec) -> str | None:
        """One list element: the dimension name when its stored source is null."""
        from engine.config.settings import settings

        if settings.absent_sources_compiler_resolution_enabled:
            return self._absent_source_case_resolved(dim)
        prop = dim.candidateprop
        name = dim.name
        if not isinstance(prop, str) or not prop or not isinstance(name, str):
            return None
        safe = sanitize_label(prop)
        if sanitize_label(name) != name:
            return None
        if dim.computation == ComputationType.GEODECAY:
            from engine.config.settings import settings

            lon = dim.candidateprop_lon if settings.geodecay_declared_longitude and dim.candidateprop_lon else "lon"
            lon_safe = sanitize_label(lon)
            predicate = f"candidate.{safe} IS NULL OR candidate.{lon_safe} IS NULL"
        else:
            predicate = f"candidate.{safe} IS NULL"
        self._query_params["absent_src_" + sanitize_label(name)] = name
        return f"CASE WHEN {predicate} THEN $absent_src_{sanitize_label(name)} ELSE NULL END"

    def _absent_source_case_resolved(self, dim: ScoringDimensionSpec) -> str | None:
        """SCR-07: the absent-source element over the property the compiler reads.

        Same resolution as the null-strategy guard (``_source_missing_predicate``),
        secondary properties included. Only candidate-held sources are reported:
        a traversal alias is out of scope where ``absent_sources`` is projected.
        """
        name = dim.name
        if not isinstance(name, str) or sanitize_label(name) != name:
            return None
        if not isinstance(dim.computation, ComputationType) or self._source_owner(dim) != "candidate":
            return None
        predicate = self._source_missing_predicate(dim, include_confidence=True)
        if predicate is None:
            return None
        # The prefix is a literal: the 64-character label limit applies to the name alone.
        self._query_params["absent_src_" + sanitize_label(name)] = name
        return f"CASE WHEN {predicate} THEN $absent_src_{sanitize_label(name)} ELSE NULL END"

    @staticmethod
    def _renormalize_learned(weight_entries: list[tuple[float, str]], rescalable: dict[int, float]) -> None:
        """RU-023 / CEG-COR-083 (C-22): rescale the non-penalised coefficients in place.

        Learned multipliers redistribute weight among the non-penalised
        dimensions; their sum is rescaled back to its pre-learning value so
        learning never raises the positive weight sum.
        """
        pre_sum = sum(rescalable.values())
        post_sum = sum(weight_entries[i][0] for i in rescalable)
        if post_sum > 0:
            scale = pre_sum / post_sum
            for i in rescalable:
                weight_entries[i] = (weight_entries[i][0] * scale, weight_entries[i][1])

    def _clamped_dimension(self, dim: ScoringDimensionSpec) -> str:
        """The dimension's compiled expression, clamped to [0.0, 1.0] under score_clamp_enabled (W1-02)."""
        from engine.config.settings import settings

        expr = self._compile_dimension(dim)
        return self._clamp_expression(expr) if settings.score_clamp_enabled else expr

    @staticmethod
    def _learned_coefficient(name: str, weight: Any, learned: dict[str, float], sw_spec: Any) -> tuple[Any, bool, bool]:
        """Convergence loop: (coefficient, penalised, multiplier applied) for one dimension.

        A learned weight below ``penalty_threshold`` replaces the coefficient by
        ``-penalty_factor`` ("primitive subtraction", Lippl et al.); otherwise the
        request / spec weight is multiplied by the learned adjustment factor.
        """
        if name not in learned or sw_spec is None:
            return weight, False, False
        learned_w = learned[name]
        if learned_w < sw_spec.penalty_threshold:
            return -abs(sw_spec.penalty_factor), True, False
        return weight * learned_w, False, True

    def _dimension_role(self, dim: ScoringDimensionSpec, match_direction: str, weights: dict[str, float]) -> str | None:
        """How ``dim`` takes part in this direction and request: ``scored``, ``observed`` or ``None`` (excluded).

        Scoped to another direction: excluded. SCR-01 (rule Q1, under
        ``zero_weight_dimension_excluded_enabled``): a 0 pre-learning weight
        (request override, else spec default) removes it from ranking, so
        learning cannot give it a coefficient (penalty or multiplier). CEG-R02:
        it never disables declared decision arbitration, so a 0-weight
        dimension an arbitration constraint or Pareto objective names is
        ``observed``: compiled and projected for the constraint and the front,
        with no score term.
        """
        from engine.config.settings import settings

        if dim.matchdirections and match_direction not in dim.matchdirections:
            return None
        if not (
            settings.zero_weight_dimension_excluded_enabled and self._is_zero_weight(self._request_weight(dim, weights))
        ):
            return "scored"
        return "observed" if dim.name in self._arbitration_read_dimensions() else None

    def _arbitration_read_dimensions(self) -> set[str]:
        """Dimensions an enabled decision_arbitration reads: its constraints and its Pareto objectives (CEG-R02)."""
        arbitration = getattr(self.domain_spec, "decision_arbitration", None)
        if arbitration is None or not getattr(arbitration, "enabled", False):
            return set()
        pareto = getattr(arbitration, "pareto_config", None)
        named = [
            *(getattr(c, "dimension", None) for c in getattr(arbitration, "constraints", None) or []),
            *(getattr(o, "dimension", None) for o in getattr(pareto, "objectives", None) or []),
        ]
        return {name for name in named if isinstance(name, str)}

    @staticmethod
    def _is_zero_weight(weight: Any) -> bool:
        """SCR-01: a numeric (not bool) weight equal to zero."""
        return isinstance(weight, (int, float)) and not isinstance(weight, bool) and not weight

    @staticmethod
    def _request_weight(dim: ScoringDimensionSpec, weights: dict[str, float]) -> Any:
        """The request override for this dimension's weightkey, else the spec default."""
        return weights.get(dim.weightkey, dim.defaultweight)

    def merged_request_weights(self, match_direction: str, weights: dict[str, float]) -> dict[str, Any]:
        """RU-009: per active dimension, the request-merged weight scoring will use.

        Same merge (``_request_weight``) and same direction filter as
        ``assemble_scoring_clause``, before any learned-weight adjustment, so the
        match weight-ceiling check validates what the score expression applies.
        Values are returned as supplied: the caller's validator parses them, so a
        non-numeric override surfaces as its ValidationError, not a ValueError here.
        """
        return {
            dim.name: self._request_weight(dim, weights)
            for dim in self.scoring_spec.dimensions
            if not (dim.matchdirections and match_direction not in dim.matchdirections)
        }

    @property
    def last_effective_weights(self) -> dict[str, float]:
        """Weight coefficient per active dimension emitted by the most recent assemble call.

        RU-032: request override or spec default, times any learned adjustment —
        exactly the number written into the score expression.
        """
        return dict(self._last_effective_weights)

    @property
    def last_query_params(self) -> dict[str, Any]:
        """Copy of Cypher parameters collected during the last assemble call."""
        return dict(self._query_params)

    def _compile_dimension(self, dim: ScoringDimensionSpec) -> str:
        """Dispatch to computation-specific compiler.

        Applies HGKR Pass 2 enhancements:
        - S2-01: Null inheritance strategy wrapping
        - S2-20: Cold-start fallback for applicable dimensions
        """
        dispatch = {
            ComputationType.GEODECAY: self._compile_geodecay,
            ComputationType.LOGNORMALIZED: self._compile_lognormalized,
            ComputationType.COMMUNITYMATCH: self._compile_communitymatch,
            ComputationType.INVERSELINEAR: self._compile_inverselinear,
            ComputationType.WEIGHTEDRATE: self._compile_weightedrate,
            ComputationType.PRICEALIGNMENT: self._compile_pricealignment,
            ComputationType.TEMPORALPROXIMITY: self._compile_temporalproximity,
            ComputationType.TRAVERSALALIAS: self._compile_traversalalias,
            ComputationType.KGE: self._compile_kge,
            ComputationType.VARIANTDISCOVERY: self._compile_variantdiscovery,
            ComputationType.ENSEMBLECONFIDENCE: self._compile_ensembleconfidence,
            ComputationType.PREFERENCEATTENTION: self._compile_preference_attention,
            ComputationType.COMMUNITYBRIDGE: self._compile_community_bridge,
        }

        if dim.computation == ComputationType.CANDIDATEPROPERTY:
            base_expr = self._compile_candidateproperty(dim)
        elif dim.computation == ComputationType.CUSTOMCYPHER:
            if not dim.expression:
                raise ValueError(f"Dimension '{dim.name}': customcypher requires 'expression'")
            base_expr = _validate_custom_expression(dim.expression, dim.name)
        else:
            compiler = dispatch.get(dim.computation)
            if compiler is None:
                logger.warning("Unknown computation type: %s", dim.computation)
                return str(dim.defaultwhennull)
            base_expr = compiler(dim)

        # S2-01: Apply null inheritance strategy
        base_expr = self._apply_null_strategy(dim, base_expr)

        # S2-20: Apply cold-start fallback for eligible dimensions
        if getattr(dim, "cold_start_fallback", None) and dim.cold_start_fallback != ColdStartFallback.ZERO:
            base_expr = self._apply_cold_start_fallback(dim, base_expr)

        return base_expr

    def _compile_geodecay(self, dim: ScoringDimensionSpec) -> str:
        """Distance decay between the candidate's and the query's coordinates.

        RU-037 / CEG-COR-011: with ``settings.geodecay_declared_longitude`` on
        (default) the longitude operands are the dimension's declared
        ``candidateprop_lon`` / ``queryprop_lon``; off ignores the declarations.

        Stage 2 follow-up (item 8): with
        ``declared_structural_properties_required_enabled`` on (default) the
        latitude (``candidateprop``) and longitude (``candidateprop_lon``)
        properties are the dimension's declarations, and the query operands
        default to those same declared names; an undeclared one raises
        ``UndeclaredStructuralPropertyError`` (the loader withholds such a pack).
        Off: the former ``lat`` / ``lon`` defaults.
        """
        from engine.config.settings import settings
        from engine.config.structural_vocabulary import declared, required

        k = cypher_number(self._declared_number(dim.decayconstant, 50000.0))
        lat_prop = sanitize_label(
            declared(dim.candidateprop, "latitude", f"scoring {dim.name!r} (geodecay) declares no candidateprop")
        )
        query_lat_param = sanitize_label(dim.queryprop or lat_prop)
        lon_prop = "lon"
        query_lon_param = "lon"
        if settings.geodecay_declared_longitude:
            # getattr: duck-typed dimension doubles predate the fields (cf. soft_match).
            lon_prop = sanitize_label(
                declared(
                    getattr(dim, "candidateprop_lon", None),
                    "longitude",
                    f"scoring {dim.name!r} (geodecay) declares no candidateprop_lon",
                )
            )
            query_lon_default = lon_prop if required() else "lon"
            query_lon_param = sanitize_label(getattr(dim, "queryprop_lon", None) or query_lon_default)
        distance = (
            f"point.distance("
            f"point({{latitude: candidate.{lat_prop}, longitude: candidate.{lon_prop}}}),"
            f" point({{latitude: ${query_lat_param}, longitude: ${query_lon_param}}})"
            f")"
        )
        decay = f"1.0 / (1.0 + {distance} / {k})"
        named = getattr(dim, "parametergroup", None)
        group = parameter_group(self.domain_spec, named) if named and settings.match_parameter_groups_enabled else None
        if group is None:
            return decay
        # ADR-115: 1 up to the plateau, then linear to 0 at the limit. An unknown distance stays null.
        limit = f"${sanitize_label(group.limit_param())}"
        plateau = f"${sanitize_label(group.plateau_param())}"
        return (
            f"CASE WHEN {limit} IS NULL THEN {decay} WHEN {distance} <= {plateau} THEN 1.0 "
            f"WHEN {distance} >= {limit} THEN 0.0 ELSE ({limit} - {distance}) / ({limit} - {plateau}) END"
        )

    @staticmethod
    def _declared_number(value: float | None, default: float) -> float:
        """SCR-09: a declared number, else ``default``; a declared 0 stays 0.

        Off (``scoring_explicit_numeric_defaults_enabled``): the legacy
        ``value or default``, which replaced a declared 0 by the default.
        """
        from engine.config.settings import settings

        if settings.scoring_explicit_numeric_defaults_enabled:
            return value if value is not None else default
        return value or default

    def _compile_lognormalized(self, dim: ScoringDimensionSpec) -> str:
        # SCR-09: log(1 + x) is undefined for x <= -1. Such a value is unknown:
        # the null-strategy guard tests it (_source_unknown_predicate), and under
        # null_strategy `zero` the dimension clamp reads the -Infinity / NaN as 0.0.
        max_val = cypher_number(self._declared_number(dim.maxvalue, 1000.0))
        prop = sanitize_label(dim.candidateprop or "value")
        return f"log(1 + coalesce(candidate.{prop}, 0)) / log(1 + {max_val})"

    def _compile_communitymatch(self, dim: ScoringDimensionSpec) -> str:
        """Community match scoring.

        S2-17: When soft_match=True, uses graduated scoring based on community
        distance rather than binary match/no-match. Falls back to original
        binary logic when soft_match=False.

        Returns bias score if communities match, graduated score otherwise.
        Does not require APOC - uses native Cypher only.

        SI-19 / SI-20: with ``communitymatch_membership_scoring_enabled`` on, a
        community id is a label: only membership equality scores, so
        ``soft_match`` compiles exactly like the binary match (no partial
        credit from the numeric difference of two ids), and an undeclared
        ``bias`` is 1.0 (full credit for a match) instead of a hidden 1.5 the
        score clamp cut to 1.0. A declared ``bias`` (including 0.0) is used
        as declared. Off: legacy.
        """
        from engine.config.settings import settings
        from engine.config.structural_vocabulary import declared, required

        membership = settings.communitymatch_membership_scoring_enabled
        if membership:
            bias = cypher_number(dim.bias if dim.bias is not None else 1.0)
        else:
            bias = cypher_number(dim.bias or 1.5)
        # Stage 2 follow-up (item 8): the community property is the domain's
        # declaration; the query parameter defaults to the same declared name.
        cand_prop = sanitize_label(
            declared(dim.candidateprop, "community", f"scoring {dim.name!r} (communitymatch) declares no candidateprop")
        )
        query_prop = sanitize_label(dim.queryprop or (cand_prop if required() else "community_id"))
        singleton = (
            self._communitymatch_singleton_predicate(cand_prop)
            if settings.communitymatch_singleton_as_unknown_enabled
            else ""
        )

        if getattr(dim, "soft_match", False) and not membership:
            # S2-17: Graduated community scoring — Hierarchical Attention Network pattern.
            # Uses absolute community ID difference as proxy for dendrogram distance.
            # Closer community IDs ≈ closer in hierarchy → higher partial credit.
            return (
                f"CASE "
                f"  WHEN candidate.{cand_prop} IS NULL OR ${query_prop} IS NULL{singleton} THEN 0.5 "
                f"  WHEN candidate.{cand_prop} = ${query_prop} THEN {bias} "
                f"  ELSE toFloat({bias}) / (1.0 + abs(candidate.{cand_prop} - ${query_prop})) "
                f"END"
            )

        return (
            f"CASE "
            f"  WHEN candidate.{cand_prop} IS NULL OR ${query_prop} IS NULL{singleton} THEN 0.5 "
            f"  WHEN candidate.{cand_prop} = ${query_prop} THEN {bias} "
            f"  ELSE 0.2 "
            f"END"
        )

    def _communitymatch_singleton_predicate(self, cand_prop: str) -> str:
        """M2-L8 (``communitymatch_singleton_as_unknown_enabled``): `` OR <one member>``.

        A candidate whose community no other candidate-label node shares is a
        Louvain singleton (an edgeless node after Louvain), so its community
        carries no evidence: it scores like an unknown community (0.5), not a
        mismatch (0.2). Members are counted over the domain's declared candidate
        labels, as one label expression, and only within the candidate's own
        ``_tenant`` (read from the candidate node: the match query carries no tenant
        parameter), so another tenant sharing the id never makes a singleton look
        populated. A candidate without ``_tenant`` counts no peer and keeps the
        legacy branches. No declared candidate label: no predicate.
        """
        labels = sorted({entity.label for entity in self.domain_spec.matchentities.candidate})
        if not labels:
            return ""
        peers = "|".join(sanitize_label(label) for label in labels)
        prop = sanitize_label(cand_prop)
        return (
            " OR COUNT { MATCH (peer:"
            + peers
            + ") WHERE peer."
            + prop
            + " = candidate."
            + prop
            + " AND peer._tenant = candidate._tenant } = 1"
        )

    def _compile_inverselinear(self, dim: ScoringDimensionSpec) -> str:
        min_val = cypher_number(self._declared_number(dim.minvalue, 0.0))
        max_val = cypher_number(self._declared_number(dim.maxvalue, 100.0))
        prop = sanitize_label(dim.candidateprop or "value")
        return f"1.0 - (coalesce(candidate.{prop}, {max_val}) - {min_val}) / ({max_val} - {min_val})"

    def _compile_candidateproperty(self, dim: ScoringDimensionSpec) -> str:
        """C-06 FIX: defaultwhennull emitted as validated numeric literal."""
        default = float(dim.defaultwhennull)
        prop = sanitize_label(dim.candidateprop or "value")
        return f"coalesce(candidate.{prop}, {default})"

    def _compile_weightedrate(self, dim: ScoringDimensionSpec) -> str:
        from engine.config.settings import settings

        rate_prop = sanitize_label(dim.candidateprop or "rate")
        confidence_prop = sanitize_label(self._weightedrate_confidence_property(dim))
        default = float(dim.defaultwhennull)
        if settings.weightedrate_unknown_confidence_enabled:
            # SCR-08 (rule Q3): a missing confidence is unknown, not 1.0. Under
            # null_strategy `zero` the dimension scores defaultwhennull; the
            # other strategies substitute through the null-strategy guard,
            # whose predicate tests the confidence property too.
            return (
                f"CASE WHEN candidate.{confidence_prop} IS NULL THEN {default} "
                f"ELSE coalesce(candidate.{rate_prop}, {default}) * candidate.{confidence_prop} END"
            )
        return f"coalesce(candidate.{rate_prop}, {default}) * coalesce(candidate.{confidence_prop}, 1.0)"

    @staticmethod
    def _weightedrate_confidence_property(dim: ScoringDimensionSpec) -> str:
        """The candidate property weightedrate reads as confidence (``queryprop``, else ``confidence``)."""
        return dim.queryprop or "confidence"

    def _compile_pricealignment(self, dim: ScoringDimensionSpec) -> str:
        """Log-ratio distance preferred over linear for multi-order-of-magnitude pricing.

        Formula: 1 - |log(candidate_p / target_p)| / tau
        Handles SaaS $10/mo to $10k/mo ranges appropriately.

        RU-017 / CEG-COR-006: the ratio is computed in floating point. Cypher
        divides two INTEGER operands as INTEGER (450 / 500 -> 0), so both
        operands are wrapped in ``toFloat()`` while
        ``settings.pricealignment_float_division`` is on (default). Off emits
        the legacy ``candidate.<p> / $<q>`` text for C-21 rollback.
        """
        from engine.config.settings import settings

        cand_prop = sanitize_label(dim.candidateprop or "price_per_unit")
        query_prop = sanitize_label(dim.queryprop or "target_price")
        tau = cypher_number(self._declared_number(dim.maxvalue, 2.0))  # tolerance: 2.0 = ~7.4x ratio scores 0
        default = float(dim.defaultwhennull)
        if settings.pricealignment_float_division:
            ratio = f"toFloat(candidate.{cand_prop}) / toFloat(${query_prop})"
        else:
            ratio = f"candidate.{cand_prop} / ${query_prop}"
        return (
            f"CASE "
            f"  WHEN ${query_prop} IS NULL OR ${query_prop} <= 0 THEN {default} "
            f"  WHEN candidate.{cand_prop} IS NULL OR candidate.{cand_prop} <= 0 THEN {default} "
            f"  ELSE toFloat(1.0 - abs(log({ratio})) / {tau}) "
            f"END"
        )

    def _compile_temporalproximity(self, dim: ScoringDimensionSpec) -> str:
        """Multi-signal temporal scoring.

        score = w1 * recency_decay + w2 * touch_frequency + w3 * acceleration_flag

        Reads last_activity_date, touch_count_30d, and is_accelerating from node.

        CEG-FEEDBACK-1 (FEATURE_GATES §37): with
        ``settings.temporalproximity_declared_signals_enabled`` on, the
        auxiliary signals are only those the dimension declares in
        ``metadata`` (``_compile_temporalproximity_declared``); off keeps the
        legacy fixed weights below.
        """
        from engine.config.settings import settings

        if settings.temporalproximity_declared_signals_enabled:
            return self._compile_temporalproximity_declared(dim)
        date_prop = sanitize_label(dim.candidateprop or "last_activity_date")
        decay_days = cypher_number(self._declared_number(dim.maxvalue, 90.0))
        default = float(dim.defaultwhennull)
        # Weights for 3 signals
        w1, w2, w3 = 0.6, 0.25, 0.15
        return (
            f"CASE WHEN candidate.{date_prop} IS NULL THEN {default} "
            f"ELSE ("
            f"  {w1} * exp(-1.0 * duration.inDays(candidate.{date_prop}, datetime()).days / {decay_days})"
            f"  + {w2} * toFloat(coalesce(candidate.touch_count_30d, 0)) / 30.0"
            f"  + {w3} * toFloat(coalesce(candidate.is_accelerating, 0))"
            f") END"
        )

    def _compile_temporalproximity_declared(self, dim: ScoringDimensionSpec) -> str:
        """temporalproximity over the signals the dimension declares (FEATURE_GATES §37).

        score = w_r * recency_decay + w_f * min(frequency / scale, 1) + w_a * acceleration

        ``metadata.frequency_property`` / ``metadata.acceleration_property`` name
        the auxiliary candidate properties; each contributes only when declared,
        with ``frequency_weight`` (default 0.25) / ``acceleration_weight``
        (default 0.15) and ``frequency_scale`` (default 30.0, the count that
        scores 1.0). Recency takes the remaining weight ``1 - w_f - w_a``, so a
        dimension declaring no auxiliary signal is pure recency decay in
        [0, 1]. A weight or scale declared without its property, or auxiliary
        weights summing past 1.0, is refused. Weights and the scale bind as
        query parameters; every property name passes ``sanitize_label`` (C-9).
        """
        metadata = dimension_metadata(dim)
        for key, prop_key in (
            ("frequency_weight", "frequency_property"),
            ("frequency_scale", "frequency_property"),
            ("acceleration_weight", "acceleration_property"),
        ):
            if key in metadata and prop_key not in metadata:
                msg = f"Dimension '{dim.name}': temporalproximity metadata.{key} requires metadata.{prop_key}"
                raise ValueError(msg)

        date_prop = sanitize_label(dim.candidateprop or "last_activity_date")
        decay_days = cypher_number(self._declared_number(dim.maxvalue, 90.0))
        default = float(dim.defaultwhennull)
        safe_dim = sanitize_label(dim.name)

        terms: list[str] = []
        aux_weight = 0.0
        if "frequency_property" in metadata:
            freq_prop = sanitize_label(metadata["frequency_property"])
            freq_weight = cypher_number(metadata.get("frequency_weight", 0.25))
            freq_scale = cypher_number(metadata.get("frequency_scale", 30.0))
            if freq_scale <= 0:
                msg = f"Dimension '{dim.name}': temporalproximity metadata.frequency_scale must be > 0"
                raise ValueError(msg)
            weight_key, scale_key = f"tp_freq_w_{safe_dim}", f"tp_freq_scale_{safe_dim}"
            self._query_params[weight_key] = freq_weight
            self._query_params[scale_key] = freq_scale
            aux_weight += freq_weight
            freq = f"toFloat(coalesce(candidate.{freq_prop}, 0)) / ${scale_key}"
            terms.append(f"${weight_key} * CASE WHEN {freq} > 1.0 THEN 1.0 WHEN {freq} < 0.0 THEN 0.0 ELSE {freq} END")
        if "acceleration_property" in metadata:
            accel_prop = sanitize_label(metadata["acceleration_property"])
            accel_weight = cypher_number(metadata.get("acceleration_weight", 0.15))
            weight_key = f"tp_accel_w_{safe_dim}"
            self._query_params[weight_key] = accel_weight
            aux_weight += accel_weight
            terms.append(
                f"${weight_key} * CASE WHEN candidate.{accel_prop} = true OR candidate.{accel_prop} = 1 "
                f"THEN 1.0 ELSE 0.0 END"
            )
        if aux_weight > 1.0 + 1e-9:
            msg = (
                f"Dimension '{dim.name}': temporalproximity auxiliary signal weights sum to {aux_weight:.4f}, "
                "exceeding 1.0"
            )
            raise ValueError(msg)
        recency_key = f"tp_recency_w_{safe_dim}"
        self._query_params[recency_key] = max(0.0, 1.0 - aux_weight)
        # D2: a future date has a negative age; it is floored at 0 days so it
        # never outscores a fresh one (exp of a positive exponent exceeds 1.0).
        age = f"duration.inDays(candidate.{date_prop}, datetime()).days"
        recency = f"${recency_key} * exp(-1.0 * CASE WHEN {age} < 0 THEN 0 ELSE {age} END / {decay_days})"
        body = " + ".join([recency, *terms])
        return f"CASE WHEN candidate.{date_prop} IS NULL THEN {default} ELSE ({body}) END"

    def _compile_traversalalias(self, dim: ScoringDimensionSpec) -> str:
        """Read a property from a traversal step alias."""
        if not dim.alias:
            raise ValueError(f"Dimension '{dim.name}': traversalalias requires 'alias' field")
        alias = sanitize_label(dim.alias)
        prop = sanitize_label(dim.candidateprop or "score")
        default = float(dim.defaultwhennull)
        return f"coalesce({alias}.{prop}, {default})"

    def _compile_kge(self, dim: ScoringDimensionSpec) -> str:
        """KGE embedding similarity score (CompoundE3D)."""
        default = float(dim.defaultwhennull)
        if dim.alias:
            alias = sanitize_label(dim.alias)
            prop = sanitize_label(dim.candidateprop or "kge_score")
            return f"coalesce({alias}.{prop}, {default})"
        if dim.candidateprop:
            prop = sanitize_label(dim.candidateprop)
            return f"coalesce(candidate.{prop}, {default})"
        raise ValueError(f"Dimension '{dim.name}': kge requires 'alias' or 'candidateprop'")

    def _compile_variantdiscovery(self, dim: ScoringDimensionSpec) -> str:
        """Variant discovery score from BeamSearchEngine.

        Reads pre-computed variant_discovery_score from candidate node.
        This score represents novel scoring dimensions discovered autonomously
        through beam search over CompoundE3D geometric space.

        The score is written to Neo4j by BeamSearchEngine.search() and
        consumed here during match scoring.

        Ref: engine/kge/beam_search.py, Deep Research Directive §8
        """
        default = float(dim.defaultwhennull)
        prop = sanitize_label(dim.candidateprop or "variant_discovery_score")
        if dim.alias:
            alias = sanitize_label(dim.alias)
            return f"coalesce({alias}.{prop}, {default})"
        return f"coalesce(candidate.{prop}, {default})"

    def _compile_ensembleconfidence(self, dim: ScoringDimensionSpec) -> str:
        """Ensemble confidence from multi-variant fusion.

        Reads pre-computed ensemble_confidence from candidate node.
        This score indicates inference robustness from WDS, Borda count,
        or Mixture-of-Experts ensemble fusion.

        Higher confidence = more agreement across KGE variants.
        Lower confidence = divergent predictions (higher uncertainty).

        The score is written to Neo4j by EnsembleController.predict() and
        consumed here during match scoring.

        Ref: engine/kge/ensemble.py, Deep Research Directive §9
        """
        default = float(dim.defaultwhennull)
        prop = sanitize_label(dim.candidateprop or "ensemble_confidence")
        if dim.alias:
            alias = sanitize_label(dim.alias)
            return f"coalesce({alias}.{prop}, {default})"
        return f"coalesce(candidate.{prop}, {default})"

    def _compile_preference_attention(self, dim: ScoringDimensionSpec) -> str:
        """Preference-attention scoring inspired by HGKR knowledge-perceiving filter.

        Traverses from query_entity through configurable outcome relationship,
        finds successful outcomes, samples top-K by recency, computes
        community-overlap between candidate and each outcome, and returns
        normalized weighted score.

        Properties from domain spec YAML (via dim.metadata):
        - outcome_relation (default: the domain's feedbackloop.outcome_edge_type)
        - outcome_node (default: the domain's feedbackloop.outcome_node_label)
        - success_property (default: "outcome_type")
        - success_value (REQUIRED — which outcome value counts as success is
          business semantics the domain must declare; there is no engine default)

        Ref: Liu et al., Scientific Reports (2023) 13:6987, §3.2 preference attention.
        """
        default = float(dim.defaultwhennull)
        sample_k = (
            self.scoring_spec.preference_sample_size if hasattr(self.scoring_spec, "preference_sample_size") else 28
        )

        # Outcome vocabulary comes from the domain spec; only the structural
        # property name has an engine default.
        metadata = dimension_metadata(dim)
        feedback = self.domain_spec.feedbackloop
        outcome_rel = sanitize_label(metadata.get("outcome_relation", feedback.outcome_edge_type))
        success_prop = sanitize_label(metadata.get("success_property", "outcome_type"))
        success_value = metadata.get("success_value")
        if success_value is None:
            from engine.config.outcome_vocabulary import preference_attention_success_value_defect

            raise ValueError(preference_attention_success_value_defect(dim.name))
        if not isinstance(success_value, str):
            msg = f"Dimension '{dim.name}': success_value must be a string"
            raise ValueError(msg)
        # The outcome node is metadata.outcome_node, else the domain's declared
        # feedbackloop.outcome_node_label (no engine default; Stage 2 follow-up).
        if "outcome_node" in metadata:
            outcome_node = sanitize_label(metadata["outcome_node"])
        else:
            from engine.config.outcome_vocabulary import outcome_node_label

            outcome_node = sanitize_label(
                outcome_node_label(self.domain_spec, f"preference_attention dimension '{dim.name}'")
            )

        from engine.config.settings import settings
        from engine.config.structural_vocabulary import declared

        # Stage 2 follow-up (item 8): the candidate's community property is declared.
        cand_community_prop = sanitize_label(
            declared(
                dim.candidateprop, "community", f"scoring {dim.name!r} (preference_attention) declares no candidateprop"
            )
        )
        # Item 7 / M5b: the outcome nodes' community property is the declared
        # metadata.outcome_community_property, defaulting to the candidate's
        # declared community property. Off: the hardcoded `community_id` (C-21
        # rollback of preference_attention_declared_community_enabled).
        if settings.preference_attention_declared_community_enabled:
            outcome_community_prop = sanitize_label(metadata.get("outcome_community_property") or cand_community_prop)
        else:
            outcome_community_prop = "community_id"
        safe_dim = sanitize_label(dim.name)
        success_key = f"pref_success_{safe_dim}"
        default_key = f"pref_default_{safe_dim}"
        sample_key = f"pref_sample_k_{safe_dim}"
        self._query_params[success_key] = success_value
        self._query_params[default_key] = default
        self._query_params[sample_key] = int(sample_k)

        # RU-021 / CEG-COR-082: the ratio is (#community matches within the K
        # most recent successes) / (size of that sample). The sample is taken
        # once — successes ordered by created_at DESC (undated last, elementId
        # tie-break), first K — and the community filter runs inside it. The
        # former expression sliced the filtered list and the unfiltered list
        # separately, i.e. min(K, matches) / min(K, total) (100 successes, 50
        # matching, K=28 scored 1.0 instead of 0.5). Variables are dimension-
        # scoped so the COLLECT subquery cannot correlate with an outer name.
        sample_var = f"pa_sample_{safe_dim}"
        outcome_var = f"pa_o_{safe_dim}"
        member_var = f"pa_m_{safe_dim}"
        # Labels and relationship type above passed sanitize_label() (C-9).
        success_path = f"(qe)-[:{outcome_rel}]->({outcome_var}:{outcome_node})"
        success_where = f"{outcome_var}.{success_prop} = ${success_key}"
        if withdrawn_edges_excluded(self.domain_spec.domain.id):
            # WITHDRAWN-READERS: a withdrawn history edge takes no sample slot (filtered before the LIMIT).
            success_path = f"(qe)-[{WITHDRAWN_REL}:{outcome_rel}]->({outcome_var}:{outcome_node})"
            success_where = f"{success_where} AND {live_edge()}"
        return (
            f"[{sample_var} IN [COLLECT {{ "
            f"MATCH {success_path} "
            f"WHERE {success_where} "
            f"RETURN {outcome_var} "
            f"ORDER BY {outcome_var}.created_at IS NULL, {outcome_var}.created_at DESC, elementId({outcome_var}) "
            f"LIMIT ${sample_key} }}] | "
            f"CASE WHEN size({sample_var}) = 0 THEN ${default_key} "
            f"ELSE toFloat(size([{member_var} IN {sample_var} "
            f"WHERE {member_var}.{outcome_community_prop} = candidate.{cand_community_prop}])) "
            f"/ toFloat(size({sample_var})) END][0]"
        )

    def _compile_community_bridge(self, dim: ScoringDimensionSpec) -> str:
        """Multi-community bridge scoring for cross-graph overlap.

        Reads multiple community_id properties (from different per-relation
        Louvain runs), counts how many match between candidate and query_entity,
        and returns score = matching / total community properties.

        NULL-safe: NULL community values treated as non-match.

        Properties from domain spec YAML (via dim.metadata or defaults):
        - community_properties: list[str] (e.g., ["community_id_supply", "community_id_geo"])

        Ref: Liu et al., Scientific Reports (2023) 13:6987, §3.3 cross-graph propagation.
        """
        default = float(dim.defaultwhennull)

        # Extract community properties from metadata or use sensible defaults
        metadata = dimension_metadata(dim)
        community_props = metadata.get("community_properties", [])
        if not community_props:
            # Fall back to the declared candidateprop (Stage 2 follow-up, item 8:
            # no borrowed community property).
            from engine.config.structural_vocabulary import community_bridge_defect, declared

            community_props = [declared(dim.candidateprop, "community", community_bridge_defect(dim.name))]

        # Build CASE expressions for each community property
        match_cases = []
        for prop in community_props:
            safe_prop = sanitize_label(prop)
            match_cases.append(
                f"CASE "
                f"WHEN candidate.{safe_prop} IS NOT NULL "
                f"AND $query_{safe_prop} IS NOT NULL "
                f"AND candidate.{safe_prop} = $query_{safe_prop} "
                f"THEN 1 ELSE 0 END"
            )

        total = len(community_props)
        if total == 0:
            return str(default)

        sum_expr = " + ".join(match_cases)
        return f"CASE WHEN {total} = 0 THEN {default} ELSE toFloat({sum_expr}) / {total}.0 END"

    @staticmethod
    def _clamp_expression(expr: str) -> str:
        """W1-02: Wrap a Cypher expression in a CASE-based clamp to [0.0, 1.0].

        Prevents unbounded scores from propagating through the scoring pipeline.
        Mirrors seL4's invariant enforcement on all capability-transfer outputs.

        A null dimension is outside [0.0, 1.0] too: a candidate missing a scored
        property (``point.distance`` on a null ``lat``, a freshness date never
        synced) made the whole weighted ``score`` null, which the handler then
        tried to rank. Null clamps to 0.0, the ``NullStrategy.ZERO`` contract.

        RU-031 / CEG-COR-166: NaN (``log`` of a negative argument, ``0.0 / 0.0``)
        compares false to both bounds and so fell through to ELSE. It is treated
        like null and clamps to 0.0; the test follows IS NULL so ``isNaN`` never
        receives a null.
        """
        return (
            f"CASE WHEN ({expr}) IS NULL THEN 0.0 WHEN isNaN(({expr})) THEN 0.0 "
            f"WHEN ({expr}) < 0.0 THEN 0.0 "
            f"WHEN ({expr}) > 1.0 THEN 1.0 ELSE ({expr}) END"
        )

    def _apply_null_strategy(self, dim: ScoringDimensionSpec, base_expr: str) -> str:
        """S2-01: Apply null inheritance strategy to dimension expression.

        HGKR Eq. 4: non-participant entities inherit prior embeddings.
        - ZERO: score 0.0 when NULL (current default behavior)
        - INHERIT_PRIOR: carry forward candidate's last known score for dimension
        - POPULATION_MEAN: substitute the population mean score
        """
        from engine.config.settings import settings

        strategy = getattr(dim, "null_strategy", NullStrategy.ZERO)
        if strategy == NullStrategy.ZERO:
            return base_expr  # No change — coalesce(..., 0.0) already handles this
        if settings.null_strategy_effective_enabled:
            effective = self._effective_null_strategy(dim, base_expr, strategy)
            if effective is not None:
                return effective
        if strategy == NullStrategy.INHERIT_PRIOR:
            prop_name = sanitize_label(f"_prior_{dim.name}")
            return f"coalesce(({base_expr}), candidate.{prop_name}, {cypher_number(dim.defaultwhennull)})"
        if strategy == NullStrategy.POPULATION_MEAN:
            # Population mean is injected as a parameter at query time
            param = sanitize_label(f"_popmean_{dim.name}")
            return f"coalesce(({base_expr}), ${param}, {cypher_number(dim.defaultwhennull)})"
        return base_expr

    # Source property a computation reads when the dimension declares no candidateprop.
    _DEFAULT_SOURCE_PROPERTY: dict[ComputationType, str] = {
        ComputationType.LOGNORMALIZED: "value",
        ComputationType.INVERSELINEAR: "value",
        ComputationType.CANDIDATEPROPERTY: "value",
        ComputationType.WEIGHTEDRATE: "rate",
        ComputationType.PRICEALIGNMENT: "price_per_unit",
        ComputationType.TEMPORALPROXIMITY: "last_activity_date",
        ComputationType.TRAVERSALALIAS: "score",
        ComputationType.VARIANTDISCOVERY: "variant_discovery_score",
        ComputationType.ENSEMBLECONFIDENCE: "ensemble_confidence",
    }
    # Computations whose source property resolves through structural_vocabulary.declared().
    _STRUCTURAL_SOURCE_KIND: dict[ComputationType, str] = {
        ComputationType.GEODECAY: "latitude",
        ComputationType.COMMUNITYMATCH: "community",
        ComputationType.PREFERENCEATTENTION: "community",
    }
    _ALIAS_SOURCED: frozenset[ComputationType] = frozenset(
        {
            ComputationType.TRAVERSALALIAS,
            ComputationType.KGE,
            ComputationType.VARIANTDISCOVERY,
            ComputationType.ENSEMBLECONFIDENCE,
        }
    )

    def _source_owner(self, dim: ScoringDimensionSpec) -> str | None:
        """The variable holding the dimension's source property; ``None`` when there is none."""
        computation = dim.computation
        if computation in (ComputationType.CUSTOMCYPHER, ComputationType.COMMUNITYBRIDGE):
            return None
        alias: Any = dim.alias  # Any: duck-typed dimension doubles reach here too
        if computation in self._ALIAS_SOURCED and alias is not None and not isinstance(alias, str):
            return None  # an alias that is not a name: the source cannot be resolved
        if computation in self._ALIAS_SOURCED and alias:
            return sanitize_label(alias)
        if computation is ComputationType.TRAVERSALALIAS:
            return None
        return "candidate"

    def _source_property(self, dim: ScoringDimensionSpec) -> str | None:
        """The stored property the compiler reads for the dimension, if a single one exists."""
        computation = dim.computation
        if computation is ComputationType.KGE:
            return dim.candidateprop or ("kge_score" if dim.alias else None)
        if computation in self._STRUCTURAL_SOURCE_KIND:
            # The property the compiler resolves: the declaration, else (with
            # declared_structural_properties_required_enabled off) the former
            # default; flag on, an undeclared one is refused by the compiler.
            from engine.config.structural_vocabulary import UndeclaredStructuralPropertyError, declared

            try:
                return declared(dim.candidateprop, self._STRUCTURAL_SOURCE_KIND[computation], dim.name)
            except UndeclaredStructuralPropertyError:
                return None
        return dim.candidateprop or self._DEFAULT_SOURCE_PROPERTY.get(computation)

    def _source_missing_predicate(
        self, dim: ScoringDimensionSpec, *, include_confidence: bool | None = None
    ) -> str | None:
        """Cypher predicate true when the dimension's stored source property is missing.

        ``None`` when the computation has no single stored source (customcypher,
        community_bridge, an aliasless kge without candidateprop): the legacy
        wrapper is kept for those.
        """
        computation: Any = dim.computation  # Any: duck-typed dimension doubles reach here too
        if not isinstance(computation, ComputationType):
            # Same rule as _compile_dimension: an unknown computation has no
            # resolved source (it logs and falls back there), so no guard here.
            return None
        owner = self._source_owner(dim)
        prop = self._source_property(dim) if owner else None
        if not owner or not isinstance(prop, str) or not prop:
            return None
        predicate = f"{owner}.{sanitize_label(prop)} IS NULL"
        if dim.computation is ComputationType.GEODECAY:
            lon = self._geodecay_source_longitude(dim)
            if not isinstance(lon, str) or not lon:
                return None
            predicate = f"{predicate} OR {owner}.{sanitize_label(lon)} IS NULL"
        if dim.computation is ComputationType.WEIGHTEDRATE:
            # SCR-07 / SCR-08: weightedrate's secondary source. The null-strategy
            # guard tests it while an unknown confidence is unknown (SCR-08);
            # absent_sources always reports it (include_confidence=True).
            from engine.config.settings import settings

            if include_confidence is None:
                include_confidence = settings.weightedrate_unknown_confidence_enabled
            if include_confidence:
                conf: Any = self._weightedrate_confidence_property(dim)
                if not isinstance(conf, str):
                    return None
                predicate = f"{predicate} OR {owner}.{sanitize_label(conf)} IS NULL"
        return predicate

    # Computations whose source value is produced inside the graph, never looked up outside it.
    _GRAPH_COMPUTED_SOURCE: frozenset[ComputationType] = _ALIAS_SOURCED | frozenset(
        {
            ComputationType.CUSTOMCYPHER,
            ComputationType.COMMUNITYBRIDGE,
            ComputationType.COMMUNITYMATCH,
            ComputationType.PREFERENCEATTENTION,
        }
    )

    def dimension_source(self, dim: ScoringDimensionSpec) -> DimensionSource:
        """The owner and stored properties ``_source_missing_predicate`` tests, as data.

        Same resolution, secondary properties included (geodecay's longitude,
        weightedrate's confidence, as ``absent_sources`` reports them): the predicate
        is exactly ``<owner>.<p> IS NULL`` OR-ed over ``properties``, and ``properties``
        is empty exactly when the predicate is ``None``
        (``tests/unit/test_evidence_gap_field_mapping.py`` holds the two together).
        Compiles nothing and changes no assembler state.
        """
        computation: Any = dim.computation  # Any: duck-typed dimension doubles reach here too
        if not isinstance(computation, ComputationType):
            return DimensionSource(None, (), True)
        graph_computed = computation in self._GRAPH_COMPUTED_SOURCE
        owner = self._source_owner(dim)
        prop = self._source_property(dim) if owner else None
        if not owner or not isinstance(prop, str) or not prop:
            return DimensionSource(owner, (), graph_computed)
        properties = [prop]
        secondary: Any = None
        if computation is ComputationType.GEODECAY:
            secondary = self._geodecay_source_longitude(dim)
        elif computation is ComputationType.WEIGHTEDRATE:
            secondary = self._weightedrate_confidence_property(dim)
        if computation in (ComputationType.GEODECAY, ComputationType.WEIGHTEDRATE):
            if not isinstance(secondary, str) or not secondary:
                return DimensionSource(owner, (), graph_computed)
            properties.append(secondary)
        return DimensionSource(owner, tuple(properties), graph_computed)

    def _source_unknown_predicate(self, dim: ScoringDimensionSpec) -> str | None:
        """SCR-09: a stored source value the computation cannot read (lognormalized x <= -1)."""
        from engine.config.settings import settings

        if not settings.scoring_explicit_numeric_defaults_enabled:
            return None
        if dim.computation is not ComputationType.LOGNORMALIZED or self._source_owner(dim) != "candidate":
            return None
        prop = self._source_property(dim)
        return f"candidate.{sanitize_label(prop)} <= -1" if isinstance(prop, str) and prop else None

    @staticmethod
    def _geodecay_source_longitude(dim: ScoringDimensionSpec) -> str | None:
        """The longitude _compile_geodecay reads (RU-037); ``None`` when the compiler refuses it.

        Resolved through the same ``declared()`` call: a blank declaration is
        absent, the legacy ``lon`` applies with geodecay_declared_longitude off.
        """
        from engine.config.settings import settings
        from engine.config.structural_vocabulary import UndeclaredStructuralPropertyError, declared

        if not settings.geodecay_declared_longitude:
            return "lon"
        try:
            return declared(getattr(dim, "candidateprop_lon", None), "longitude", dim.name)
        except UndeclaredStructuralPropertyError:
            return None

    def _effective_null_strategy(self, dim: ScoringDimensionSpec, base_expr: str, strategy: NullStrategy) -> str | None:
        """D3a: substitute the declared fallback when the source property is missing.

        Every computation coalesces (or CASE-guards) its own property, so the
        legacy ``coalesce((base), fallback)`` never saw a null and the option
        was dead. The guard tests the stored property itself: missing → the
        prior / population mean (then ``defaultwhennull``); present → the
        computation's value, unchanged.
        """
        missing = self._source_missing_predicate(dim)
        if missing is None:
            return None
        unknown = self._source_unknown_predicate(dim)
        if unknown is not None:
            missing = f"{missing} OR {unknown}"
        default = cypher_number(dim.defaultwhennull)
        if strategy == NullStrategy.INHERIT_PRIOR:
            fallback = f"coalesce(candidate.{sanitize_label(f'_prior_{dim.name}')}, {default})"
        elif strategy == NullStrategy.POPULATION_MEAN:
            fallback = f"coalesce(${sanitize_label(f'_popmean_{dim.name}')}, {default})"
        else:
            return None
        # A computation can still be null with its stored source present (geodecay
        # with a null query operand): the legacy outer coalesce is kept there.
        return f"CASE WHEN {missing} THEN {fallback} ELSE coalesce(({base_expr}), {fallback}) END"

    def _apply_cold_start_fallback(self, dim: ScoringDimensionSpec, base_expr: str) -> str:
        """S2-20: Cold-start fallback for preference_attention-type dimensions.

        HGKR paper's core motivation: KGs solve cold-start via structural signals.
        When a candidate has zero historical outcomes, fall back to graph-structural
        similarity (shared neighbors count) or population mean.
        """
        fallback = getattr(dim, "cold_start_fallback", ColdStartFallback.ZERO)
        if fallback == ColdStartFallback.ZERO:
            return base_expr
        if fallback == ColdStartFallback.STRUCTURAL_SIMILARITY:
            # Adamic-Adar proxy: count shared neighbors as structural similarity
            return (
                f"CASE WHEN ({base_expr}) IS NULL OR ({base_expr}) = 0.0 "
                f"THEN coalesce(candidate.shared_neighbor_score, 0.1) "
                f"ELSE ({base_expr}) END"
            )
        if fallback == ColdStartFallback.POPULATION_MEAN:
            param = sanitize_label(f"_popmean_{dim.name}")
            return (
                f"CASE WHEN ({base_expr}) IS NULL OR ({base_expr}) = 0.0 "
                f"THEN coalesce(${param}, 0.1) "
                f"ELSE ({base_expr}) END"
            )
        return base_expr

    @staticmethod
    def _leaky_relu(expr: str, negative_slope: float = 0.02) -> str:
        """S2-02: LeakyReLU activation between propagation passes.

        HGKR Eq. 5: LeakyReLU with alpha=0.02 prevents signal collapse.
        Standard ReLU zeros out negative signals permanently; LeakyReLU
        allows weak negative contribution.
        """
        return f"CASE WHEN ({expr}) >= 0 THEN ({expr}) ELSE {negative_slope} * ({expr}) END"

    def _build_score_expression(self, weight_exprs: list[str]) -> str:
        if not weight_exprs:
            return "0.0"
        return " + ".join(weight_exprs)
