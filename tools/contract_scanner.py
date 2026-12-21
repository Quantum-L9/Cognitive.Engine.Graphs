#!/usr/bin/env python3
"""
--- L9_META ---
l9_schema: 1
origin: l9-template
engine: graph
layer: [audit]
tags: [L9_TEMPLATE, audit, contracts]
owner: platform
status: active
--- /L9_META ---

L9 Contract Violation Scanner
Encodes the grep-able subset of the 24 contracts as regex rules; rules whose meaning
depends on call arguments or import structure (SEC-007, ARCH-001/002, DEL-001/002)
are evaluated on the module AST instead. Contracts without a
mechanical signature are verified by tests/contracts/, not here — see contracts/*.yaml
`verification.scanner_rules` for the authoritative rule-to-contract mapping.
Exit code 1 = violations found = commit/merge blocked.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.path_policy import PathPolicyError, resolve_root, resolve_under_root

CYPHER_SAFETY_MD = "CYPHER_SAFETY.md"
BANNED_PATTERNS_MD = "BANNED_PATTERNS.md"
SHARED_MODELS_MD = "SHARED_MODELS.md"
ENGINE_DIR = "engine/"
CONTRACT_SCANNER_PATH = "tools/contract_scanner.py"


@dataclass
class Violation:
    file: str
    line: int
    rule_id: str
    contract: str
    severity: str
    message: str
    remediation: str


def _rule(
    rule_id: str,
    contract: str,
    severity: str,
    pattern: str,
    message: str,
    *,
    remediation: str,
    include_dirs: list[str] | None = None,
    exclude_dirs: list[str] | None = None,
    ast_check: AstCheck | None = None,
    path_ast_check: PathAstCheck | None = None,
) -> dict[str, Any]:
    r: dict[str, Any] = {
        "id": rule_id,
        "contract": contract,
        "severity": severity,
        "pattern": pattern,
        "message": message,
        "remediation": remediation,
    }
    if include_dirs is not None:
        r["include_dirs"] = include_dirs
    if exclude_dirs is not None:
        r["exclude_dirs"] = exclude_dirs
    if ast_check is not None:
        r["ast_check"] = ast_check
    if path_ast_check is not None:
        r["path_ast_check"] = path_ast_check
    return r


# =============================================================================
# AST-evaluated rules
# =============================================================================
# An AST check receives the parsed module and returns the 1-based line numbers
# of its violations. Rules carrying one keep their regex ``pattern`` only as the
# fallback for a file that does not parse.

AstCheck = Callable[[ast.Module], list[int]]
# Same, for rules whose result also depends on the repo-relative path.
PathAstCheck = Callable[[ast.Module, str], list[int]]

_HTTP_METHODS = frozenset({"post", "get", "put", "delete", "patch"})
_SAFE_YAML_LOADERS = frozenset({"SafeLoader", "CSafeLoader"})


def _record_import_aliases(node: ast.AST, module: str, modules: set[str], members: dict[str, str]) -> None:
    if isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name == module:
                modules.add(alias.asname or module)
        return
    if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == module:
        for alias in node.names:
            members[alias.asname or alias.name] = alias.name


def _module_aliases(tree: ast.Module, module: str) -> tuple[set[str], dict[str, str]]:
    """Names bound to *module* itself, and ``{local_name: member}`` for ``from module import member``."""
    modules: set[str] = set()
    members: dict[str, str] = {}
    for node in ast.walk(tree):
        _record_import_aliases(node, module, modules, members)
    return modules, members


def _is_member_ref(node: ast.expr, modules: set[str], members: dict[str, str], wanted: frozenset[str]) -> bool:
    """``mod.<wanted>`` via a module alias, or a bare name imported from the module as one of *wanted*."""
    if isinstance(node, ast.Attribute):
        return isinstance(node.value, ast.Name) and node.value.id in modules and node.attr in wanted
    if isinstance(node, ast.Name):
        return members.get(node.id) in wanted
    return False


def _check_yaml_load(tree: ast.Module) -> list[int]:
    """SEC-007: yaml.load whose Loader is missing or not SafeLoader / CSafeLoader."""
    modules, members = _module_aliases(tree, "yaml")
    lines: list[int] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and _is_member_ref(node.func, modules, members, frozenset({"load"}))):
            continue
        loader = next((kw.value for kw in node.keywords if kw.arg == "Loader"), None)
        if loader is None and len(node.args) >= 2:  # yaml.load(stream, Loader)
            loader = node.args[1]
        if loader is None or not _is_member_ref(loader, modules, members, _SAFE_YAML_LOADERS):
            lines.append(node.lineno)
    return lines


# ERR-002 (ERROR_HANDLING.md, "swallowed exception"): a typed ``except`` whose
# body is nothing but ``pass``. Enforced in engine/ only (DEC-51). An
# intentional handler is exempted here, by (path, enclosing qualname,
# exception expression) so the key survives line moves, with its reason.
ERR_002_EXEMPTIONS: dict[tuple[str, str, str], str] = {
    ("engine/handlers.py", "_try_safe_literal", "ValueError"): (
        "float() is a parse probe: ValueError means 'not a numeric literal' and the function "
        "goes on to the quoted-string checks, which raise ValidationError on injection"
    ),
    ("engine/inference_rule_registry.py", "infer_icp_fit_score", "(TypeError, ValueError)"): (
        "a malformed optional firmographic signal (annual_revenue_usd) drops that one factor "
        "from the score instead of failing the whole scoring pass (documented at the handler)"
    ),
}


def swallowed_handlers(tree: ast.Module) -> list[tuple[str, str, int]]:
    """(enclosing qualname, exception expression, line) of every typed pass-only handler."""
    found: list[tuple[str, str, int]] = []

    def visit(node: ast.AST, scope: list[str]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                visit(child, [*scope, child.name])
                continue
            if (
                isinstance(child, ast.ExceptHandler)
                and child.type is not None
                and child.body
                and all(isinstance(stmt, ast.Pass) for stmt in child.body)
            ):
                found.append((".".join(scope) or "<module>", ast.unparse(child.type), child.lineno))
            visit(child, scope)

    visit(tree, [])
    return found


def _check_swallowed_exception(tree: ast.Module, rel_path: str) -> list[int]:
    return [
        line for qualname, exc, line in swallowed_handlers(tree) if (rel_path, qualname, exc) not in ERR_002_EXEMPTIONS
    ]


def _import_check(top_level: str) -> AstCheck:
    """Any absolute import whose top-level module is *top_level*."""

    def check(tree: ast.Module) -> list[int]:
        lines: list[int] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                if any(alias.name.split(".")[0] == top_level for alias in node.names):
                    lines.append(node.lineno)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                if node.module.split(".")[0] == top_level:
                    lines.append(node.lineno)
        return lines

    return check


_SCOPES = (
    ast.Module,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.Lambda,
    ast.ClassDef,
    ast.ListComp,
    ast.SetComp,
    ast.GeneratorExp,
    ast.DictComp,
)
_FUNCTION_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_BLOCK_FIELDS = ("body", "orelse", "finalbody")


@dataclass(frozen=True, eq=False)
class _NameBinding:
    """One binding of a name: whether it binds an HTTP client, and where it takes effect."""

    stmt: ast.AST | None  # None: a parameter, bound before the function body runs
    effect: tuple[int, int]
    is_client: bool
    foreign: bool = False  # made in another scope via ``global`` / ``nonlocal``: no flow information


def _end(node: ast.AST) -> tuple[int, int]:
    return (getattr(node, "end_lineno", None) or 0, getattr(node, "end_col_offset", None) or 0)


class _ClientNames:
    """Which name uses refer to an HTTP client object, by lexical scope and assignment flow.

    A use resolves to the nearest enclosing scope that binds the name (class
    bodies are not visible to their methods; ``global`` / ``nonlocal`` are
    honoured). In the binding scope itself the bindings that may reach the use
    are the last one that dominates it in its block plus any later
    (conditional) ones; a use is a client when any reaching binding is a client
    factory call. A use in a nested scope sees every binding of the enclosing
    scope. So a parameter, a rebinding to a non-HTTP value, or a same-named
    local in a sibling function is never a client.
    """

    def __init__(self, tree: ast.Module, is_factory: Callable[[ast.expr], bool]) -> None:
        self._parents: dict[ast.AST, ast.AST] = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                self._parents[child] = parent
        self._module = tree
        self._bindings: dict[ast.AST, dict[str, list[_NameBinding]]] = {}
        self._declared: dict[ast.AST, dict[str, str]] = {}  # scope -> {name: "global" | "nonlocal"}
        for node in ast.walk(tree):
            self._record_declaration(node)
        for node in ast.walk(tree):
            self._record_binding(node, is_factory)

    def _record_declaration(self, node: ast.AST) -> None:
        if not isinstance(node, ast.Global | ast.Nonlocal):
            return
        kind = "global" if isinstance(node, ast.Global) else "nonlocal"
        declared = self._declared.setdefault(self._scope_of(node), {})
        declared.update(dict.fromkeys(node.names, kind))

    def _record_binding(self, node: ast.AST, is_factory: Callable[[ast.expr], bool]) -> None:
        if isinstance(node, _FUNCTION_SCOPES):
            self._bind_params(node)
            return
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            self._bind_store(node, is_factory)

    def _bind_params(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> None:
        args = node.args
        for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
            if arg is not None:
                self._add(node, arg.arg, _NameBinding(None, (0, 0), is_client=False))

    def _scope_of(self, node: ast.AST) -> ast.AST:
        current = self._parents.get(node)
        while current is not None and not isinstance(current, _SCOPES):
            current = self._parents.get(current)
        return current if current is not None else self._module

    def _add(self, scope: ast.AST, name: str, binding: _NameBinding) -> None:
        self._bindings.setdefault(scope, {}).setdefault(name, []).append(binding)

    def _bind_store(self, target: ast.Name, is_factory: Callable[[ast.expr], bool]) -> None:
        parent = self._parents.get(target)
        if isinstance(parent, ast.AnnAssign) and parent.value is None:
            return  # a bare annotation declares, it does not bind
        stmt, effect, is_client = self._store_effect(target, parent, is_factory)
        scope = self._scope_of(target)
        declared = self._declared.get(scope, {}).get(target.id)
        if declared is None:
            self._add(scope, target.id, _NameBinding(stmt, effect, is_client))
            return
        owner = self._module if declared == "global" else self._enclosing(scope)
        self._add(owner or self._module, target.id, _NameBinding(stmt, effect, is_client, foreign=True))

    def _store_effect(
        self, target: ast.Name, parent: ast.AST | None, is_factory: Callable[[ast.expr], bool]
    ) -> tuple[ast.AST, tuple[int, int], bool]:
        if isinstance(parent, ast.Assign | ast.AnnAssign | ast.AugAssign):
            return self._assign_store_effect(target, parent, is_factory)
        if isinstance(parent, ast.withitem):
            stmt, effect = self._parents[parent], _end(parent.context_expr)
            is_client = parent.optional_vars is target and is_factory(parent.context_expr)
            return stmt, effect, is_client
        if isinstance(parent, ast.NamedExpr):
            return parent, _end(parent), is_factory(parent.value)
        return self._indirect_store_effect(target, parent)

    def _assign_store_effect(
        self,
        target: ast.Name,
        parent: ast.Assign | ast.AnnAssign | ast.AugAssign,
        is_factory: Callable[[ast.expr], bool],
    ) -> tuple[ast.AST, tuple[int, int], bool]:
        direct = target in parent.targets if isinstance(parent, ast.Assign) else parent.target is target
        is_client = direct and parent.value is not None and is_factory(parent.value)
        return parent, _end(parent), is_client

    def _indirect_store_effect(self, target: ast.Name, parent: ast.AST | None) -> tuple[ast.AST, tuple[int, int], bool]:
        # Tuple / starred targets, loop and comprehension targets: never a lone client binding.
        stmt: ast.AST = target
        effect = _end(target)
        node: ast.AST | None = parent
        while node is not None and not isinstance(node, ast.stmt | ast.comprehension):
            node = self._parents.get(node)
        if isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
            return node, _end(node.iter), False
        if node is not None:
            return node, _end(node), False
        return stmt, effect, False

    def _enclosing(self, scope: ast.AST) -> ast.AST | None:
        """The scope a nested scope's free names resolve in (skipping class bodies)."""
        if scope is self._module:
            return None
        current = self._scope_of(scope)
        while isinstance(current, ast.ClassDef):
            current = self._scope_of(current)
        return current

    def _resolve_scope(self, name: str, scope: ast.AST | None) -> ast.AST | None:
        while scope is not None:
            kind = self._declared.get(scope, {}).get(name)
            if kind == "global":
                return self._module
            if kind is None and name in self._bindings.get(scope, {}):
                return scope
            scope = self._enclosing(scope)
        return None

    def _ancestors(self, node: ast.AST):
        current = self._parents.get(node)
        while current is not None:
            yield current
            current = self._parents.get(current)

    def _dominates(self, binding: _NameBinding, use: ast.AST) -> bool:
        """Does *binding* execute unconditionally before *use* (an earlier statement of its block)?"""
        stmt = binding.stmt
        if stmt is None:
            return True  # a parameter is bound before the body runs
        if self._body_contains_use(stmt, use):
            return True
        return self._later_in_block(stmt, use)

    def _body_contains_use(self, stmt: ast.AST, use: ast.AST) -> bool:
        if not isinstance(stmt, ast.With | ast.AsyncWith | ast.For | ast.AsyncFor):
            return False
        return any(anc in stmt.body for anc in self._ancestors(use))

    def _later_in_block(self, stmt: ast.AST, use: ast.AST) -> bool:
        container = self._parents.get(stmt)
        for field in _BLOCK_FIELDS:
            block = getattr(container, field, None)
            if isinstance(block, list) and any(item is stmt for item in block):
                later = block[next(i for i, item in enumerate(block) if item is stmt) + 1 :]
                return any(any(anc is item for item in later) for anc in self._ancestors(use))
        return False

    def is_client(self, use: ast.Name) -> bool:
        use_scope = self._scope_of(use)
        def_scope = self._resolve_scope(use.id, use_scope)
        if def_scope is None:
            return False
        binds = self._bindings.get(def_scope, {}).get(use.id, [])
        if def_scope is not use_scope:
            return any(b.is_client for b in binds)  # closure / module global: no flow information
        return any(b.is_client for b in self._reaching_bindings(binds, use))

    def _reaching_bindings(self, binds: list[_NameBinding], use: ast.Name) -> list[_NameBinding]:
        pos = (use.lineno, use.col_offset)
        foreign = [b for b in binds if b.foreign]
        local = [b for b in binds if not b.foreign]
        preceding = [b for b in local if b.effect <= pos]
        reaching = local if not preceding else self._flow_reaching(preceding, use)
        return [*reaching, *foreign]

    def _flow_reaching(self, preceding: list[_NameBinding], use: ast.Name) -> list[_NameBinding]:
        dominating = [b for b in preceding if self._dominates(b, use)]
        if not dominating:
            return preceding
        last = max(dominating, key=lambda b: b.effect)
        return [b for b in preceding if b.effect >= last.effect]


