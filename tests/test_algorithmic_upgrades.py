"""
Tests for the algorithmic upgrade PR:
  - engine/packet/packet_store.py (unit-level, no DB)
  - engine/security/P2_9_llm_schemas.py (unit-level, no LLM)
  - chassis/audit.py (PostgresSink, LogSink)
"""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from chassis.audit import (
    AuditAction,
    AuditEntry,
    AuditLogger,
    AuditSink,
    LogSink,
    PostgresSink,
)
from engine.packet.packet_store import PacketStore
from engine.security.P2_9_llm_schemas import (
    CypherQueryOutput,
    ValidatedLLMClient,
    validate_llm_json,
)

pytestmark = pytest.mark.unit


# ── PacketStore (unit-level, no DB) ──────────────────────────


class TestPacketStoreDisabled:
    """Test PacketStore behavior when PACKET_STORE_ENABLED=false (the default until #977)."""

    def test_persist_is_noop_when_disabled(self, monkeypatch):
        pools = MagicMock()
        monkeypatch.setattr("engine.packet.packet_store._PACKET_STORE_ENABLED", False)
        monkeypatch.setattr("engine.packet.packet_store._pool_manager", pools)
        store = PacketStore()
        # Should not raise, just log debug
        asyncio.run(store.persist(MagicMock(), MagicMock()))
        pools.get_pool.assert_not_called()


# ── LLM Client (unit-level, no LLM) ─────────────────────────


class TestValidateLlmJson:
    def test_valid_json(self):
        raw = json.dumps(
            {
                "cypher_query": "MATCH (n) RETURN n LIMIT 10",
                "parameters": {},
                "explanation": "Returns first 10 nodes",
                "confidence": 0.9,
            }
        )
        result = validate_llm_json(raw, CypherQueryOutput)
        assert isinstance(result, CypherQueryOutput)
        assert result.confidence == 0.9

    def test_invalid_json(self):
        # Malformed JSON is rejected before schema validation and surfaces as a
        # ValueError. (Schema-shape failures raise pydantic ValidationError via
        # model_validate instead — see test_destructive_cypher_rejected.)
        with pytest.raises(ValueError, match="invalid JSON"):
            validate_llm_json("not json", CypherQueryOutput)

    def test_destructive_cypher_rejected(self):
        raw = json.dumps(
            {
                "cypher_query": "MATCH (n) DELETE n",
                "parameters": {},
                "explanation": "Delete all",
                "confidence": 0.5,
            }
        )
        with pytest.raises(ValidationError, match="Destructive keyword rejected"):
            validate_llm_json(raw, CypherQueryOutput)


class TestCypherQueryOutputReadOnly:
    """RU-073 / CEG-COR-120: generated Cypher is read-only, matched by whole keyword."""

    @staticmethod
    def _raw(query: str) -> str:
        return json.dumps({"cypher_query": query, "parameters": {}, "explanation": "generated", "confidence": 0.5})

    @pytest.mark.parametrize(
        "query",
        [
            "MATCH (n) SET n.flag = true RETURN n",
            "CREATE (n:Facility {id: 1}) RETURN n",
            "MERGE (n:Facility {id: 1}) RETURN n",
            "LOAD CSV FROM 'file:///x.csv' AS row RETURN row",
            "MATCH (n) FOREACH (x IN [1] | SET n.a = x) RETURN n",
            "CALL apoc.periodic.iterate('MATCH (n) RETURN n', 'DELETE n', {})",
            "MATCH (n) REMOVE n.a RETURN n",
            "match (n) detach  delete n",
            "MATCH (n) DROP INDEX x",
        ],
    )
    def test_write_and_admin_clauses_rejected(self, query: str) -> None:
        _s5778_arg4 = self._raw(query)
        with pytest.raises(ValidationError, match="Destructive keyword rejected"):
            validate_llm_json(_s5778_arg4, CypherQueryOutput)

    @pytest.mark.parametrize(
        "query",
        [
            "MATCH (n) WHERE n.deleted_at IS NULL RETURN n",
            "MATCH (n) WHERE n.created_by = $u RETURN n.settings, n.callsign",
        ],
    )
    def test_identifiers_containing_keywords_accepted(self, query: str) -> None:
        assert validate_llm_json(self._raw(query), CypherQueryOutput).cypher_query == query


