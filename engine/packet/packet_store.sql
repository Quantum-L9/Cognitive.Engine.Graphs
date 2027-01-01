-- L9 PacketStore v3.0.0 — Full RLS, Security Hardening, Constellation-Ready
--
-- Idempotent and non-destructive (RU-080 / CEG-COR-096): safe to re-apply to a
-- database that already has it. Nothing is dropped except policies, which are
-- re-created with the same definition in the same transaction; tables and
-- indexes are IF NOT EXISTS, roles are created only when absent, and functions
-- are CREATE OR REPLACE. The whole script is one transaction, so a failure
-- leaves nothing half-applied. Apply with `psql -v ON_ERROR_STOP=1 -f`.
-- It does not repair a database already damaged by a re-apply of the old
-- destructive version (hop_trace/delegation_chain without their FKs); that
-- needs an operator-run repair.

BEGIN;

-- ════════════════════════════════════════════════════════════════
--  EXTENSIONS
-- ════════════════════════════════════════════════════════════════
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ════════════════════════════════════════════════════════════════
--  CORE TABLE
-- ════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS packet_store (
    -- identity
    packet_id           UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    packet_type         TEXT NOT NULL,
    action              TEXT NOT NULL,
    schema_version      TEXT NOT NULL DEFAULT '3.0.0',

    -- routing
    source_node         TEXT NOT NULL,
    destination_node    TEXT,
    reply_to            TEXT,

    -- tenant (denormalized for RLS performance)
    actor_tenant        TEXT NOT NULL,
    on_behalf_of        TEXT,
    originator_tenant   TEXT NOT NULL,
    org_id              TEXT,
    user_id             TEXT,

    -- payload (encrypted at rest via pgcrypto if classification != 'public')
    envelope            JSONB NOT NULL,          -- full PacketEnvelope serialized
    payload_encrypted   BYTEA,                   -- AES-256 encrypted payload (for restricted/confidential)

    -- security
    content_hash        TEXT NOT NULL,            -- SHA-256
    hash_algorithm      TEXT NOT NULL DEFAULT 'sha256',
    signature           TEXT,                     -- HMAC-SHA256
    signing_key_id      TEXT,
    classification      TEXT NOT NULL DEFAULT 'internal',
    encryption_status   TEXT NOT NULL DEFAULT 'plaintext',

    -- observability
    trace_id            TEXT NOT NULL,
    span_id             TEXT,
    correlation_id      TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    ingested_at         TIMESTAMPTZ DEFAULT now(),

    -- lineage
    parent_ids          UUID[] DEFAULT '{}',
    root_id             UUID,
    generation          INT NOT NULL DEFAULT 0,
    derivation_type     TEXT,

    -- governance
    intent              TEXT,
    compliance_tags     TEXT[] DEFAULT '{}',
    retention_days      INT,
    redaction_applied   BOOLEAN NOT NULL DEFAULT FALSE,
    audit_required      BOOLEAN NOT NULL DEFAULT FALSE,
    data_subject_id     TEXT,                    -- GDPR: who this data is about

    -- labels + expiry
    tags                TEXT[] DEFAULT '{}',
    ttl                 TIMESTAMPTZ,

    -- constraints
    CONSTRAINT uq_content_hash UNIQUE (content_hash, actor_tenant)
);

