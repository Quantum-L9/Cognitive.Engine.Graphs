"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, fixtures, plasticos, isolation, baseline, qualification]
owner: engine-team
status: active
--- /L9_META ---

One fixed day of PlasticOS, recorded: loads and repeats, the jobs of its pack, its answers, every statement its
database was sent and everything it holds afterwards. The same code runs in two versions of CEG and the records are
compared, so it uses only what both have. Every site and trade is invented.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from tests.fixtures.plasticos_lines import facility_row, full_line, line

PLASTICOS = "plasticos"
SITES, TRADES = 60, 90
TO_BUYER, TO_SUPPLY = "supply_opportunity_to_buyer_facility", "buyer_demand_to_supply_opportunity"
CLOCK = re.compile(r"_at$|^(query_id|match_id|evaluation|execution_time_ms|elapsed|duration)")
Between = Callable[[str], Awaitable[None]]


def _trade(one: int, other: int) -> dict[str, Any]:
    pair = {"from_id": f"res.partner:{one}", "to_id": f"res.partner:{other}", "confidence": 0.9}
    ref = {"evidence_ref": f"odoo:load:{one}-{other}", "source_ref": "synthetic"}
    return pair | ref | {"assertion_status": "observed", "polarity": "positive"}


def _loads() -> list[dict[str, Any]]:
    chance = random.Random(1)
    pairs: set[tuple[int, int]] = set()
    while len(pairs) < TRADES:
        one, other = sorted(chance.sample(range(1, SITES + 1), 2))
        pairs.add((one, other))
    trades = [_trade(*pair) for pair in sorted(pairs)]
    sites = [
        facility_row(n, [line(str(n), code="PP" if n % 4 == 0 else "HDPE")], capacity_tons_month=float(n % 7))
        for n in range(1, SITES + 1)
    ]
    sites[0] = facility_row(1, [full_line("1")], name="full", capacity_tons_month=100.0)
    supply = [
        {"opportunity_id": f"supply:{n}", "facility_id": f"res.partner:{n}", "polymer_type": code, "active": True}
        | {"available_tons": 10.0 * n, "rate_per_ton": 300.0 + n, "lat": 29.0 + n, "lon": -95.0}
        for n, code in enumerate(("HDPE", "PP", "HDPE", "HDPE"), start=1)
    ]
    return [
        {"entity_type": "polymerfamilies", "batch": [{"code": "HDPE"}, {"code": "PP"}]},
        {"entity_type": "facilities", "batch": sites},
        {"entity_type": "supply-opportunities", "batch": supply},
        {"entity_type": "transacted-with", "batch": trades},
        {"entity_type": "transacted-with", "batch": trades[:40]},  # the same again
        {"entity_type": "facilities", "batch": [facility_row(2, [line("2")], version=0, name="late")]},  # an older row
    ]


def timeless(value: Any) -> Any:
    """*value* without what the clock or a new id puts into it."""
    if isinstance(value, dict):
        return {k: timeless(v) for k, v in sorted(value.items()) if not CLOCK.search(k)}
    return [timeless(v) for v in value] if isinstance(value, list) else value


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


async def _nothing(_step: str) -> None:
    return None


class _Transaction:
    """A managed transaction that keeps each statement it runs."""

    def __init__(self, inner: Any, statements: list[str]) -> None:
        self._inner, self._statements = inner, statements

    async def run(self, query: str, *args: Any, **kwargs: Any) -> Any:
        self._statements.append(str(query))
        return await self._inner.run(query, *args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


async def record(driver: Any, *, between: Between = _nothing) -> dict[str, Any]:
    """*between* runs before every step: another tenant's work, in the same process."""
    from engine.gds.scheduler import GDSScheduler
    from engine.handlers import _require_deps, handle_match, handle_sync

    statements: list[str] = []
    kept = {name: getattr(type(driver), name) for name in ("execute_query", "execute_write")}

    def noting(name: str) -> Any:
        async def noted(self: Any, *args: Any, **kwargs: Any) -> Any:
            if PLASTICOS not in (kwargs.get("database"), *args[2:]):
                return await kept[name](self, *args, **kwargs)
            if args and callable(args[0]):

                async def work(tx: Any, *rest: Any, **more: Any) -> Any:
                    return await args[0](_Transaction(tx, statements), *rest, **more)

                return await kept[name](self, work, *args[1:], **kwargs)
            statements.append(kwargs.get("cypher") or args[0])
            return await kept[name](self, *args, **kwargs)

        return noted

    out: dict[str, Any] = {"acks": [], "jobs": {}, "answers": []}
    with pytest.MonkeyPatch.context() as patch:
        for name in kept:
            patch.setattr(type(driver), name, noting(name))
        for payload in _loads():
            await between("sync")
            out["acks"].append(timeless(await handle_sync(PLASTICOS, payload)))

        graph_driver, loader = _require_deps()
        spec = loader.load_domain(PLASTICOS)
        for job in spec.gdsjobs:
            await between("job")
            result = await GDSScheduler(spec, graph_driver).execute_job(job)
            assert result["status"] in ("success", "skipped"), result  # skipped: switched off in this CEG
            out["jobs"][job.name] = timeless(result)

        found = await kept["execute_query"](
            driver,
            "MATCH (f:Facility) RETURN f.facility_id AS f, f.community_id AS c ORDER BY f",
            parameters={},
            database=PLASTICOS,
        )
        out["communities"] = {row["f"]: row["c"] for row in found}
        asked = [
            (TO_BUYER, {"polymer_type": "HDPE", "community_id": out["communities"][f"res.partner:{site}"]})
            for site in range(1, SITES, 12)
        ]
        asked += [(TO_BUYER, {"polymer_type": code}) for code in ("HDPE", "PP")]
        asked += [(TO_BUYER, {"polymer_type": "HDPE", "form": "REGRIND", "mfi": 4.5, "density": 0.955})]
        demand = {"polymer_type": "HDPE", "volume_tons": 10.0, "requires_active_supply": True}
        asked += [(TO_SUPPLY, demand | {"lat": 30.0, "lon": -95.0, "target_price": 300.0})]
        for direction, query in asked:
            await between("match")
            answer = await handle_match(PLASTICOS, {"query": query, "match_direction": direction, "top_n": 50})
            out["answers"].append(timeless(answer))
    rows = await driver.execute_query(
        "MATCH (n) RETURN labels(n) AS k, properties(n) AS p, null AS a, null AS b UNION ALL "
        "MATCH (a)-[r]->(b) RETURN [type(r)] AS k, properties(r) AS p, properties(a) AS a, properties(b) AS b",
        parameters={},
        database=PLASTICOS,
    )
    out["stored"] = sorted(json.dumps([timeless(row[x]) for x in "kpab"], sort_keys=True, default=str) for row in rows)
    out["statements"] = statements
    return out


def digests(recorded: dict[str, Any]) -> dict[str, str]:
    return {part: digest(value) for part, value in recorded.items()}
