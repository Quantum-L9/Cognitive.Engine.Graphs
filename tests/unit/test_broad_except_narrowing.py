"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [tests]
tags: [tests, auditors, auth, exceptions]
owner: engine-team
status: active
--- /L9_META ---

Narrowed exception handlers under tools/ and chassis/ (CEG #642, EXCEPTS-TOOLS).

Each site used to catch ``Exception``. For every site these tests show both
halves of the narrowing: every failure the site could meet is still caught
(an unreadable or unparsable source is skipped; a malformed token decodes to
``{}``), and an exception outside that set now propagates instead of being
swallowed.
"""

from __future__ import annotations

import ast
import base64
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from chassis.auth import auth
from tools.auditors import log_safety, query_performance, test_quality
from tools.auditors.base import UNREADABLE_SOURCE
from tools.auditors.log_safety import LogSafetyAuditor
from tools.auditors.query_performance import QueryPerformanceAuditor
from tools.auditors.test_quality import TestQualityAuditor

pytestmark = pytest.mark.unit

_DEEP_UNARY = "x = " + "-" * 1_000_000 + "1\n"


def _bad_sources(root: Path, prefix: str = "") -> list[Path]:
    """One file per failure a source read and parse can meet; all named like Python sources."""
    root.mkdir(parents=True, exist_ok=True)
    directory = root / f"{prefix}dir.py"
    directory.mkdir()
    files = {
        f"{prefix}bad_utf8.py": b"\xff\xfe not utf-8\n",
        f"{prefix}syntax.py": b"def broken(:\n",
        f"{prefix}null_byte.py": b"x = 1\x00\n",
        f"{prefix}indent.py": b"def f():\nreturn 1\n",
        f"{prefix}deep.py": _DEEP_UNARY.encode(),
    }
    paths = [directory]
    for name, data in files.items():
        path = root / name
        path.write_bytes(data)
        paths.append(path)
    return paths


def _read_and_parse(path: Path) -> ast.AST:
    """The read-and-parse every narrowed auditor site performs."""
    with path.open() as f:
        return ast.parse(f.read())


def _raise(exc: BaseException) -> Any:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise exc

    return boom


# ── tools/auditors/base.py ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (b"\xff\xfe", UnicodeDecodeError),
        (b"def broken(:\n", SyntaxError),
        (b"x = 1\x00\n", SyntaxError),
        (_DEEP_UNARY.encode(), MemoryError),
    ],
)
def test_unreadable_source_covers_what_read_and_parse_raise(tmp_path: Path, source: bytes, expected: type) -> None:
    path = tmp_path / "probe.py"
    path.write_bytes(source)
    with pytest.raises(expected) as caught:
        _read_and_parse(path)
    assert isinstance(caught.value, UNREADABLE_SOURCE)


def test_unreadable_source_covers_a_directory(tmp_path: Path) -> None:
    with pytest.raises(OSError) as caught:
        (tmp_path).open()
    assert isinstance(caught.value, UNREADABLE_SOURCE)


def test_unreadable_source_is_not_a_catch_all() -> None:
    assert not issubclass(RuntimeError, UNREADABLE_SOURCE)
    assert not issubclass(KeyError, UNREADABLE_SOURCE)
    assert Exception not in UNREADABLE_SOURCE


# ── tools/auditors/log_safety.py ──────────────────────────────────────────


def test_log_safety_skips_unreadable_sources(tmp_path: Path) -> None:
    result = LogSafetyAuditor().scan(_bad_sources(tmp_path), tmp_path)
    assert result.findings == []


def test_log_safety_propagates_an_unexpected_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "ok.py"
    source.write_text("x = 1\n")
    monkeypatch.setattr(log_safety, "open", _raise(RuntimeError("auditor defect")), raising=False)
    _s5778_arg6 = LogSafetyAuditor()
    with pytest.raises(RuntimeError, match="auditor defect"):
        _s5778_arg6.scan([source], tmp_path)


# ── tools/auditors/query_performance.py ───────────────────────────────────


def test_query_performance_skips_unreadable_sources(tmp_path: Path) -> None:
    result = QueryPerformanceAuditor().scan(_bad_sources(tmp_path), tmp_path)
    assert result.findings == []


def test_query_performance_propagates_an_unexpected_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "ok.py"
    source.write_text("x = 1\n")
    monkeypatch.setattr(query_performance.ast, "parse", _raise(RuntimeError("auditor defect")))
    _s5778_arg5 = QueryPerformanceAuditor()
    with pytest.raises(RuntimeError, match="auditor defect"):
        _s5778_arg5.scan([source], tmp_path)


# ── tools/auditors/test_quality.py (four sites) ───────────────────────────


def test_handler_actions_skips_unreadable_handlers(tmp_path: Path) -> None:
    engine = tmp_path / "engine"
    _bad_sources(engine, prefix="handlers_")
    (engine / "handlers.py").write_text("def handle_match():\n    return 1\n")
    assert test_quality._handler_actions(engine) == {"handle_match"}


def test_handler_actions_propagates_an_unexpected_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine = tmp_path / "engine"
    engine.mkdir()
    (engine / "handlers.py").write_text("def handle_match():\n    return 1\n")
    monkeypatch.setattr(test_quality.ast, "parse", _raise(RuntimeError("auditor defect")))
    with pytest.raises(RuntimeError, match="auditor defect"):
        test_quality._handler_actions(engine)


def test_tested_handlers_skips_unreadable_tests(tmp_path: Path) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_dir.py").mkdir()
    (tests / "test_bad_utf8.py").write_bytes(b"\xff\xfe handle_lost\n")
    (tests / "test_match.py").write_text("handle_match()\n")
    assert test_quality._tested_handlers(tests) == {"handle_match"}


def test_tested_handlers_propagates_an_unexpected_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_match.py").write_text("handle_match()\n")
    monkeypatch.setattr(Path, "open", _raise(RuntimeError("auditor defect")))
    with pytest.raises(RuntimeError, match="auditor defect"):
        test_quality._tested_handlers(tests)


def test_test_quality_scan_skips_unreadable_test_files(tmp_path: Path) -> None:
    files = _bad_sources(tmp_path / "tests", prefix="test_")
    result = TestQualityAuditor().scan(files, tmp_path)
    assert result.findings == []


def test_test_quality_scan_propagates_an_unexpected_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tests = tmp_path / "tests"
    tests.mkdir()
    source = tests / "test_ok.py"
    source.write_text("def test_ok():\n    assert True\n")
    monkeypatch.setattr(test_quality.ast, "parse", _raise(RuntimeError("auditor defect")))
    _s5778_arg4 = TestQualityAuditor()
    with pytest.raises(RuntimeError, match="auditor defect"):
        _s5778_arg4.scan([source], tmp_path)


def test_conftest_check_skips_an_unreadable_conftest(tmp_path: Path) -> None:
    """scan() routes conftest.py to _check_conftest; an unreadable one adds nothing."""
    conftest = tmp_path / "conftest.py"
    conftest.write_bytes(b"\xff\xfe not utf-8\n")
    assert TestQualityAuditor().scan([conftest], tmp_path).findings == []


def test_conftest_check_propagates_an_unexpected_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    conftest = tmp_path / "conftest.py"
    conftest.write_text("x = 1\n")
    monkeypatch.setattr(Path, "open", _raise(RuntimeError("auditor defect")))
    _s5778_arg3 = TestQualityAuditor()
    with pytest.raises(RuntimeError, match="auditor defect"):
        _s5778_arg3.scan([conftest], tmp_path)


# ── tools/audit_engine.py (optional PyYAML import) ───────────────────────


def _load_audit_engine(name: str) -> Any:
    path = Path(__file__).resolve().parents[2] / "tools" / "audit_engine.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_audit_engine_runs_without_pyyaml(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "yaml", None)  # import yaml raises ImportError
    module = _load_audit_engine("_audit_engine_without_yaml")
    assert module.yaml is None
    _s5778_arg2 = Path("unused.yaml")
    with pytest.raises(RuntimeError, match="PyYAML not installed"):
        module.load_yaml(_s5778_arg2)


def test_audit_engine_propagates_a_broken_pyyaml(monkeypatch: pytest.MonkeyPatch) -> None:
    class _BrokenFinder:
        @staticmethod
        def find_spec(fullname: str, *_args: Any, **_kwargs: Any) -> None:  # None: not this finder's module
            if fullname == "yaml":
                raise RuntimeError("broken yaml install")

    monkeypatch.delitem(sys.modules, "yaml", raising=False)
    monkeypatch.setattr(sys, "meta_path", [_BrokenFinder(), *sys.meta_path])
    with pytest.raises(RuntimeError, match="broken yaml install"):
        _load_audit_engine("_audit_engine_broken_yaml")


# ── chassis/auth/auth.py (_decode_jwt_payload) ───────────────────────────


def _token(payload: bytes) -> str:
    segment = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    return f"header.{segment}.signature"


@pytest.mark.parametrize(
    "token",
    [
        "header.a.signature",  # binascii.Error: one base64 character
        "header.é.signature",  # ValueError: non-ASCII str
        _token(b"\xff\xfe\x00"),  # UnicodeDecodeError
        _token(b"not json"),  # JSONDecodeError
        _token(b"[" * 200_000 + b"]" * 200_000),  # RecursionError
    ],
    ids=["bad-base64", "non-ascii", "non-utf8", "non-json", "deeply-nested"],
)
def test_malformed_claims_decode_to_empty(token: str) -> None:
    assert auth._decode_jwt_payload(token) == {}


def test_well_formed_claims_still_decode() -> None:
    assert auth._decode_jwt_payload(_token(json.dumps({"sub": "tenant-a"}).encode())) == {"sub": "tenant-a"}


def test_claims_decode_propagates_an_unexpected_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth.json, "loads", _raise(RuntimeError("decoder defect")))
    _s5778_arg1 = _token(b"{}")
    with pytest.raises(RuntimeError, match="decoder defect"):
        auth._decode_jwt_payload(_s5778_arg1)