-- Outcome feedback linkage written by PacketStore.record_outcome()
-- (RU-081 / CEG-COR-041, DEC-31 option 1). The one packet column that may be
-- updated after insert: an annotation linking the Neo4j outcome node (the
-- domain's feedbackloop.outcome_node_label)
-- back to the match packet. ADD COLUMN IF NOT EXISTS so re-applying this file
-- brings an existing database up to date.
ALTER TABLE packet_store ADD COLUMN IF NOT EXISTS outcome_jsonb JSONB;

-- The query_id of a stored match response, read by
-- PacketStore.get_match_response(): an outcome cites the query_id the engine
-- returned from the match, and the packet id a consumer holds is never a row
-- here. It is a column, not an index on the envelope, because the engine
-- connects as l9_product: under RLS PostgreSQL uses a clause as an index
-- condition only when its operator is leakproof, and the jsonb operators
-- (@>, ->, ->>) are not, so neither idx_ps_envelope nor an expression index
-- can serve that role's lookup. Plain text equality can. Set only by the
-- packet_store_match_query_id trigger below, from the envelope itself.
-- A nullable column without a default is a catalog-only change: no table
-- rewrite on re-apply. Rows stored before this column stay NULL and are not
-- found; an operator may backfill them (as the owner, in batches) with
--   UPDATE packet_store
--   SET match_query_id = envelope->'payload'->'data'->>'query_id'
--   WHERE action = 'match' AND packet_type = 'response' AND match_query_id IS NULL
--     AND envelope->'payload'->'data'->>'query_id' ~ '^q_[0-9a-f]{12}$';
ALTER TABLE packet_store ADD COLUMN IF NOT EXISTS match_query_id TEXT;

-- ════════════════════════════════════════════════════════════════
--  LINEAGE GRAPH (materialized derivation chains)
-- ════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS lineage_graph (
    parent_id   UUID NOT NULL REFERENCES packet_store(packet_id) ON DELETE CASCADE,
    child_id    UUID NOT NULL REFERENCES packet_store(packet_id) ON DELETE CASCADE,
    generation  INT NOT NULL,
    derivation_type TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (parent_id, child_id)
);

-- ════════════════════════════════════════════════════════════════
--  HOP TRACE (constellation journey log)
-- ════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS hop_trace (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    packet_id   UUID NOT NULL REFERENCES packet_store(packet_id) ON DELETE CASCADE,
    node_id     TEXT NOT NULL,
    action      TEXT NOT NULL,
    entered_at  TIMESTAMPTZ NOT NULL,
    exited_at   TIMESTAMPTZ,
    status      TEXT,
    signature   TEXT,                          -- HMAC proving node touched it
    seq         INT NOT NULL                   -- ordering within packet
);

-- ════════════════════════════════════════════════════════════════
--  DELEGATION CHAIN (authorization audit trail)
-- ════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS delegation_chain (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    packet_id   UUID NOT NULL REFERENCES packet_store(packet_id) ON DELETE CASCADE,
    delegator   TEXT NOT NULL,
    delegatee   TEXT NOT NULL,
    scope       TEXT[] NOT NULL,               -- permitted actions
    granted_at  TIMESTAMPTZ NOT NULL,
    expires_at  TIMESTAMPTZ,
    proof_hash  TEXT,                          -- HMAC of delegation grant
    seq         INT NOT NULL                   -- ordering within packet
);

-- ════════════════════════════════════════════════════════════════
--  AUDIT LOG (append-only, immutable)
-- ════════════════════════════════════════════════════════════════
CREATE TABLE IF NOT EXISTS packet_audit_log (
    audit_id            UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    packet_id           UUID,                          -- no FK: survives packet deletion
    timestamp           TIMESTAMPTZ NOT NULL DEFAULT now(),
    action              TEXT NOT NULL,                 -- AuditAction enum value
    severity            TEXT NOT NULL DEFAULT 'info', -- info | warning | critical
    actor               TEXT NOT NULL,                 -- who performed the action
    tenant              TEXT NOT NULL,                 -- isolation key (actor_tenant; an erasure: the organization)
    trace_id            TEXT,                          -- W3C trace context
    resource            TEXT,                          -- e.g., "<NodeLabel>:42"
    resource_type       TEXT,                          -- e.g., the domain's node label
    detail              TEXT,                          -- human-readable description
    payload_hash        TEXT,                          -- SHA-256 of related payload
    compliance_tags     TEXT[] DEFAULT '{}',           -- GDPR, SOC2, ECOA
    pii_fields_accessed TEXT[] DEFAULT '{}',
    data_subject_id     TEXT,                          -- GDPR right-to-delete tracking
    outcome             TEXT NOT NULL DEFAULT 'success', -- success | failure | denied
    metadata            JSONB DEFAULT '{}',
    ip_address          INET,
    performed_by        TEXT                           -- legacy: node or user that did it
);

-- ════════════════════════════════════════════════════════════════
--  INDEXES
-- ════════════════════════════════════════════════════════════════
CREATE INDEX IF NOT EXISTS idx_ps_actor_tenant     ON packet_store (actor_tenant);
CREATE INDEX IF NOT EXISTS idx_ps_originator       ON packet_store (originator_tenant);
CREATE INDEX IF NOT EXISTS idx_ps_trace            ON packet_store (trace_id);
CREATE INDEX IF NOT EXISTS idx_ps_correlation      ON packet_store (correlation_id) WHERE correlation_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_ps_source_node      ON packet_store (source_node);
CREATE INDEX IF NOT EXISTS idx_ps_dest_node        ON packet_store (destination_node) WHERE destination_node IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_ps_type_action      ON packet_store (packet_type, action);
CREATE INDEX IF NOT EXISTS idx_ps_created          ON packet_store (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ps_ttl              ON packet_store (ttl) WHERE ttl IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_ps_root             ON packet_store (root_id) WHERE root_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_ps_classification   ON packet_store (classification);
CREATE INDEX IF NOT EXISTS idx_ps_data_subject     ON packet_store (data_subject_id) WHERE data_subject_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_ps_tags             ON packet_store USING GIN (tags);
CREATE INDEX IF NOT EXISTS idx_ps_compliance       ON packet_store USING GIN (compliance_tags);
CREATE INDEX IF NOT EXISTS idx_ps_envelope         ON packet_store USING GIN (envelope jsonb_path_ops);
CREATE INDEX IF NOT EXISTS idx_ps_match_query      ON packet_store (actor_tenant, match_query_id) WHERE match_query_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_ht_packet           ON hop_trace (packet_id, seq);
CREATE INDEX IF NOT EXISTS idx_dc_packet           ON delegation_chain (packet_id, seq);
CREATE INDEX IF NOT EXISTS idx_pal_packet          ON packet_audit_log (packet_id);
CREATE INDEX IF NOT EXISTS idx_pal_tenant          ON packet_audit_log (tenant, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_lg_child            ON lineage_graph (child_id);

-- ════════════════════════════════════════════════════════════════
--  MATCH QUERY ID (derived on insert)
-- ════════════════════════════════════════════════════════════════

-- match_query_id is always what the stored envelope says, never what a caller
-- supplies: the trigger overwrites it on every insert. Only a successful match
-- response carries a query_id; every other packet gets NULL. Only the shape
-- the engine mints (q_ + 12 hex, engine/packet/packet_store.py
-- MATCH_QUERY_ID_PATTERN) is stored, so the index entry is bounded and no
-- envelope content can make an insert fail.
CREATE OR REPLACE FUNCTION packet_store_match_query_id()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_query_id TEXT;
BEGIN
    NEW.match_query_id := NULL;
    IF NEW.action = 'match' AND NEW.packet_type = 'response' THEN
        v_query_id := NEW.envelope->'payload'->'data'->>'query_id';
        IF v_query_id ~ '^q_[0-9a-f]{12}$' THEN
            NEW.match_query_id := v_query_id;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS packet_store_match_query_id ON packet_store;
CREATE TRIGGER packet_store_match_query_id
    BEFORE INSERT ON packet_store
    FOR EACH ROW EXECUTE FUNCTION packet_store_match_query_id();

-- ════════════════════════════════════════════════════════════════
--  ROW-LEVEL SECURITY
-- ════════════════════════════════════════════════════════════════

ALTER TABLE packet_store ENABLE ROW LEVEL SECURITY;
ALTER TABLE hop_trace ENABLE ROW LEVEL SECURITY;
ALTER TABLE delegation_chain ENABLE ROW LEVEL SECURITY;
ALTER TABLE packet_audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE lineage_graph ENABLE ROW LEVEL SECURITY;

-- Tenant isolation: each product/tenant sees only its own packets
-- current_setting('app.current_tenant') set by chassis on each connection
CREATE OR REPLACE FUNCTION app_current_tenant()
RETURNS TEXT
LANGUAGE sql
STABLE
AS $$ SELECT current_setting('app.current_tenant', true) $$;

DROP POLICY IF EXISTS tenant_isolation_select ON packet_store;
CREATE POLICY tenant_isolation_select ON packet_store
    FOR SELECT USING (
        actor_tenant = app_current_tenant()
        OR originator_tenant = app_current_tenant()
        OR on_behalf_of = app_current_tenant()
    );

DROP POLICY IF EXISTS tenant_isolation_insert ON packet_store;
CREATE POLICY tenant_isolation_insert ON packet_store
    FOR INSERT WITH CHECK (
        actor_tenant = app_current_tenant()
    );

DROP POLICY IF EXISTS tenant_isolation_delete ON packet_store;
CREATE POLICY tenant_isolation_delete ON packet_store
    FOR DELETE USING (
        actor_tenant = app_current_tenant()
    );

-- Erasing a person: an organization's packets are stored under the actor that
-- called for it, so the policies above hide them from a session of the
-- organization. Only the two erasure functions below name the organization
-- here, for their own statements; anywhere else the setting is empty and these
-- policies show nothing.
CREATE OR REPLACE FUNCTION app_erasing_organization()
RETURNS TEXT
LANGUAGE sql
STABLE
AS $$ SELECT NULLIF(current_setting('app.erasing_organization', true), '') $$;

DROP POLICY IF EXISTS erasure_select ON packet_store;
CREATE POLICY erasure_select ON packet_store
    FOR SELECT USING (org_id = app_erasing_organization());

DROP POLICY IF EXISTS erasure_delete ON packet_store;
CREATE POLICY erasure_delete ON packet_store
    FOR DELETE USING (org_id = app_erasing_organization());

-- Packets are immutable except for the outcome_jsonb annotation (RU-081,
-- DEC-31 option 1). The l9_product UPDATE grant is column-level on
-- outcome_jsonb, so this policy cannot be used to change any other column.
-- To change packet data, derive() a new packet.
DROP POLICY IF EXISTS tenant_isolation_update_outcome ON packet_store;
CREATE POLICY tenant_isolation_update_outcome ON packet_store
    FOR UPDATE USING (
        actor_tenant = app_current_tenant()
    ) WITH CHECK (
        actor_tenant = app_current_tenant()
    );

-- Hop trace inherits packet tenant isolation
DROP POLICY IF EXISTS hop_tenant ON hop_trace;
CREATE POLICY hop_tenant ON hop_trace
    FOR ALL USING (
        packet_id IN (
            SELECT packet_id FROM packet_store
            WHERE actor_tenant = app_current_tenant()
               OR originator_tenant = app_current_tenant()
        )
    );

-- Delegation chain: visible to both delegator and delegatee tenants
DROP POLICY IF EXISTS deleg_tenant ON delegation_chain;
CREATE POLICY deleg_tenant ON delegation_chain
    FOR ALL USING (
        delegator = app_current_tenant()
        OR delegatee = app_current_tenant()
    );

-- Audit log: tenant sees only its own audit entries
DROP POLICY IF EXISTS audit_tenant ON packet_audit_log;
CREATE POLICY audit_tenant ON packet_audit_log
    FOR SELECT USING (
        tenant = app_current_tenant()
    );

-- Audit log: insert-only, no delete/update
DROP POLICY IF EXISTS audit_insert ON packet_audit_log;
CREATE POLICY audit_insert ON packet_audit_log
    FOR INSERT WITH CHECK (true);

-- Lineage: visible if either end is yours
DROP POLICY IF EXISTS lineage_tenant ON lineage_graph;
CREATE POLICY lineage_tenant ON lineage_graph
    FOR ALL USING (
        parent_id IN (SELECT packet_id FROM packet_store WHERE actor_tenant = app_current_tenant())
        OR child_id IN (SELECT packet_id FROM packet_store WHERE actor_tenant = app_current_tenant())
    );

-- ════════════════════════════════════════════════════════════════
--  SERVICE ROLES
-- ════════════════════════════════════════════════════════════════

-- Product role: RLS-enforced, used by engine connections
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'l9_product') THEN
        CREATE ROLE l9_product NOLOGIN;
    END IF;
END $$;

GRANT SELECT, INSERT, DELETE ON packet_store TO l9_product;
-- Column-level: record_outcome() may set outcome_jsonb and nothing else; the
-- envelope and every other packet column stay non-updatable (RU-081).
GRANT UPDATE (outcome_jsonb) ON packet_store TO l9_product;
GRANT SELECT, INSERT ON hop_trace TO l9_product;
GRANT SELECT, INSERT ON delegation_chain TO l9_product;
GRANT INSERT, SELECT ON packet_audit_log TO l9_product;
GRANT SELECT, INSERT, DELETE ON lineage_graph TO l9_product;

-- Admin role: bypasses RLS for cross-tenant ops (governance, GDPR)
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'l9_admin') THEN
        CREATE ROLE l9_admin NOLOGIN BYPASSRLS;
    END IF;
END $$;

GRANT ALL ON ALL TABLES IN SCHEMA public TO l9_admin;

-- Audit role: read-only on audit log, no RLS bypass
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'l9_auditor') THEN
        CREATE ROLE l9_auditor NOLOGIN;
    END IF;