class TestCypherQueryOutputLexicalContext:
    """RU-073 follow-up: keywords inside literals, comments, parameter and
    property names are not clauses; real clauses around them still are."""

    @staticmethod
    def _raw(query: str) -> str:
        return json.dumps({"cypher_query": query, "parameters": {}, "explanation": "generated", "confidence": 0.5})

    @pytest.mark.parametrize(
        "query",
        [
            "MATCH (n) WHERE n.status = $set RETURN n",
            "MATCH (n) WHERE n.status = 'CREATE' RETURN n",
            'MATCH (n) WHERE n.action IN ["DELETE", "MERGE"] RETURN n',
            "MATCH (n) RETURN n.set, n.merge, n {.call}",
            "MATCH (n) // create a report\nRETURN n",
            "MATCH (n) /* merge later */ RETURN n",
            "MATCH (n:`Create`) RETURN n",
        ],
    )
    def test_non_clause_keywords_accepted(self, query: str) -> None:
        assert validate_llm_json(self._raw(query), CypherQueryOutput).cypher_query == query

    @pytest.mark.parametrize(
        "query",
        [
            "MATCH (n) WHERE n.x = 'a' CREATE (m) RETURN m",
            "MATCH (n) WHERE n.x = 'it\\'s' CREATE (m) RETURN m",
            'MATCH (n) WHERE n.x = "a" SET n.y = 1 RETURN n',
            "MATCH (n) WHERE n.x = 'unterminated CREATE (m) RETURN m",
            "MATCH (n) /* unterminated CREATE (m) RETURN m",
            "MATCH (n) // comment\rCREATE (m) RETURN m",
            "MATCH (n) // comment\u2028CREATE (m) RETURN m",
            "MATCH (n) RETURN n.x AS `a``b` CREATE (m)",
            "MATCH (n) WITH n /* c */ DETACH DELETE n",
            "MATCH (n) SET n.x = $set RETURN n",
            "LOAD/**/CSV FROM 'https://example.com/x.csv' AS row RETURN row",
        ],
    )
    def test_real_clauses_still_rejected(self, query: str) -> None:
        _s5778_arg3 = self._raw(query)
        with pytest.raises(ValidationError, match="Destructive keyword rejected"):
            validate_llm_json(_s5778_arg3, CypherQueryOutput)


class TestValidatedLLMClientNoProvider:
    """Test that the client raises FeatureNotEnabled when no API key is set."""

    def test_call_without_api_key_raises(self, monkeypatch):
        # Ensure no API key is set for this test (auto-restored by monkeypatch)
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)

        from engine.security.P2_9_llm_schemas import _LLMBackend

        backend = _LLMBackend()
        backend._client = None  # Force re-init
        with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
            backend._ensure_client("gpt-4-turbo")

    def test_non_numeric_temperature_names_the_variable(self, monkeypatch):
        monkeypatch.setenv("LLM_TEMPERATURE", "warm")

        from engine.security.P2_9_llm_schemas import _LLMBackend

        with pytest.raises(ValueError, match="LLM_TEMPERATURE must be a number"):
            _LLMBackend()

    def test_generate_cypher_unsupported_language(self):
        client = ValidatedLLMClient()
        with pytest.raises(ValueError, match="Unsupported language"):
            client.generate_code("hello", language="brainfuck")


# ── Audit Sinks ──────────────────────────────────────────────


class TestLogSink:
    def test_write_batch(self):
        sink = LogSink()
        entries = [
            AuditEntry(
                action=AuditAction.ACCESS,
                actor="test_user",
                tenant="test_tenant",
            ),
            AuditEntry(
                action=AuditAction.MUTATION,
                actor="test_user",
                tenant="test_tenant",
            ),
        ]
        count = asyncio.run(sink.write_batch(entries))
        assert count == 2

    def test_write_empty_batch(self):
        sink = LogSink()
        count = asyncio.run(sink.write_batch([]))
        assert count == 0


class TestPostgresSink:
    def test_write_batch_calls_executemany(self):
        mock_pool = MagicMock()
        mock_conn = AsyncMock()
        mock_pool.acquire.return_value.__aenter__ = AsyncMock(return_value=mock_conn)
        mock_pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)

        sink = PostgresSink(mock_pool)
        entries = [
            AuditEntry(
                action=AuditAction.ACCESS,
                actor="test_user",
                tenant="test_tenant",
            ),
        ]
        count = asyncio.run(sink.write_batch(entries))
        assert count == 1
        mock_conn.executemany.assert_called_once()

    def test_write_empty_batch_skips_db(self):
        mock_pool = MagicMock()
        sink = PostgresSink(mock_pool)
        count = asyncio.run(sink.write_batch([]))
        assert count == 0
        mock_pool.acquire.assert_not_called()


