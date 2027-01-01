"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tests, architecture]
tags: [tests, architecture, withdrawal, withdrawn-readers, cypher]
owner: engine-team
status: active
--- /L9_META ---

WITHDRAWN-READERS architecture guard (M2-L9 contract v1).

``engine/utils/withdrawn_edges.py`` is the one predicate every reader uses to
skip a relationship-evidence edge whose source withdrew it (``_withdrawn``):
``live_edge`` for one relationship and ``live_path`` for a path. This guard
scans every ``*.py`` file under ``engine/`` for relationship-reading Cypher
sites and requires each site's file either to import
``engine.utils.withdrawn_edges`` or to be named in ``ALLOWLIST`` with a
one-line reason. A new relationship reader that neither applies the predicate
nor is allowlisted fails the guard.

Coverage (explicit, because partial coverage must not read as complete):

* Scanned: every ``*.py`` file under ``engine/``. A site is a code string
  literal (docstrings and comments are excluded by construction) whose text
  matches a Cypher relationship pattern — ``-[...]->``, ``<-[...]-``,
  ``-[...]-`` or the ``relationships(...)`` collection function. An f-string is
  read as the concatenation of its literal parts, and string constants joined
  with ``+`` in one statement are joined, so a pattern split across fragments
  or format holes is still found.
* A file is a withdrawn reader when it imports ``engine.utils.withdrawn_edges``;
  every site in such a file is covered. Any other file with a site must appear
  in ``ALLOWLIST``.
* Not scanned: anything outside ``engine/`` (the chassis adapts HTTP and owns
  no Cypher), comments, docstrings, and non-Python files.
* A file that cannot be read or parsed fails the guard; it is never skipped.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / "engine"

# Cypher relationship patterns: an arrow with an optional variable/type, or the
# relationship-collection function. ``-->``/``<--`` are unused in this codebase
# (the compilers always bind a relationship variable or type).
_RELATIONSHIP_PATTERN = re.compile(r"-\[[^\]]*\]->|<-[^\]]*\]-|-\[[^\]]*\]-|relationships\(")

# A file is a withdrawn reader when it imports the one predicate module every
# reader uses to skip a withdrawn relationship-evidence edge.
_WITHDRAWN_MODULE = "engine.utils.withdrawn_edges"

# Every relationship-reading file that does not import ``_WITHDRAWN_MODULE``,
# with a one-line reason it is correct without the predicate.
ALLOWLIST: dict[str, str] = {
    "engine/utils/withdrawn_edges.py": (
        "defines the predicate itself (live_edge/live_path); its relationships() call is the predicate, not a reader"
    ),
    "engine/gates/types/all_gates.py": (
        "gate type-definition fragments; ExclusionGate/TraversalGate are unreached "
        "at runtime and GateCompiler applies the predicate inline"
    ),
    "engine/causal/causal_compiler.py": (
        "causal-edge writer (MERGE) plus a chain query with no production caller; "
        "attribution/serializer are the withdrawn-aware causal readers"
    ),
    "engine/config/tenant_mapping.py": ("human-readable error message describing a declared edge, not Cypher"),
    "engine/health/temporal_storage_audit.py": (
        "temporal storage audit counts over declared relationship types, not relationship-evidence reads"
    ),
    "engine/scoring/graph_evidence.py": (
        "handles withdrawal in Python (_observation reads _withdrawn) rather than via a Cypher WHERE predicate"
    ),
    "engine/sync/generator.py": (
        "the relationship-evidence writer and the withdrawal writer (marks/clears "
        "_withdrawn by evidence_ref); the skip predicate belongs to readers"
    ),
    "engine/sync/idea_portfolio.py": (
        "idea-portfolio assertion writer and its stale-edge prune, not a relationship-evidence reader"
    ),
}


def _literal_text(node: ast.AST) -> str | None:
    """The code text a string-literal node contributes, or ``None``.

    A plain string is its value; an f-string is the concatenation of its literal
    parts only (the formatted holes are dropped), so ``f"-[:{edge}]->"`` reads
    as ``-[:]->`` — enough to recognise the relationship arrow.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value for part in node.values if isinstance(part, ast.Constant) and isinstance(part.value, str)
        )
    return None


def _docstring_statement_ids(tree: ast.AST) -> set[int]:
    """The ``Expr`` statements that are module/class/function docstrings."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr):
                value = node.body[0].value
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    ids.add(id(node.body[0]))
    return ids