END $$;

GRANT SELECT ON packet_audit_log TO l9_auditor;

-- ════════════════════════════════════════════════════════════════
--  FUNCTIONS
-- ════════════════════════════════════════════════════════════════

-- Idempotent insert: checks content_hash+tenant, returns existing if dup
CREATE OR REPLACE FUNCTION insert_packet_idempotent(p_envelope JSONB)
RETURNS UUID LANGUAGE plpgsql AS $$
DECLARE
    v_id UUID;
    v_hash TEXT;
    v_tenant TEXT;
    v_address JSONB;
    v_tenant_obj JSONB;
    v_security JSONB;
    v_observability JSONB;
    v_lineage JSONB;
    v_governance JSONB;
BEGIN
    v_hash   := p_envelope->>'content_hash';
    v_tenant_obj := p_envelope->'tenant';
    v_tenant := v_tenant_obj->>'actor';
    v_address := p_envelope->'address';
    v_security := p_envelope->'security';
    v_observability := p_envelope->'observability';
    v_lineage := p_envelope->'lineage';
    v_governance := p_envelope->'governance';

    SELECT packet_id INTO v_id
    FROM packet_store
    WHERE content_hash = v_hash AND actor_tenant = v_tenant;

    IF v_id IS NOT NULL THEN
        INSERT INTO packet_audit_log (packet_id, tenant, action, actor, detail)
        VALUES (v_id, v_tenant, 'DEDUP_SKIP', v_address->>'source_node', 'Duplicate content hash');
        RETURN v_id;
    END IF;

    INSERT INTO packet_store (
        packet_id, packet_type, action, schema_version,
        source_node, destination_node, reply_to,
        actor_tenant, on_behalf_of, originator_tenant, org_id, user_id,
        envelope, content_hash, hash_algorithm, signature, signing_key_id,
        classification, encryption_status,
        trace_id, span_id, correlation_id,
        parent_ids, root_id, generation, derivation_type,
        intent, compliance_tags, retention_days,
        redaction_applied, audit_required, data_subject_id,
        tags, ttl
    ) VALUES (
        (p_envelope->>'packet_id')::UUID,
        p_envelope->>'packet_type',
        p_envelope->>'action',
        COALESCE(p_envelope->>'schema_version', '3.0.0'),
        v_address->>'source_node',
        v_address->>'destination_node',
        v_address->>'reply_to',
        v_tenant_obj->>'actor',
        v_tenant_obj->>'on_behalf_of',
        COALESCE(v_tenant_obj->>'originator', v_tenant_obj->>'actor'),
        v_tenant_obj->>'org_id',
        v_tenant_obj->>'user_id',
        p_envelope,
        v_hash,
        COALESCE(v_security->>'hash_algorithm', 'sha256'),
        v_security->>'signature',
        v_security->>'signing_key_id',
        COALESCE(v_security->>'classification', 'internal'),
        COALESCE(v_security->>'encryption_status', 'plaintext'),
        v_observability->>'trace_id',
        v_observability->>'span_id',
        v_observability->>'correlation_id',
        COALESCE(
            (SELECT array_agg(elem::UUID) FROM jsonb_array_elements_text(v_lineage->'parent_ids') AS elem),
            '{}'
        ),
        (v_lineage->>'root_id')::UUID,
        COALESCE((v_lineage->>'generation')::INT, 0),
        v_lineage->>'derivation_type',
        v_governance->>'intent',
        COALESCE(
            (SELECT array_agg(elem) FROM jsonb_array_elements_text(v_governance->'compliance_tags') AS elem),
            '{}'
        ),
        (v_governance->>'retention_days')::INT,
        COALESCE((v_governance->>'redaction_applied')::BOOLEAN, FALSE),
        COALESCE((v_governance->>'audit_required')::BOOLEAN, FALSE),
        v_governance->>'data_subject_id',
        COALESCE(
            (SELECT array_agg(elem) FROM jsonb_array_elements_text(p_envelope->'tags') AS elem),
            '{}'
        ),
        (p_envelope->>'ttl')::TIMESTAMPTZ
    )
    RETURNING packet_id INTO v_id;

    -- auto-populate lineage_graph
    INSERT INTO lineage_graph (parent_id, child_id, generation, derivation_type)
    SELECT unnest(COALESCE(
        (SELECT array_agg(elem::UUID) FROM jsonb_array_elements_text(v_lineage->'parent_ids') AS elem),
        '{}'::UUID[]
    )), v_id,
    COALESCE((v_lineage->>'generation')::INT, 0),
    v_lineage->>'derivation_type';

    -- auto-populate hop_trace
    INSERT INTO hop_trace (packet_id, node_id, action, entered_at, exited_at, status, signature, seq)
    SELECT v_id,
           elem->>'node_id', elem->>'action',
           (elem->>'entered_at')::TIMESTAMPTZ,
           (elem->>'exited_at')::TIMESTAMPTZ,
           elem->>'status', elem->>'signature',
           (row_number() OVER ())::INT
    FROM jsonb_array_elements(COALESCE(p_envelope->'hop_trace', '[]'::JSONB)) AS elem;

    -- auto-populate delegation_chain
    INSERT INTO delegation_chain (packet_id, delegator, delegatee, scope, granted_at, expires_at, proof_hash, seq)
    SELECT v_id,
           elem->>'delegator', elem->>'delegatee',
           (SELECT array_agg(s) FROM jsonb_array_elements_text(elem->'scope') AS s),
           (elem->>'granted_at')::TIMESTAMPTZ,
           (elem->>'expires_at')::TIMESTAMPTZ,
           elem->>'proof_hash',
           (row_number() OVER ())::INT
    FROM jsonb_array_elements(COALESCE(p_envelope->'delegation_chain', '[]'::JSONB)) AS elem;

    -- audit log
    INSERT INTO packet_audit_log (packet_id, tenant, action, actor)
    VALUES (v_id, v_tenant, 'INSERT', v_address->>'source_node');

    RETURN v_id;
