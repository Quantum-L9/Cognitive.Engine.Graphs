"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, integration, packet-store, postgres, gdpr, audit, concurrency]
owner: engine-team
status: active
--- /L9_META ---

The erasure log names exactly the packets an erasure deleted, also while others write.

``gdpr_erase_subject`` writes its log and deletes in two statements, and each sees the table as it is
when that statement starts. A trigger on the log, in this throw-away database only, holds an erasure
between the two, so each case happens every time. Needs ``PACKET_STORE_TEST_DSN``.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest

from tests.integration.test_packet_store_pg import _ADMIN_DSN, packet_db  # noqa: F401 (fixture)

asyncpg = pytest.importorskip("asyncpg")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _ADMIN_DSN, reason="PACKET_STORE_TEST_DSN not set (no PostgreSQL test server)"),
]

ORG = "org-a"
HOLD = 983  # the same number as in hold_the_log()
ERASE = "SELECT gdpr_erase_subject($1, $2, $2)"


@pytest.fixture
async def connect(packet_db: str) -> AsyncIterator[Any]:  # noqa: F811
    opened: list[Any] = []

    async def one() -> Any:
        opened.append(await asyncpg.connect(packet_db))
        return opened[-1]

    owner = await one()
    await owner.execute(
        "CREATE FUNCTION hold_the_log() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN"
        " PERFORM pg_advisory_xact_lock_shared(983); RETURN NULL; END $$;"
        " CREATE TRIGGER hold_the_log AFTER INSERT ON packet_audit_log"
        " FOR EACH STATEMENT EXECUTE FUNCTION hold_the_log();"
    )
    yield one
    await owner.execute("SELECT pg_advisory_unlock_all()")
    for conn in opened[1:]:
        await conn.close()
    await owner.execute("DROP TRIGGER hold_the_log ON packet_audit_log; DROP FUNCTION hold_the_log();")
    await owner.close()


async def _store(conn: Any, subject: str) -> str:
    return str(
        await conn.fetchval(
            "INSERT INTO packet_store (packet_type, action, source_node, actor_tenant, org_id, originator_tenant,"
            " envelope, content_hash, trace_id, data_subject_id)"
            " VALUES ('request', 'match', 'n', 'caller', $1, 'caller', '{}', $2, 't', $3) RETURNING packet_id",
            ORG,
            uuid.uuid4().hex,
            subject,
        )
    )


async def _waiting(conn: Any, count: int) -> None:
    for _ in range(200):
        waiting = await conn.fetchval("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted")
        if waiting >= count:
            return
        await asyncio.sleep(0.05)
    pytest.fail("no erasure reached its log")


async def _logged(conn: Any, subject: str) -> list[str]:
    rows = await conn.fetch(
        "SELECT packet_id FROM packet_audit_log WHERE action = 'GDPR_DELETE' AND metadata->>'data_subject_id' = $1",
        subject,
    )
    return sorted(str(row["packet_id"]) for row in rows)


async def _stored(conn: Any, subject: str) -> set[str]:
    rows = await conn.fetch("SELECT packet_id FROM packet_store WHERE data_subject_id = $1", subject)
    return {str(row["packet_id"]) for row in rows}


async def test_a_packet_stored_while_an_erasure_runs_is_not_deleted_without_a_log_line(connect: Any) -> None:
    subject = f"subj-{uuid.uuid4().hex[:8]}"
    holder, eraser, writer = await connect(), await connect(), await connect()
    packets = {await _store(writer, subject)}
    await holder.fetchval("SELECT pg_advisory_lock($1)", HOLD)
    erasing = asyncio.create_task(eraser.fetchval(ERASE, subject, ORG))
    await _waiting(holder, 1)
    packets.add(await _store(writer, subject))
    await holder.fetchval("SELECT pg_advisory_unlock($1)", HOLD)
    count = await erasing

    deleted = packets - await _stored(holder, subject)
    assert count == len(deleted)
    assert await _logged(holder, subject) == sorted(deleted)


async def test_two_erasures_at_once_log_each_deleted_packet_once(connect: Any) -> None:
    subject = f"subj-{uuid.uuid4().hex[:8]}"
    holder, first, second = await connect(), await connect(), await connect()
    packet = await _store(holder, subject)
    await holder.fetchval("SELECT pg_advisory_lock($1)", HOLD)
    erasing = [asyncio.create_task(conn.fetchval(ERASE, subject, ORG)) for conn in (first, second)]
    await _waiting(holder, 1)
    await asyncio.sleep(0.5)
    await holder.fetchval("SELECT pg_advisory_unlock($1)", HOLD)

    assert sorted(await asyncio.gather(*erasing)) == [0, 1]
    assert await _logged(holder, subject) == [packet]