def _compound_statement_ids(tree: ast.AST) -> set[int]:
    """Statements that contain other statements (their children are scanned separately)."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.stmt) and any(isinstance(child, ast.stmt) for child in ast.iter_child_nodes(node)):
            ids.add(id(node))
    return ids


def relationship_sites(source: str) -> list[str]:
    """Line-numbered relationship-reading Cypher sites in ``source``.

    Each simple statement's string literals (in source order) are joined and
    tested against ``_RELATIONSHIP_PATTERN``; a hit is reported as
    ``"<lineno>: <joined text>"``. Docstrings and comments are not string
    literals in the AST, so they are excluded by construction.
    """
    tree = ast.parse(source)
    docstrings = _docstring_statement_ids(tree)
    compound = _compound_statement_ids(tree)
    sites: list[str] = []
    for stmt in ast.walk(tree):
        if not isinstance(stmt, ast.stmt):
            continue
        if id(stmt) in docstrings or id(stmt) in compound:
            continue
        literals = sorted(
            (child for child in ast.walk(stmt) if _literal_text(child) is not None),
            key=lambda child: (child.lineno, child.col_offset),
        )
        joined = "".join(_literal_text(child) for child in literals)
        if _RELATIONSHIP_PATTERN.search(joined):
            sites.append(f"{stmt.lineno}: {joined.strip()}")
    return sites


def imports_withdrawn_edges(source: str) -> bool:
    """Whether ``source`` imports the withdrawn-edges predicate module."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module == _WITHDRAWN_MODULE:
                return True
            if node.module == "engine.utils" and any(alias.name == "withdrawn_edges" for alias in node.names):
                return True
        elif isinstance(node, ast.Import):
            if any(alias.name == _WITHDRAWN_MODULE for alias in node.names):
                return True
    return False


def engine_sources(root: Path = ROOT) -> dict[str, str]:
    """{repository-relative path: source} for every ``*.py`` file under ``engine/``."""
    paths = sorted((root / "engine").rglob("*.py"))
    assert paths, "engine/: no Python source found; an empty scan proves nothing"
    return {path.relative_to(root).as_posix(): path.read_text(encoding="utf-8") for path in paths}


def find_uncovered(
    sources: dict[str, str],
    allowlist: dict[str, str],
) -> dict[str, list[str]]:
    """Files whose relationship-reading sites neither use withdrawn_edges nor are allowlisted."""
    uncovered: dict[str, list[str]] = {}
    for relative, source in sources.items():
        sites = relationship_sites(source)
        if not sites:
            continue
        if imports_withdrawn_edges(source) or relative in allowlist:
            continue
        uncovered[relative] = sites
    return uncovered


# ── The guard ────────────────────────────────────────────────────────────────


def test_every_relationship_reader_uses_withdrawn_edges_or_is_allowlisted() -> None:
    """The ratchet: every relationship-reading Cypher site under engine/ is covered."""
    uncovered = find_uncovered(engine_sources(), ALLOWLIST)
    assert uncovered == {}, (
        "relationship-reading Cypher sites that neither use engine.utils.withdrawn_edges "
        "nor appear in ALLOWLIST (add the predicate, or an allowlist entry with a reason):\n"
        + "\n".join(f"  {rel}: {sites}" for rel, sites in sorted(uncovered.items()))
    )


def test_scan_sees_engine_relationship_readers() -> None:
    """The guard must see a non-empty reader population, or it proves nothing."""
    sources = engine_sources()
    with_sites = {rel: sites for rel, src in sources.items() if (sites := relationship_sites(src))}
    assert with_sites, "no relationship-reading Cypher site found under engine/"
    aware = {rel for rel, src in sources.items() if imports_withdrawn_edges(src)}
    assert aware, "no engine module imports engine.utils.withdrawn_edges"
    assert "engine/handlers.py" in with_sites
    assert "engine/handlers.py" in aware