def _attr_clients(tree: ast.Module, is_client_factory_call: Callable[[ast.expr], bool]) -> set[str]:
    attr_clients: set[str] = set()
    for node in ast.walk(tree):
        _record_attr_client(node, is_client_factory_call, attr_clients)
    return attr_clients


def _record_attr_client(
    node: ast.AST, is_client_factory_call: Callable[[ast.expr], bool], attr_clients: set[str]
) -> None:
    if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
        if is_client_factory_call(node.value):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            attr_clients.update(ast.unparse(t) for t in targets if not isinstance(t, ast.Name))
        return
    if isinstance(node, ast.With | ast.AsyncWith):
        for item in node.items:
            target = item.optional_vars
            if target is not None and not isinstance(target, ast.Name) and is_client_factory_call(item.context_expr):
                attr_clients.add(ast.unparse(target))


def _http_call_lines(
    tree: ast.Module,
    modules: set[str],
    members: dict[str, str],
    names: _ClientNames,
    attr_clients: set[str],
    *,
    is_client_factory_call: Callable[[ast.expr], bool],
) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_http_client_call(
            node, modules, members, names, attr_clients, is_client_factory_call=is_client_factory_call
        ):
            lines.append(node.lineno)
    return lines


def _is_http_client_call(
    node: ast.Call,
    modules: set[str],
    members: dict[str, str],
    names: _ClientNames,
    attr_clients: set[str],
    *,
    is_client_factory_call: Callable[[ast.expr], bool],
) -> bool:
    func = node.func
    if _is_member_ref(func, modules, members, _HTTP_METHODS):
        return True
    if not (isinstance(func, ast.Attribute) and func.attr in _HTTP_METHODS):
        return False
    receiver = func.value
    if isinstance(receiver, ast.Name):
        return names.is_client(receiver)
    return is_client_factory_call(receiver) or ast.unparse(receiver) in attr_clients