END;
$$;

-- GDPR right-to-delete: removes one organization's packets for a data subject.
-- A data subject id is not unique across organizations, so both the audit
-- insert and the delete filter on org_id = p_tenant. The actor is not the key:
-- an organization's packets carry whichever actor called for it, and an actor
-- of another organization may be named like this one. A packet without an
-- organization is nobody's and stays; CEG stores none. The old two-argument
-- form filtered on the subject id only; it is dropped so nothing can still
-- call it. The policies erasure_select and erasure_delete let the
-- RLS-enforced l9_product role reach these rows inside this function only.
DROP FUNCTION IF EXISTS gdpr_erase_subject(TEXT, TEXT);
CREATE OR REPLACE FUNCTION gdpr_erase_subject(p_subject_id TEXT, p_performed_by TEXT, p_tenant TEXT)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE
    v_count INT;
BEGIN
    IF p_tenant IS NULL OR p_tenant = '' THEN
        RAISE EXCEPTION 'gdpr_erase_subject requires a tenant';
    END IF;
    PERFORM set_config('app.erasing_organization', p_tenant, true);

    -- One statement: the log names what this call deleted, no more and no less.
    -- Two statements each see the table as it is when they start, so a packet
    -- stored between them went without a line, and two erasures at once logged
    -- the same packet twice.
    WITH gone AS (
        DELETE FROM packet_store WHERE data_subject_id = p_subject_id AND org_id = p_tenant
        RETURNING packet_id, actor_tenant
    )
    INSERT INTO packet_audit_log (packet_id, tenant, action, actor, detail, metadata)
    SELECT packet_id, p_tenant, 'GDPR_DELETE', p_performed_by,
           'Right to erasure request',
           jsonb_build_object('data_subject_id', p_subject_id, 'reason', 'right_to_erasure',
                              'actor_tenant', actor_tenant)
    FROM gone;
    GET DIAGNOSTICS v_count = ROW_COUNT;
    PERFORM set_config('app.erasing_organization', '', true);
    RETURN v_count;