def test_allowlist_names_only_files_with_sites_and_reasons() -> None:
    """Every ALLOWLIST entry targets a real, non-withdrawn-aware site file with a one-line reason."""
    sources = engine_sources()
    for relative, reason in ALLOWLIST.items():
        assert relative in sources, f"ALLOWLIST entry {relative!r} is not a file under engine/"
        assert "\n" not in reason, f"ALLOWLIST entry {relative!r} must stay on one line"
        assert reason.strip(), f"ALLOWLIST entry {relative!r} needs a reason"
        assert relationship_sites(sources[relative]), f"ALLOWLIST entry {relative!r} has no relationship-reading site"
        assert not imports_withdrawn_edges(sources[relative]), (
            f"ALLOWLIST entry {relative!r} already imports withdrawn_edges and is redundant"
        )


# ── Self-checks on synthetic source strings ─────────────────────────────────


_SYNTHETIC_READER = 'def reader():\n    return "MATCH (candidate)-[:EVIDENCE]->(other)"\n'


def test_guard_fires_on_a_synthetic_uncovered_reader() -> None:
    """The planted self-check: an uncovered relationship reader must be flagged."""
    expected = ["2: MATCH (candidate)-[:EVIDENCE]->(other)"]
    assert relationship_sites(_SYNTHETIC_READER) == expected
    uncovered = find_uncovered({"engine/planted_reader.py": _SYNTHETIC_READER}, ALLOWLIST)
    assert uncovered == {"engine/planted_reader.py": expected}


def test_guard_ignores_docstrings_comments_and_non_cypher_strings() -> None:
    """Only code string literals count: docstrings, comments and prose are not sites."""
    clean = (
        '"""A docstring: MATCH (a)-[:T]->(b)"""\n'
        "# a comment: MATCH (c)-[:T]->(d)\n"
        "def f() -> str:\n"
        '    return "no cypher here"\n'
    )
    assert relationship_sites(clean) == []


def test_guard_accepts_a_withdrawn_aware_reader() -> None:
    """A file that imports withdrawn_edges covers its relationship sites."""
    source = (
        "from engine.utils.withdrawn_edges import live_edge, withdrawn_edges_excluded\n"
        "\n"
        "def reader(domain_id: str) -> str:\n"
        "    live = withdrawn_edges_excluded(domain_id)\n"
        "    where = f'AND {live_edge()}' if live else ''\n"
        "    return f'MATCH (candidate)-[:EVIDENCE]->(other) {where}'\n"
    )
    assert relationship_sites(source), "the synthetic reader has a site to cover"
    assert find_uncovered({"engine/covered_reader.py": source}, ALLOWLIST) == {}


def test_guard_accepts_an_allowlisted_writer() -> None:
    """A relationship writer that is allowlisted passes."""
    source = 'def writer() -> str:\n    return "MERGE (a)-[:EVIDENCE]->(b)"\n'
    allowlist = {"engine/sync/writer.py": "a relationship-evidence writer, not a reader"}
    assert find_uncovered({"engine/sync/writer.py": source}, allowlist) == {}


# ── ExclusionGate reachability ───────────────────────────────────────────────

# The only importers of ``engine.gates.types.all_gates``; they are the dormant
# gate package and import nothing back into the runtime path.
_DORMANT_GATE_MODULES = frozenset(
    {
        "engine/gates/types/all_gates.py",
        "engine/gates/types/__init__.py",
        "engine/gates/registry.py",
    }
)


def _all_gates_importers(root: Path) -> set[str]:
    """Production sources that import ``engine.gates.registry`` or ``engine.gates.types``.

    Those two modules are the only importers of ``engine.gates.types.all_gates``,
    so a runtime import path to ``ExclusionGate`` exists iff one of them is
    imported by production code (``engine/`` or ``chassis/``) outside the three
    dormant gate files.
    """
    importers: set[str] = set()
    for base in ("engine", "chassis"):
        for path in sorted((root / base).rglob("*.py")):
            relative = path.relative_to(root).as_posix()
            if relative in _DORMANT_GATE_MODULES:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module in {
                    "engine.gates.registry",
                    "engine.gates.types",
                }:
                    importers.add(relative)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name in {"engine.gates.registry", "engine.gates.types"}:
                            importers.add(relative)
    return importers