def _http_call_check(module: str, client_factories: frozenset[str]) -> AstCheck:
    """Raw HTTP via *module*: module-level calls, imported functions, and calls on client objects."""

    def check(tree: ast.Module) -> list[int]:
        modules, members = _module_aliases(tree, module)
        if not modules and not members:
            return []

        def is_client_factory_call(node: ast.expr) -> bool:
            return isinstance(node, ast.Call) and _is_member_ref(node.func, modules, members, client_factories)

        # Client-bound names are resolved by lexical scope and assignment flow
        # (``_ClientNames``); other client-bound expressions — object state such
        # as ``self.c = httpx.Client()`` — stay module-wide.
        names = _ClientNames(tree, is_client_factory_call)
        attr_clients = _attr_clients(tree, is_client_factory_call)
        return _http_call_lines(
            tree, modules, members, names, attr_clients, is_client_factory_call=is_client_factory_call
        )

    return check


RULES: list[dict] = [
    # -- CONTRACT 3: CYPHER_SAFETY.md --
    _rule(
        "SEC-001",
        CYPHER_SAFETY_MD,
        "CRITICAL",
        r'f["\'].*MATCH\s*\(.*\{[^$]',
        "Cypher label interpolation without sanitize_label()",
        remediation="Use sanitize_label() for labels, $param for values",
        # chassis/, tools/ and scripts/ build Cypher too; the pre-commit
        # check-cypher-interpolation hook scanned them, the CI scan did not.
        include_dirs=[ENGINE_DIR, "chassis/", "tools/", "scripts/"],
        exclude_dirs=[
            "engine/sync/generator.py",
            "engine/handlers.py",
            "engine/causal/causal_compiler.py",
            "engine/causal/attribution.py",
            "engine/compliance/pii.py",  # RU-066: GDPR subject property via sanitize_label()
        ],  # labels sanitized via sanitize_label()
    ),
    _rule(
        "SEC-002",
        CYPHER_SAFETY_MD,
        "CRITICAL",
        r"\beval\s*\(",
        "eval() is banned - code injection risk",
        remediation="Use operator dispatch table or ast.literal_eval()",
        exclude_dirs=["tests/", CONTRACT_SCANNER_PATH, "engine/utils/safe_eval.py"],  # AST-based; no eval()
    ),
    _rule(
        "SEC-003",
        CYPHER_SAFETY_MD,
        "CRITICAL",
        r"\bexec\s*\(",
        "exec() is banned - code injection risk",
        remediation="Remove entirely",
        exclude_dirs=["tests/", CONTRACT_SCANNER_PATH, "engine/security/"],
    ),
    _rule(
        "SEC-004",
        CYPHER_SAFETY_MD,
        "CRITICAL",
        r'f["\'].*LIMIT\s*\{',
        "LIMIT value interpolation - use $limit parameter",
        remediation="LIMIT $limit with params={'limit': n}",
    ),
    _rule(
        "SEC-005",
        BANNED_PATTERNS_MD,
        "CRITICAL",
        r'f["\'].*(?:SELECT|INSERT|UPDATE|DELETE)\s.*\{',
        "SQL string interpolation - use parameterized queries",
        remediation="Use $1/$2 placeholders or ORM",
    ),
    _rule(
        "SEC-006",
        BANNED_PATTERNS_MD,
        "CRITICAL",
        r"pickle\.loads?\s*\(",
        "pickle banned - deserialization attack vector",
        remediation="Use json.loads()",
    ),
    _rule(
        "SEC-007",
        BANNED_PATTERNS_MD,
        "CRITICAL",
        r"yaml\.load\s*\([^)]*\)\s*$",
        "yaml.load() without SafeLoader",
        remediation="yaml.safe_load()",
        ast_check=_check_yaml_load,
    ),
    # -- CONTRACT 4: ERROR_HANDLING.md --
    _rule(
        "ERR-001",
        "ERROR_HANDLING.md",
        "HIGH",
        r"except\s*:",
        "Bare except: clause",
        remediation="except SpecificError as e:",
        exclude_dirs=[CONTRACT_SCANNER_PATH],
    ),
    _rule(
        "ERR-002",
        "ERROR_HANDLING.md",
        "HIGH",
        r"^\s*except\s+[^:]+:\s*pass\s*(#.*)?$",  # fallback for unparsable files: one-line form only
        "Swallowed exception - except + pass",
        remediation="Log and re-raise, or add a reasoned ERR_002_EXEMPTIONS entry for an intentional case",
        include_dirs=[ENGINE_DIR],
        path_ast_check=_check_swallowed_exception,
    ),
    # -- CONTRACT 10: BANNED_PATTERNS.md (Architecture) --
    _rule(
        "ARCH-001",
        BANNED_PATTERNS_MD,
        "CRITICAL",
        r"from\s+fastapi\s+import",
        "FastAPI import in engine/ - chassis owns HTTP",
        remediation="Register handlers in engine/handlers.py",
        include_dirs=[ENGINE_DIR],
        ast_check=_import_check("fastapi"),
    ),
    _rule(
        "ARCH-002",
        BANNED_PATTERNS_MD,
        "CRITICAL",
        r"from\s+starlette\s+import",
        "Starlette import in engine/ - chassis owns middleware",
        remediation="Remove",
        include_dirs=[ENGINE_DIR],
        ast_check=_import_check("starlette"),
    ),
    _rule(
        "ARCH-003",
        BANNED_PATTERNS_MD,
        "CRITICAL",
        r"import\s+uvicorn",
        "uvicorn import in engine/ - chassis owns ASGI",
        remediation="Remove",
        include_dirs=[ENGINE_DIR],
    ),
    # -- CONTRACT 7: DEPENDENCY_INJECTION.md --
    _rule(
        "DI-001",
        "DEPENDENCY_INJECTION.md",
        "HIGH",
        r"from\s+fastapi\s+import\s+Depends",
        "FastAPI Depends in engine/ - chassis concern",
        remediation="Use init_dependencies() pattern",
        include_dirs=[ENGINE_DIR],
    ),
    # -- CONTRACT 12: DELEGATION_PROTOCOL.md --
    _rule(
        "DEL-001",
        "DELEGATION_PROTOCOL.md",
        "CRITICAL",
        r"httpx\.(post|get|put|delete|patch)\s*\(",
        "Raw HTTP to another node - use delegate_to_node()",
        remediation="from engine.packet.chassis_contract import delegate_to_node",
        include_dirs=[ENGINE_DIR],
        ast_check=_http_call_check("httpx", frozenset({"Client", "AsyncClient"})),
    ),
    _rule(
        "DEL-002",
        "DELEGATION_PROTOCOL.md",
        "CRITICAL",
        r"requests\.(post|get|put|delete|patch)\s*\(",
        "Raw HTTP via requests - use delegate_to_node()",
        remediation="from engine.packet.chassis_contract import delegate_to_node",
        include_dirs=[ENGINE_DIR],
        ast_check=_http_call_check("requests", frozenset({"Session", "session"})),
    ),
    # -- CONTRACT 19: MEMORY_SUBSTRATE_ACCESS.md --
    _rule(
        "MEM-001",
        "MEMORY_SUBSTRATE_ACCESS.md",
        "CRITICAL",
        r"INSERT\s+INTO\s+packetstore",
        "Direct write to packetstore - use ingest_packet()",
        remediation="Persist via engine.packet.packet_store, or delegate to the memory substrate node",
        include_dirs=[ENGINE_DIR],
    ),
    _rule(
        "MEM-002",
        "MEMORY_SUBSTRATE_ACCESS.md",
        "CRITICAL",
        r"INSERT\s+INTO\s+memory_embeddings",
        "Direct write to memory_embeddings - use ingest_packet()",
        remediation="Embeddings generated by LangGraph DAG",
        include_dirs=[ENGINE_DIR],
    ),
    # -- CONTRACT 20: SHARED_MODELS.md --
    _rule(
        "SHARED-001",
        SHARED_MODELS_MD,
        "HIGH",
        r"class\s+TransportPacket\s*\(",
        "Redefining TransportPacket - import the shared model",
        remediation="from constellation_node_sdk import TransportPacket",
        include_dirs=[ENGINE_DIR],
    ),
    _rule(
        "SHARED-002",
        SHARED_MODELS_MD,
        "HIGH",
        r"class\s+TenantContext\s*\(",
        "Redefining TenantContext - import the shared model",
        remediation="from constellation_node_sdk import TenantContext",
        include_dirs=[ENGINE_DIR],
    ),
    _rule(
        "SHARED-003",
        SHARED_MODELS_MD,
        "HIGH",
        r"class\s+ExecuteRequest\s*\(",
        "Redefining ExecuteRequest - the chassis owns this model",
        remediation="from chassis.chassis_app import ExecuteRequest",
        include_dirs=[ENGINE_DIR],
    ),
    # -- CONTRACT 18: OBSERVABILITY.md --
    _rule(
        "OBS-001",
        "OBSERVABILITY.md",
        "HIGH",
        r"structlog\.configure\s*\(",
        "Configuring structlog in engine - chassis does this",
        remediation="Use logging.getLogger(__name__)",
        include_dirs=[ENGINE_DIR],
    ),
    _rule(
        "OBS-002",
        "OBSERVABILITY.md",
        "HIGH",
        r"logging\.basicConfig\s*\(",
        "Configuring logging in engine - chassis does this",
        remediation="Use logging.getLogger(__name__) only",
        include_dirs=[ENGINE_DIR],
    ),
    # -- CONTRACT 6: PYDANTIC_YAML_MAPPING.md --
    _rule(
        "NAME-001",
        "PYDANTIC_YAML_MAPPING.md",
        "HIGH",
        r"Field\s*\(\s*alias\s*=",
        "Pydantic Field alias banned - snake_case everywhere",
        remediation="Remove alias, use snake_case matching YAML key",
        include_dirs=[ENGINE_DIR],
    ),
    # -- CONTRACT 13: PACKET_TYPE_REGISTRY.md --
    _rule(
        "PKT-001",
        "PACKET_TYPE_REGISTRY.md",
        "HIGH",
        r'packet_type\s*[=:]\s*["\'][A-Z]',
        "Uppercase packet_type - must be lowercase snake_case",
        remediation="Check PACKET_TYPE_REGISTRY.md",
    ),
    # -- CONTRACT 17: zero-stub protocol (TEST_PATTERNS.md / BANNED_PATTERNS.md) --
    # Scoped to engine/: abstract-base-class methods in chassis/ legitimately raise
    # NotImplementedError as their contract.
    _rule(
        "STUB-001",
        BANNED_PATTERNS_MD,
        "CRITICAL",
        r"raise\s+NotImplementedError",
        "Stub in engine/ - unimplemented code path",
        remediation="Ship the implementation or record the gap in DEFERRED.md",
        include_dirs=[ENGINE_DIR],
    ),
    _rule(
        "STUB-002",
        BANNED_PATTERNS_MD,
        "HIGH",
        r"#\s*TODO\b",
        "TODO comment in engine/ - deferred work must be tracked, not inlined",
        remediation="Implement it now or add an entry to DEFERRED.md and drop the comment",
        include_dirs=[ENGINE_DIR],
    ),
    _rule(
        "STUB-003",
        BANNED_PATTERNS_MD,
        "HIGH",
        r"#\s*(?:PLACEHOLDER|FIXME|XXX)\b",
        "PLACEHOLDER/FIXME comment in engine/ - deferred work must be tracked, not inlined",
        remediation="Implement it now or add an entry to DEFERRED.md and drop the comment",
        include_dirs=[ENGINE_DIR],
    ),
    # -- CONTRACT 05: ENV_VARS.md --
    _rule(
        "ENV-001",
        "ENV_VARS.md",
        "MEDIUM",
        r'os\.environ\[["\']?(?:NEO4J_URI|NEO4J_URL|DATABASE_URL|REDIS_HOST|API_KEY)["\']?\]',
        "Non-standard env var name",
        remediation="Use L9_* or ENGINE_* prefix per ENV_VARS.md",
    ),
]

SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2}


def _path_matches_rule(file_path: Path, rule: dict) -> bool:
    path_str = str(file_path) + "/"
    if include_dirs := rule.get("include_dirs"):
        if not any(path_str.startswith(d) for d in include_dirs):
            return False
    if exclude_dirs := rule.get("exclude_dirs"):
        if any(path_str.startswith(d) for d in exclude_dirs):
            return False
    return True


def _rel_str(file_path: Path, root: Path) -> str:
    # Handle both absolute and relative paths
    try:
        abs_path = file_path.resolve()
        abs_root = root.resolve()
        rel = abs_path.relative_to(abs_root)
    except ValueError:
        # Path is already relative or not under root
        rel = file_path
    return str(rel).replace("\\", "/")


def _parse_module(content: str) -> ast.Module | None:
    try:
        return ast.parse(content)
    except (SyntaxError, ValueError):
        return None  # unparsable: AST rules fall back to their line regex


def _regex_hit_lines(content: str, pattern: str) -> list[int] | None:
    try:
        pat = re.compile(pattern, re.MULTILINE | re.DOTALL)
    except re.error:
        return None
    return [i for i, line in enumerate(content.splitlines(), start=1) if pat.search(line)]


def _rule_hit_lines(rule: dict, content: str, rel_str: str, tree: ast.Module | None) -> list[int] | None:
    ast_check = rule.get("ast_check")
    path_ast_check = rule.get("path_ast_check")
    if ast_check is not None and tree is not None:
        return sorted(set(ast_check(tree)))
    if path_ast_check is not None and tree is not None:
        return sorted(set(path_ast_check(tree, rel_str)))
    return _regex_hit_lines(content, rule["pattern"])