END;
$$;

-- The dry run: how many packets gdpr_erase_subject would delete.
CREATE OR REPLACE FUNCTION gdpr_count_subject(p_subject_id TEXT, p_tenant TEXT)
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE
    v_count INT;
BEGIN
    IF p_tenant IS NULL OR p_tenant = '' THEN
        RAISE EXCEPTION 'gdpr_count_subject requires a tenant';
    END IF;
    PERFORM set_config('app.erasing_organization', p_tenant, true);
    SELECT count(*) INTO v_count
    FROM packet_store WHERE data_subject_id = p_subject_id AND org_id = p_tenant;
    PERFORM set_config('app.erasing_organization', '', true);
    RETURN v_count;
END;
$$;

-- TTL pruning
CREATE OR REPLACE FUNCTION prune_expired_packets()
RETURNS INT LANGUAGE plpgsql AS $$
DECLARE v_count INT;
BEGIN
    INSERT INTO packet_audit_log (packet_id, tenant, action, actor, detail)
    SELECT packet_id, actor_tenant, 'TTL_PRUNE', 'system', 'Expired packet pruned'
    FROM packet_store WHERE ttl < now();

    DELETE FROM packet_store WHERE ttl < now();
    GET DIAGNOSTICS v_count = ROW_COUNT;
    RETURN v_count;