def test_exclusion_gate_is_unreached_by_any_runtime_import_path() -> None:
    """Record whether ExclusionGate (engine/gates/types/all_gates.py) is reached at runtime.

    The runtime match pipeline compiles gates through ``GateCompiler``
    (``engine/gates/compiler.py``), which implements the exclusion predicate
    inline and applies the withdrawn-reader predicate (``live_edge``) itself; it
    never imports ``engine.gates.types.all_gates``. The only importers of
    ``all_gates`` are ``engine/gates/registry.py`` and
    ``engine/gates/types/__init__.py``, and no production module (``engine/`` +
    ``chassis/``) imports either of those, so ``ExclusionGate`` (and its
    ``compile``) is reached only by tests, never by a runtime import path. This
    assertion pins that finding: if a future runtime caller wires the registry
    in, this test fails and this docstring must be updated to name the new path.
    """
    importers = _all_gates_importers(ROOT)
    assert importers == set(), (
        "ExclusionGate is now reached at runtime via "
        f"{sorted(importers)} — update this docstring and the all_gates.py "
        "ALLOWLIST entry"
    )


# ── DOMAIN-SETTINGS: no direct read of a setting a domain may have for itself ─

# The setting's definition and its validators, and the one function everything else asks.
_DOMAIN_SETTING_OWNERS = frozenset({"engine/config/settings.py", "engine/config/domain_settings.py"})

# Files that read the process value on purpose, because no domain is at hand: {path: reason}. None does.
# An entry also belongs in docs/campaigns/L9-DOMAIN-INTELLIGENCE-EXPANSION-01/lanes/CEG-DOMAIN-SETTINGS.md.
PROCESS_VALUE_READERS: dict[str, str] = {}


def direct_reads(source: str) -> list[str]:
    """Line-numbered reads of a domain-scoped setting that bypass ``domain_setting``.

    An attribute of that name on any object (``settings.x``, ``_sg.x``), the name as a whole string
    (``getattr(settings, "x")``), or the environment variable's name anywhere but as the first argument
    of ``domain_setting``.
    """
    from engine.config.domain_settings import DOMAIN_SCOPED_SETTINGS

    fields = {name.lower() for name in DOMAIN_SCOPED_SETTINGS}
    tree = ast.parse(source)
    asked = {
        id(call.args[0])
        for call in ast.walk(tree)
        if isinstance(call, ast.Call) and ast.unparse(call.func).split(".")[-1] == "domain_setting" and call.args
    }
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in fields:
            found.append(f"{node.lineno}: .{node.attr}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in asked:
            if node.value.lower() in fields:
                found.append(f"{node.lineno}: {node.value!r}")
    return found


def test_no_module_reads_a_domain_scoped_setting_directly() -> None:
    """A direct read is the process value: wrong for a domain that has its own."""
    sources = engine_sources()
    for path in sorted((ROOT / "chassis").rglob("*.py")):
        sources[path.relative_to(ROOT).as_posix()] = path.read_text(encoding="utf-8")
    assert sources.keys() >= _DOMAIN_SETTING_OWNERS
    found = {
        relative: reads
        for relative, source in sources.items()
        if relative not in _DOMAIN_SETTING_OWNERS and (reads := direct_reads(source))
    }
    assert found.keys() == PROCESS_VALUE_READERS.keys(), (
        f"ask engine.config.domain_settings.domain_setting(name, domain_id) instead: {found}"
    )


def test_the_direct_read_guard_fires() -> None:
    planted = (
        "from engine.config.settings import settings as _s\n"
        "a = _s.relationship_withdrawal_enabled\n"
        'b = getattr(_s, "match_fact_status_enabled")\n'
        'c = os.environ["SYNC_STALE_ROW_GUARD_ENABLED"]\n'
        'd = domain_setting("WITHDRAWN_EDGES_EXCLUDED_ENABLED", spec.domain.id)\n'
    )
    assert [read.split(":")[0] for read in direct_reads(planted)] == ["2", "3", "4"]


def test_the_engine_asks_for_every_domain_scoped_setting() -> None:
    """Each of the four is read somewhere, so an unread name cannot sit in the closed list."""
    from engine.config.domain_settings import DOMAIN_SCOPED_SETTINGS

    asked = {
        call.args[0].value
        for relative, source in engine_sources().items()
        if relative not in _DOMAIN_SETTING_OWNERS
        for call in ast.walk(ast.parse(source))
        if isinstance(call, ast.Call)
        and ast.unparse(call.func) == "domain_setting"
        and call.args
        and isinstance(call.args[0], ast.Constant)
    }
    assert asked == set(DOMAIN_SCOPED_SETTINGS)