def _rule_violations(rule: dict, rel_str: str, hit_lines: list[int]) -> list[Violation]:
    return [
        Violation(
            file=rel_str,
            line=i,
            rule_id=rule["id"],
            contract=rule["contract"],
            severity=rule["severity"],
            message=rule["message"],
            remediation=rule["remediation"],
        )
        for i in hit_lines
    ]


def scan_file(file_path: Path, content: str, root: Path) -> list[Violation]:
    violations: list[Violation] = []
    rel_str = _rel_str(file_path, root)

    tree: ast.Module | None = None
    parsed = False

    for rule in RULES:
        if not _path_matches_rule(Path(rel_str), rule):
            continue
        ast_check = rule.get("ast_check")
        path_ast_check = rule.get("path_ast_check")
        if (ast_check is not None or path_ast_check is not None) and not parsed:
            parsed = True
            tree = _parse_module(content)
        hit_lines = _rule_hit_lines(rule, content, rel_str, tree)
        if hit_lines is None:
            continue
        violations.extend(_rule_violations(rule, rel_str, hit_lines))
    return violations


def _git_python_files(root: Path) -> list[Path] | None:
    """Python files git considers repository source: tracked, plus untracked
    files that are not ignored. ``None`` when ``root`` is not a git work tree.

    A blind ``rglob`` also scanned gitignored runtime state: central CI
    (``Analyze (central Core)``) provisions the l9-ci-sdk checkout at
    ``.l9/runtime/sdk/source`` inside the workspace, and that checkout's own
    rule fixtures (deliberate ``exec()`` samples) failed ``make validate`` as
    if they were CEG code.
    """
    try:
        proc = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.py"],
            cwd=root,
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return [root / rel for rel in proc.stdout.decode("utf-8", "surrogateescape").split("\0") if rel]


