"""
--- L9_META ---
l9_schema: 1
origin: engine-specific
engine: graph
layer: [test]
tags: [test, unit, packet-store, ddl, schema]
owner: engine-team
status: active
--- /L9_META ---

tests/unit/test_packet_store_ddl.py
Text-level checks on engine/packet/packet_store.sql, the only schema SSOT for
the PacketStore and the compliance audit log (docs/FEATURE_GATES.md §7).

RG-106 (RU-080 / CEG-COR-096): the file is safe to re-apply. It drops no
table, every CREATE TABLE / CREATE INDEX is IF NOT EXISTS, every CREATE POLICY
is preceded by DROP POLICY IF EXISTS for the same policy, and the script runs
in one transaction so a failure leaves nothing half-applied. The fresh-database
object set (tables, indexes, policies, functions) is pinned so the idempotent
rewrite cannot silently drop or rename an object.

RG-108 (RU-081 / CEG-COR-041, DEC-31 option 1): the DDL ships the
``outcome_jsonb`` column PacketStore.record_outcome() writes, a column-level
UPDATE grant on only that column for l9_product, and a tenant-scoped FOR UPDATE
policy, so the envelope and every other packet column stay non-updatable.

The DDL also ships what PacketStore.get_match_response() reads: the
``match_query_id`` column, the insert trigger that derives it from the
envelope, and its index. The column is a plain nullable one (no table rewrite
on re-apply) and the lookup needs no jsonb operator, which an ``l9_product``
connection could not use as an index condition under RLS.

The apply-twice proof and the record_outcome proof against a real PostgreSQL
are tests/integration/test_packet_store_pg.py (RG-107, RG-109), with the
get_match_response proof beside them.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_SQL_PATH = Path(__file__).resolve().parents[2] / "engine" / "packet" / "packet_store.sql"


def _statements_text() -> str:
    """The DDL with ``--`` comments removed (comments may mention DROP)."""
    lines = []
    for line in _SQL_PATH.read_text().splitlines():
        lines.append(line.split("--", 1)[0])
    return "\n".join(lines)


_SQL = _statements_text()

_EXPECTED_TABLES = {"packet_store", "lineage_graph", "hop_trace", "delegation_chain", "packet_audit_log"}
_EXPECTED_INDEXES = {
    "idx_ps_actor_tenant",
    "idx_ps_originator",
    "idx_ps_trace",
    "idx_ps_correlation",
    "idx_ps_source_node",
    "idx_ps_dest_node",
    "idx_ps_type_action",
    "idx_ps_created",
    "idx_ps_ttl",
    "idx_ps_root",
    "idx_ps_classification",
    "idx_ps_data_subject",
    "idx_ps_tags",
    "idx_ps_compliance",
    "idx_ps_envelope",
    "idx_ps_match_query",
    "idx_ht_packet",
    "idx_dc_packet",
    "idx_pal_packet",
    "idx_pal_tenant",
    "idx_lg_child",
}
_EXPECTED_POLICIES = {
    ("tenant_isolation_select", "packet_store"),
    ("tenant_isolation_insert", "packet_store"),
    ("tenant_isolation_delete", "packet_store"),
    ("hop_tenant", "hop_trace"),
    ("deleg_tenant", "delegation_chain"),
    ("audit_tenant", "packet_audit_log"),
    ("audit_insert", "packet_audit_log"),
    ("lineage_tenant", "lineage_graph"),
    ("tenant_isolation_update_outcome", "packet_store"),
    ("erasure_select", "packet_store"),
    ("erasure_delete", "packet_store"),
}
_EXPECTED_TRIGGERS = {("packet_store_match_query_id", "packet_store")}
_EXPECTED_FUNCTIONS = {
    "packet_store_match_query_id",
    "app_current_tenant",
    "app_erasing_organization",
    "insert_packet_idempotent",
    "gdpr_erase_subject",
    "gdpr_count_subject",
    "prune_expired_packets",
    "get_ancestry",
    "get_descendants",
}


class TestPacketStoreDdlIsReRunnable:
    """RG-106: re-applying the file must not destroy data or abort half-built."""

    def test_no_drop_table(self) -> None:
        assert not re.search(r"\bDROP\s+TABLE\b", _SQL, re.IGNORECASE), "packet_store.sql must not DROP TABLE"

    def test_every_create_table_is_if_not_exists(self) -> None:
        creates = re.findall(r"\bCREATE\s+TABLE\s+(?!IF\s+NOT\s+EXISTS\b)(\w+)", _SQL, re.IGNORECASE)
        assert creates == [], f"CREATE TABLE without IF NOT EXISTS: {creates}"

    def test_every_create_index_is_if_not_exists(self) -> None:
        creates = re.findall(r"\bCREATE\s+(?:UNIQUE\s+)?INDEX\s+(?!IF\s+NOT\s+EXISTS\b)(\w+)", _SQL, re.IGNORECASE)
        assert creates == [], f"CREATE INDEX without IF NOT EXISTS: {creates}"

    def test_every_create_policy_is_preceded_by_drop_policy_if_exists(self) -> None:
        for match in re.finditer(r"\bCREATE\s+POLICY\s+(\w+)\s+ON\s+(\w+)", _SQL, re.IGNORECASE):
            name, table = match.group(1), match.group(2)
            drop = re.search(
                rf"\bDROP\s+POLICY\s+IF\s+EXISTS\s+{name}\s+ON\s+{table}\s*;",
                _SQL[: match.start()],
                re.IGNORECASE,
            )
            assert drop is not None, f"CREATE POLICY {name} ON {table} has no preceding DROP POLICY IF EXISTS"

    def test_every_create_trigger_is_preceded_by_drop_trigger_if_exists(self) -> None:
        for match in re.finditer(r"\bCREATE\s+TRIGGER\s+(\w+)\s+[^;]*?\bON\s+(\w+)", _SQL, re.IGNORECASE):
            name, table = match.group(1), match.group(2)
            drop = re.search(
                rf"\bDROP\s+TRIGGER\s+IF\s+EXISTS\s+{name}\s+ON\s+{table}\s*;",
                _SQL[: match.start()],
                re.IGNORECASE,
            )
            assert drop is not None, f"CREATE TRIGGER {name} ON {table} has no preceding DROP TRIGGER IF EXISTS"

    def test_script_is_one_transaction(self) -> None:
        statements = [s.strip() for s in re.split(r";\s*\n", _SQL) if s.strip()]
        assert statements[0].upper() == "BEGIN", f"first statement is {statements[0]!r}, expected BEGIN"
        assert statements[-1].rstrip(";").strip().upper() == "COMMIT", (
            f"last statement is {statements[-1]!r}, expected COMMIT"
        )


class TestPacketStoreDdlFreshSchemaUnchanged:
    """Preserved invariant: a fresh database still gets every object."""

    def test_tables(self) -> None:
        tables = set(re.findall(r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", _SQL, re.IGNORECASE))
        assert tables == _EXPECTED_TABLES

    def test_indexes(self) -> None:
        indexes = set(re.findall(r"\bCREATE\s+INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", _SQL, re.IGNORECASE))
        assert indexes == _EXPECTED_INDEXES

    def test_policies(self) -> None:
        policies = set(re.findall(r"\bCREATE\s+POLICY\s+(\w+)\s+ON\s+(\w+)", _SQL, re.IGNORECASE))
        assert policies == _EXPECTED_POLICIES

    def test_triggers(self) -> None:
        triggers = set(re.findall(r"\bCREATE\s+TRIGGER\s+(\w+)\s+[^;]*?\bON\s+(\w+)", _SQL, re.IGNORECASE))
        assert triggers == _EXPECTED_TRIGGERS

    def test_functions(self) -> None:
        functions = set(re.findall(r"\bCREATE\s+OR\s+REPLACE\s+FUNCTION\s+(\w+)", _SQL, re.IGNORECASE))
        assert functions == _EXPECTED_FUNCTIONS

    def test_rls_enabled_on_every_table(self) -> None:
        enabled = set(re.findall(r"\bALTER\s+TABLE\s+(\w+)\s+ENABLE\s+ROW\s+LEVEL\s+SECURITY", _SQL, re.IGNORECASE))
        assert enabled == _EXPECTED_TABLES

    def test_audit_log_stays_append_only(self) -> None:
        """packet_audit_log: SELECT + INSERT policies only; l9_product gets INSERT, SELECT."""
        audit_policies = re.findall(
            r"\bCREATE\s+POLICY\s+\w+\s+ON\s+packet_audit_log\s+FOR\s+(\w+)", _SQL, re.IGNORECASE
        )
        assert sorted(p.upper() for p in audit_policies) == ["INSERT", "SELECT"]
        grant = re.search(r"\bGRANT\s+([\w\s,()]+?)\s+ON\s+packet_audit_log\s+TO\s+l9_product", _SQL, re.IGNORECASE)
        assert grant is not None
        privileges = {p.strip().upper() for p in grant.group(1).split(",")}
        assert privileges == {"INSERT", "SELECT"}


class TestPacketStoreDdlOutcomeColumn:
    """RG-108: the schema record_outcome() needs, and nothing wider."""

    def test_outcome_jsonb_column_is_added_idempotently(self) -> None:
        assert re.search(
            r"\bALTER\s+TABLE\s+packet_store\s+ADD\s+COLUMN\s+IF\s+NOT\s+EXISTS\s+outcome_jsonb\s+JSONB\b",
            _SQL,
            re.IGNORECASE,
        )

    def test_l9_product_update_grant_is_outcome_column_only(self) -> None:
        grants = re.findall(r"\bGRANT\s+([^;]*?)\s+ON\s+packet_store\s+TO\s+l9_product\s*;", _SQL, re.IGNORECASE)
        update_grants = [g for g in grants if re.search(r"\bUPDATE\b", g, re.IGNORECASE)]
        assert update_grants, "no UPDATE grant on packet_store for l9_product"
        for grant in update_grants:
            normalized = re.sub(r"\s+", "", grant).upper()
            assert normalized == "UPDATE(OUTCOME_JSONB)", "grant must be column-level on outcome_jsonb: " + repr(grant)

    def test_update_policy_is_tenant_scoped(self) -> None:
        match = re.search(
            r"\bCREATE\s+POLICY\s+tenant_isolation_update_outcome\s+ON\s+packet_store\s+FOR\s+UPDATE\s+"
            r"USING\s*\((?P<using>[^;]*?)\)\s*WITH\s+CHECK\s*\((?P<check>[^;]*?)\)\s*;",
            _SQL,
            re.IGNORECASE,
        )
        assert match is not None, "no FOR UPDATE policy on packet_store"
        tenant = "actor_tenant = app_current_tenant()"
        assert re.sub(r"\s+", " ", match.group("using")).strip() == tenant
        assert re.sub(r"\s+", " ", match.group("check")).strip() == tenant

    def test_no_update_on_audit_log(self) -> None:
        assert not re.search(r"\bON\s+packet_audit_log\s+FOR\s+UPDATE\b", _SQL, re.IGNORECASE)
        assert not re.search(r"\bGRANT\s+[^;]*UPDATE[^;]*\bON\s+packet_audit_log\b", _SQL, re.IGNORECASE)


class TestPacketStoreDdlMatchQueryId:
    """What get_match_response() needs: a derived column an l9_product connection can index."""

    def _function_body(self) -> str:
        match = re.search(
            r"\bCREATE\s+OR\s+REPLACE\s+FUNCTION\s+packet_store_match_query_id\s*\(\s*\)(?P<rest>.*?)\$\$;",
            _SQL,
            re.IGNORECASE | re.DOTALL,
        )
        assert match is not None
        return match.group("rest")

    def test_column_is_added_without_a_table_rewrite(self) -> None:
        """Nullable, no DEFAULT, not GENERATED: a catalog-only change on re-apply."""
        statement = re.search(
            r"\bALTER\s+TABLE\s+packet_store\s+ADD\s+COLUMN\s+IF\s+NOT\s+EXISTS\s+match_query_id\s+([^;]*);",
            _SQL,
            re.IGNORECASE,
        )
        assert statement is not None
        assert statement.group(1).strip().upper() == "TEXT"

    def test_index_serves_the_tenant_scoped_equality_lookup(self) -> None:
        index = re.search(r"\bCREATE\s+INDEX\s+IF\s+NOT\s+EXISTS\s+idx_ps_match_query\s+ON\s+([^;]*);", _SQL, re.I)
        assert index is not None
        definition = re.sub(r"\s+", " ", index.group(1)).strip()
        assert definition == "packet_store (actor_tenant, match_query_id) WHERE match_query_id IS NOT NULL"

    def test_lookup_predicates_are_the_indexed_columns(self) -> None:
        """The SELECT filters on the two indexed columns, by equality, and on nothing inside the envelope."""
        from engine.packet.packet_store import _SELECT_MATCH_RESPONSE_SQL

        where = re.sub(r"\s+", " ", _SELECT_MATCH_RESPONSE_SQL.split("WHERE", 1)[1])
        assert "actor_tenant = $1" in where
        assert "match_query_id = $2" in where
        assert "envelope" not in where

    def test_trigger_runs_before_every_insert(self) -> None:
        trigger = re.search(r"\bCREATE\s+TRIGGER\s+packet_store_match_query_id\s+([^;]*);", _SQL, re.IGNORECASE)
        assert trigger is not None
        definition = re.sub(r"\s+", " ", trigger.group(1)).strip()
        assert definition == (
            "BEFORE INSERT ON packet_store FOR EACH ROW EXECUTE FUNCTION packet_store_match_query_id()"
        )

    def test_trigger_overwrites_whatever_the_insert_supplied(self) -> None:
        """The column is derived from the envelope; a caller-supplied value never survives."""
        body = self._function_body()
        reset = body.index("NEW.match_query_id := NULL;")
        assert reset < body.index("IF NEW.action")
        assert re.search(r"NEW\.action\s*=\s*'match'\s+AND\s+NEW\.packet_type\s*=\s*'response'", body)
        assert "NEW.envelope->'payload'->'data'->>'query_id'" in body

    def test_trigger_stores_only_the_query_id_shape_the_engine_reads(self) -> None:
        """One shape in the trigger, in the documented backfill and in the reader."""
        from engine.packet.packet_store import MATCH_QUERY_ID_PATTERN

        assert re.findall(r"~\s*'([^']*)'", self._function_body()) == [MATCH_QUERY_ID_PATTERN]
        backfill = re.findall(r"^--.*~\s*'([^']*)'", _SQL_PATH.read_text(), re.MULTILINE)
        assert backfill == [MATCH_QUERY_ID_PATTERN]

    def test_no_new_privilege_for_the_column(self) -> None:
        """l9_product still updates outcome_jsonb only; match_query_id is written by the trigger alone."""
        assert not re.search(r"\bUPDATE\s*\([^)]*match_query_id", _SQL, re.IGNORECASE)


class TestPacketStoreDdlGdprEraseTenantScoped:
    """RU-066 follow-up: gdpr_erase_subject erases one tenant's packets only."""

    def _body(self) -> str:
        match = re.search(
            r"\bCREATE\s+OR\s+REPLACE\s+FUNCTION\s+gdpr_erase_subject\s*\((?P<args>[^)]*)\)(?P<rest>.*?)\$\$;",
            _SQL,
            re.IGNORECASE | re.DOTALL,
        )
        assert match is not None
        return match.group("args") + "\n" + match.group("rest")

    def test_function_takes_a_tenant(self) -> None:
        args = re.search(r"FUNCTION\s+gdpr_erase_subject\s*\(([^)]*)\)", _SQL, re.IGNORECASE)
        assert args is not None
        names = [a.split()[0] for a in args.group(1).split(",")]
        assert names == ["p_subject_id", "p_performed_by", "p_tenant"]

    def test_old_unscoped_overload_is_dropped(self) -> None:
        assert re.search(
            r"\bDROP\s+FUNCTION\s+IF\s+EXISTS\s+gdpr_erase_subject\s*\(\s*TEXT\s*,\s*TEXT\s*\)", _SQL, re.I
        )

    def test_audit_and_delete_filter_on_tenant(self) -> None:
        body = self._body()
        # One delete is the only read of the table, and the log is written from what it returns.
        (where,) = re.findall(r"\bFROM\s+packet_store\s+WHERE\s+(.*?)\s+RETURNING\b", body, re.IGNORECASE | re.DOTALL)
        assert len(re.findall(r"\bpacket_store\b", body)) == 1, body
        assert re.search(r"\borg_id\s*=\s*p_tenant\b", where), where
        assert "actor_tenant" not in where, where
        assert re.search(r"\bdata_subject_id\s*=\s*p_subject_id\b", where), where
        assert re.search(r"INSERT\s+INTO\s+packet_audit_log\b[^;]*\bFROM\s+gone;", body, re.IGNORECASE), body

    def test_missing_tenant_is_refused(self) -> None:
        assert re.search(r"\bRAISE\s+EXCEPTION\b", self._body(), re.IGNORECASE)
