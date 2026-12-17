"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, pareto, calibration, predecessor-parity]
owner: engine-team
status: active
--- /L9_META ---

Numerical predecessor parity for the Pareto, weight-discovery and KS-drift owners.

``tests/fixtures/numerical_golden_8eaa484.json`` holds the outputs that
``main`` at ``8eaa484`` produced for the cases this module builds. The cases
are rebuilt from their seeds (``random.Random`` is reproducible across Python
versions), so the fixture stores, per case id (``<kind>-<seed>``), only a digest
of its inputs and a digest of the predecessor's output, as
``"<input sha256>:<output sha256>"``. The parameters live in ``case_params()``. Every float, in inputs and outputs, is
compared through ``float.hex``: replay is exact, with no tolerance.

Regenerate only at the pinned revision (``python -m tests.fixtures.numerical_golden
--write``); regenerating on a later tree would turn a regression into truth.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import random
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from engine.config.settings import settings
from engine.scoring.calibration import ScoreCalibrator, score_distribution_drift
from engine.scoring.hgkr_utils import check_score_drift
from engine.scoring.pareto import ParetoCandidate, compute_pareto_front, discover_pareto_weights, non_dominated_ranks

PINNED_REVISION = "8eaa484784d0d9362f86d4eacf816cb9279873e9"
GOLDEN_PATH = Path(__file__).with_name("numerical_golden_8eaa484.json")
SCHEMA = "ceg.numerical-predecessor-parity/v2"

_SPECIALS: tuple[Any, ...] = (math.nan, math.inf, -math.inf, None, "x", True, 1)


# ── Exact encoding ──────────────────────────────────────────────────────────