def _precommit_paths(raw_paths: list[str], root: Path, skip_dirs: set[str]) -> list[Path] | int:
    # Pre-commit passes filenames
    paths: list[Path] = []
    for raw_path in (Path(p) for p in raw_paths):
        if raw_path.suffix != ".py" or any(part in skip_dirs for part in raw_path.parts):
            continue
        try:
            paths.append(resolve_under_root(raw_path, root, option="pre-commit Python file"))
        except PathPolicyError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
    return paths


def _discovered_paths(root: Path, skip_dirs: set[str]) -> list[Path]:
    paths: list[Path] = []
    discovered = _git_python_files(root)
    for discovered_path in discovered if discovered is not None else root.rglob("*.py"):
        if any(part in skip_dirs for part in discovered_path.parts):
            continue
        try:
            paths.append(resolve_under_root(discovered_path, root, option="discovered Python file"))
        except PathPolicyError:
            continue
    return paths


def _scan_paths(paths: list[Path], root: Path) -> list[Violation]:
    all_violations: list[Violation] = []
    for path in paths:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        all_violations.extend(scan_file(path, text, root))
    all_violations.sort(key=lambda v: (SEVERITY_ORDER.get(v.severity, 99), v.file, v.line))
    return all_violations


def _print_violations(all_violations: list[Violation]) -> int:
    if not all_violations:
        print("L9 contract scan: no violations.")
        return 0

    print("L9 Contract Violations (commit/merge blocked):\n", file=sys.stderr)
    for v in all_violations:
        print(
            f"  [{v.rule_id}] {v.file}:{v.line} ({v.severity})\n    {v.message}\n    → {v.remediation}\n",
            file=sys.stderr,
        )
    print(
        f"Total: {len(all_violations)} violation(s). Fix before committing.",
        file=sys.stderr,
    )
    return 1


def main() -> int:
    root = resolve_root(Path.cwd())
    skip_dirs = {".venv", "venv", "__pycache__", ".git", "site-packages"}
    if len(sys.argv) > 1:
        paths = _precommit_paths(sys.argv[1:], root, skip_dirs)
        if isinstance(paths, int):
            return paths
    else:
        paths = _discovered_paths(root, skip_dirs)
    return _print_violations(_scan_paths(paths, root))


if __name__ == "__main__":
    sys.exit(main())