class TestAuditLoggerWithSink:
    def test_flush_to_log_sink(self):
        sink = LogSink()
        audit_logger = AuditLogger(sinks=[sink])
        audit_logger.log(AuditAction.ACCESS, actor="user1", tenant="t1")
        audit_logger.log(AuditAction.MUTATION, actor="user2", tenant="t2")
        assert audit_logger.buffer_count == 2
        count = asyncio.run(audit_logger.flush())
        assert count == 2
        assert audit_logger.buffer_count == 0


class _RecordingSink(AuditSink):
    def __init__(self) -> None:
        self.ids: list[str] = []

    async def write_batch(self, entries: list[AuditEntry]) -> int:
        self.ids.extend(e.audit_id for e in entries)
        return len(entries)


class _FailOnceSink(_RecordingSink):
    def __init__(self) -> None:
        super().__init__()
        self.failed = False

    async def write_batch(self, entries: list[AuditEntry]) -> int:
        if not self.failed:
            self.failed = True
            msg = "sink unavailable"
            raise RuntimeError(msg)
        return await super().write_batch(entries)


class TestAuditLoggerDelivery:
    """RU-085 / RG-114: per-sink retry, bounded buffer, no lost concurrent entry."""

    def test_retry_goes_only_to_the_failed_sink(self):
        healthy, flaky = _RecordingSink(), _FailOnceSink()
        audit_logger = AuditLogger(sinks=[healthy, flaky])
        entry = audit_logger.log(AuditAction.ACCESS, actor="user1", tenant="t1")

        _s5778_arg2 = audit_logger.flush()
        with pytest.raises(RuntimeError, match="sink unavailable"):
            asyncio.run(_s5778_arg2)
        assert audit_logger.buffer_count == 1  # still owed to the failed sink
        asyncio.run(audit_logger.flush())

        assert healthy.ids == [entry.audit_id]  # exactly once across both flushes
        assert flaky.ids == [entry.audit_id]
        assert audit_logger.buffer_count == 0

    def test_failed_sink_does_not_starve_later_sinks(self):
        flaky, healthy = _FailOnceSink(), _RecordingSink()
        audit_logger = AuditLogger(sinks=[flaky, healthy])
        entry = audit_logger.log(AuditAction.QUERY, actor="user1", tenant="t1")

        _s5778_arg1 = audit_logger.flush()
        with pytest.raises(RuntimeError):
            asyncio.run(_s5778_arg1)
        assert healthy.ids == [entry.audit_id]
        asyncio.run(audit_logger.flush())
        assert healthy.ids == [entry.audit_id]
        assert flaky.ids == [entry.audit_id]

    def test_buffer_size_is_enforced_drop_oldest(self, caplog: pytest.LogCaptureFixture):
        sink = _RecordingSink()
        audit_logger = AuditLogger(buffer_size=3, sinks=[sink])
        entries = [audit_logger.log(AuditAction.ACCESS, actor=f"u{i}", tenant="t1") for i in range(10)]

        assert audit_logger.buffer_count <= 3
        assert audit_logger.dropped_count == 7
        assert "dropped" in caplog.text
        asyncio.run(audit_logger.flush())
        assert sink.ids == [e.audit_id for e in entries[-3:]]  # the newest survive

    def test_entry_logged_during_flush_is_not_lost(self):
        """Port of r2_audit.py scenario C: a worker-thread log() races flush()."""
        sink = _RecordingSink()
        audit_logger = AuditLogger(sinks=[sink])
        audit_logger.log(AuditAction.ACCESS, actor="first", tenant="t1")
        raced: list[AuditEntry] = []
        workers: list[threading.Thread] = []

        class _RacingList(list):
            """Logs from another thread right after flush finishes reading the buffer.

            That is the window between the snapshot and the reset. A log()
            that lands there must end up in the next batch, not be discarded.
            """

            def __iter__(self) -> Any:
                yield from list.__iter__(self)
                if not workers:
                    worker = threading.Thread(
                        target=lambda: raced.append(audit_logger.log(AuditAction.SYNC, actor="racer", tenant="t1"))
                    )
                    workers.append(worker)
                    worker.start()
                    worker.join(timeout=0.2)  # blocks while flush holds the buffer lock

        audit_logger._buffer = _RacingList(audit_logger._buffer)
        asyncio.run(audit_logger.flush())
        workers[0].join(timeout=5)
        assert raced, "worker never logged"

        racer_id = raced[0].audit_id
        buffered = {e.audit_id for e in audit_logger._buffer}
        assert racer_id in sink.ids or racer_id in buffered
        asyncio.run(audit_logger.flush())
        assert sink.ids.count(racer_id) == 1