def encode(value: Any) -> Any:
    """JSON-safe, type-preserving, bit-exact encoding."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int):
        return {"i": value}
    if isinstance(value, float):
        return {"f": value.hex()}
    if isinstance(value, (list, tuple)):
        return [encode(v) for v in value]
    if isinstance(value, dict):
        return {str(k): encode(v) for k, v in value.items()}
    msg = f"unencodable value of type {type(value).__name__}"
    raise TypeError(msg)


def digest(value: Any) -> str:
    """sha256 of the canonical encoding, so a drifted builder is caught."""
    blob = json.dumps(encode(value), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


@contextmanager
def flags(**values: Any) -> Iterator[None]:
    """Set settings attributes for one case and restore them."""
    previous = {name: getattr(settings, name) for name in values}
    try:
        for name, value in values.items():
            setattr(settings, name, value)
        yield
    finally:
        for name, value in previous.items():
            setattr(settings, name, value)


# ── Input builders (deterministic from params) ──────────────────────────────


def _value(rng: random.Random, special_rate: float) -> Any:
    if rng.random() < special_rate:
        return _SPECIALS[rng.randrange(len(_SPECIALS))]
    return round(rng.random(), 1)  # coarse: many exact ties


def _directions(rng: random.Random, dims: list[str]) -> dict[str, str] | None:
    if rng.random() < 0.4:
        return None
    return {d: ("minimize" if rng.random() < 0.5 else "maximize") for d in dims}


def build_front(params: dict[str, Any]) -> dict[str, Any]:
    rng = random.Random(params["seed"])
    dims = [f"d{i}" for i in range(params["d"])]
    candidates = []
    for idx in range(params["n"]):
        scores = {d: _value(rng, params["special_rate"]) for d in dims if rng.random() >= params["missing_rate"]}
        candidates.append({"candidate_id": f"c{idx}", "dimension_scores": scores})
    declared: list[str] | None = None
    if params["declared"]:
        declared = [*dims[: max(1, len(dims) - 1)], "undeclared_extra"] if params["d"] > 1 else list(dims)
    return {
        "candidates": candidates,
        "directions": _directions(rng, dims),
        "dimension_names": declared,
        "declared_flag": params["declared_flag"],
    }


def build_ranks(params: dict[str, Any]) -> dict[str, Any]:
    rng = random.Random(params["seed"])
    dims = [f"d{i}" for i in range(params["d"])]
    vectors = [{d: _value(rng, params["special_rate"]) for d in dims} for _ in range(params["n"])]
    return {"vectors": vectors, "dims": dims, "directions": _directions(rng, dims)}


def build_discover(params: dict[str, Any]) -> dict[str, Any]:
    rng = random.Random(params["seed"])
    dims = [f"d{i}" for i in range(params["k"])]
    current = {d: round(rng.random(), 3) for d in dims if rng.random() < params["current_rate"]}
    history: list[dict[str, Any]] | None
    if params["m"] is None:
        history = None
    else:
        history = []
        for _ in range(params["m"]):
            if rng.random() < 0.03:
                raw: Any = "not-a-dict"
            else:
                raw = {d: _value(rng, params["special_rate"]) for d in dims if rng.random() >= 0.1}
                if rng.random() < 0.2:
                    raw["extra_key"] = round(rng.random(), 2)
            outcome: dict[str, Any] = {"dimension_scores": raw}
            if rng.random() >= 0.05:
                outcome["was_selected"] = rng.random() < 0.25
            history.append(outcome)
    return {
        "dimension_names": dims,
        "current_weights": current,
        "outcome_history": history,
        "n_samples": params["n_samples"],
        "seed": params["rng_seed"],
    }


def build_ks(params: dict[str, Any]) -> dict[str, Any]:
    rng = random.Random(params["seed"])
    base = [_value(rng, params["special_rate"]) for _ in range(params["nb"])]
    cur = [
        (v + params["shift"] if isinstance(v, float) else v)
        for v in (_value(rng, params["special_rate"]) for _ in range(params["nc"]))
    ]
    return {"baseline": base, "current": cur}


# ── Runners (call repository code only) ─────────────────────────────────────


def _outcome(fn: Callable[[], Any]) -> Any:
    try:
        return {"ok": fn()}
    except Exception as exc:  # the exception type is the recorded outcome
        return {"raises": type(exc).__name__}


def run_front(inputs: dict[str, Any]) -> Any:
    cands = [ParetoCandidate(c["candidate_id"], dict(c["dimension_scores"])) for c in inputs["candidates"]]
    with flags(pareto_front_declared_dimensions_enabled=inputs["declared_flag"]):
        front = compute_pareto_front(cands, inputs["directions"], dimension_names=inputs["dimension_names"])
    return {
        "dimension_names": front.dimension_names,
        "non_dominated": [c.candidate_id for c in front.non_dominated],
        "dominated": [c.candidate_id for c in front.dominated],
        "is_dominated": [c.is_dominated for c in cands],
        "front_size": front.front_size,
    }


def run_ranks(inputs: dict[str, Any]) -> Any:
    return non_dominated_ranks(inputs["vectors"], inputs["dims"], inputs["directions"])


def run_discover(inputs: dict[str, Any]) -> Any:
    front = discover_pareto_weights(
        dimension_names=inputs["dimension_names"],
        current_weights=inputs["current_weights"],
        outcome_history=inputs["outcome_history"],
        n_samples=inputs["n_samples"],
        seed=inputs["seed"],
    )
    return [dataclasses.asdict(wv) for wv in front]


def run_ks(inputs: dict[str, Any]) -> Any:
    from tests.unit.test_drift_detector import _minimal_spec

    base, cur = list(inputs["baseline"]), list(inputs["current"])
    result: dict[str, Any] = {
        "score_distribution_drift": _outcome(lambda: dataclasses.asdict(score_distribution_drift(base, cur))),
        "score_distribution_drift_thresholds": _outcome(
            lambda: dataclasses.asdict(score_distribution_drift(base, cur, mean_threshold=0.01, ks_threshold=0.05))
        ),
    }
    calibrator = ScoreCalibrator(_minimal_spec())
    for scr12 in (True, False):
        for canonical in (True, False):
            key = f"scr12={scr12},canonical={canonical}"
            with flags(drift_insufficient_data_status_enabled=scr12, drift_canonical_signals_enabled=canonical):
                result[f"detect_score_drift[{key}]"] = _outcome(
                    lambda: dataclasses.asdict(calibrator.detect_score_drift(list(base), list(cur)))
                )
                result[f"check_score_drift[{key}]"] = _outcome(
                    lambda: dataclasses.asdict(check_score_drift(list(base), list(cur), "job", threshold=0.02))
                )
    return result


KINDS: dict[str, tuple[Callable[[dict[str, Any]], dict[str, Any]], Callable[[dict[str, Any]], Any]]] = {
    "front": (build_front, run_front),
    "ranks": (build_ranks, run_ranks),
    "discover": (build_discover, run_discover),
    "ks": (build_ks, run_ks),
}


def case_params() -> list[dict[str, Any]]:
    """The pinned case list. Append only; never reorder or edit a case."""
    rng = random.Random(20261216)
    cases: list[dict[str, Any]] = []
    for i in range(120):
        cases.append(
            {
                "kind": "front",
                "seed": 1000 + i,
                "n": rng.choice([0, 1, 2, 3, 5, 8, 20, 60]),
                "d": rng.randint(1, 4),
                "special_rate": rng.choice([0.0, 0.15, 0.4]),
                "missing_rate": rng.choice([0.0, 0.1]),
                "declared": rng.random() < 0.5,
                "declared_flag": rng.random() < 0.7,
            }
        )
    cases.append(
        {
            "kind": "front",
            "seed": 1999,
            "n": 1000,
            "d": 5,
            "special_rate": 0.02,
            "missing_rate": 0.0,
            "declared": False,
            "declared_flag": True,
        }
    )
    for i in range(120):
        cases.append(
            {
                "kind": "ranks",
                "seed": 2000 + i,
                "n": rng.choice([0, 1, 2, 4, 10, 50, 200]),
                "d": rng.randint(1, 4),
                "special_rate": rng.choice([0.0, 0.15, 0.4]),
            }
        )
    cases.append({"kind": "ranks", "seed": 2999, "n": 1000, "d": 5, "special_rate": 0.01})
    for i in range(60):
        cases.append(
            {
                "kind": "discover",
                "seed": 3000 + i,
                "k": rng.randint(1, 5),
                "m": rng.choice([None, 0, 1, 5, 50, 300]),
                "n_samples": rng.choice([0, 1, 2, 10, 50, 120]),
                "special_rate": rng.choice([0.0, 0.1, 0.3]),
                "current_rate": rng.choice([0.0, 0.5, 1.0]),
                "rng_seed": rng.choice([42, 123, 7]),
            }
        )
    cases.append(
        {
            "kind": "discover",
            "seed": 3999,
            "k": 5,
            "m": 1000,
            "n_samples": 400,
            "special_rate": 0.02,
            "current_rate": 0.0,
            "rng_seed": 42,
        }
    )
    for i in range(80):
        cases.append(
            {
                "kind": "ks",
                "seed": 4000 + i,
                "nb": rng.choice([0, 1, 2, 5, 30, 300]),
                "nc": rng.choice([0, 1, 2, 5, 30, 300]),
                "special_rate": rng.choice([0.0, 0.0, 0.1]),
                "shift": rng.choice([0.0, 0.05, 0.3]),
            }
        )
    return cases


def case_id(params: dict[str, Any]) -> str:
    return f"{params['kind']}-{params['seed']}"


def run_case(params: dict[str, Any]) -> tuple[str, Any]:
    builder, runner = KINDS[params["kind"]]
    inputs = builder(params)
    return digest(inputs), encode(runner(inputs))


def output_sha256(output: Any) -> str:
    """Digest of an encoded output; ``float.hex`` encoding makes it exact."""
    blob = json.dumps(output, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def pinned_record(params: dict[str, Any]) -> str:
    input_digest, output = run_case(params)
    return f"{input_digest}:{output_sha256(output)}"


def _write() -> None:
    document = {
        "_l9_meta": {
            "l9_schema": 1,
            "origin": "engine-specific",
            "engine": "graph",
            "layer": ["test"],
            "tags": ["test", "fixtures", "pareto", "calibration", "predecessor-parity"],
            "owner": "engine-team",
            "status": "active",
        },
        "schema": SCHEMA,
        "source": {"revision": PINNED_REVISION},
        "generation": {
            "method": "python -m tests.fixtures.numerical_golden --write at the pinned revision",
            "python_version": ".".join(str(p) for p in sys.version_info[:3]),
        },
        "cases": {case_id(params): pinned_record(params) for params in case_params()},
    }
    GOLDEN_PATH.write_text(_biome_layout(json.dumps(document, indent=2)) + "\n", encoding="utf-8")


def _biome_layout(text: str) -> str:
    """Biome's JSON layout: two-space indent, a list of strings on one line when it fits in 100 columns."""

    def collapse(match: re.Match[str]) -> str:
        items = re.findall(r'"[^"\n]*"', match.group(2))
        line = f"{match.group(1)}[{', '.join(items)}]"
        return line if len(line) + 1 <= _BIOME_LINE_WIDTH else match.group(0)

    return re.sub(r'(?m)^( *"[^"\n]+": )\[\n((?: *"[^"\n]*",?\n)+) *\]', collapse, text)


_BIOME_LINE_WIDTH = 100


if __name__ == "__main__":
    if sys.argv[1:] != ["--write"]:
        raise SystemExit("usage: python -m tests.fixtures.numerical_golden --write")
    _write()