END;
$$;

-- Lineage walk: all ancestors of a packet
CREATE OR REPLACE FUNCTION get_ancestry(p_packet_id UUID)
RETURNS TABLE(packet_id UUID, generation INT, derivation_type TEXT) LANGUAGE SQL AS $$
    WITH RECURSIVE ancestors AS (
        SELECT parent_id AS packet_id, lg.generation, lg.derivation_type
        FROM lineage_graph lg WHERE lg.child_id = p_packet_id
        UNION ALL
        SELECT lg.parent_id, lg.generation, lg.derivation_type
        FROM lineage_graph lg JOIN ancestors a ON lg.child_id = a.packet_id
    )
    SELECT packet_id, generation, derivation_type FROM ancestors;
$$;

-- Lineage walk: all descendants of a packet
CREATE OR REPLACE FUNCTION get_descendants(p_packet_id UUID)
RETURNS TABLE(packet_id UUID, generation INT, derivation_type TEXT) LANGUAGE SQL AS $$
    WITH RECURSIVE descendants AS (
        SELECT child_id AS packet_id, lg.generation, lg.derivation_type
        FROM lineage_graph lg WHERE lg.parent_id = p_packet_id
        UNION ALL
        SELECT lg.child_id, lg.generation, lg.derivation_type
        FROM lineage_graph lg JOIN descendants d ON lg.parent_id = d.packet_id
    )
    SELECT packet_id, generation, derivation_type FROM descendants;
$$;

COMMIT;
