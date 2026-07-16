-- Matter-scoped episodic memory + semantic facts layer (Phase A + B)

ALTER TABLE platform_sessions
    ADD COLUMN IF NOT EXISTS matter_id TEXT;

ALTER TABLE platform_session_turns
    ADD COLUMN IF NOT EXISTS matter_id TEXT;

CREATE INDEX IF NOT EXISTS ix_platform_sessions_matter
    ON platform_sessions (tenant_id, matter_id);

CREATE INDEX IF NOT EXISTS ix_platform_session_turns_matter
    ON platform_session_turns (tenant_id, matter_id, created_at DESC);

-- Semantic facts: small verified tenant/matter facts (keyed lookup, not vector search)
CREATE TABLE IF NOT EXISTS semantic_facts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       TEXT NOT NULL,
    matter_id       TEXT,
    entity_type     TEXT NOT NULL CHECK (entity_type IN ('client', 'matter', 'party', 'lawyer_preference')),
    entity_id       TEXT NOT NULL,
    fact            TEXT NOT NULL,
    source          TEXT NOT NULL CHECK (source IN ('extracted_from_session', 'extracted_from_document', 'manual_entry')),
    source_session_id TEXT,
    confidence      TEXT NOT NULL DEFAULT 'medium' CHECK (confidence IN ('high', 'medium', 'low')),
    verified_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at      TIMESTAMPTZ,
    superseded_by   UUID REFERENCES semantic_facts(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_semantic_facts_lookup
    ON semantic_facts (tenant_id, entity_type, entity_id)
    WHERE superseded_by IS NULL;

CREATE INDEX IF NOT EXISTS ix_semantic_facts_matter
    ON semantic_facts (tenant_id, matter_id, created_at DESC)
    WHERE superseded_by IS NULL;

-- Row-level security (tenant isolation via SET LOCAL app.tenant_id per connection)
ALTER TABLE platform_session_turns ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform_session_turns FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_isolation_platform_session_turns ON platform_session_turns;
CREATE POLICY tenant_isolation_platform_session_turns ON platform_session_turns
    FOR ALL
    USING (tenant_id = current_setting('app.tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true));

ALTER TABLE semantic_facts ENABLE ROW LEVEL SECURITY;
ALTER TABLE semantic_facts FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_isolation_semantic_facts ON semantic_facts;
CREATE POLICY tenant_isolation_semantic_facts ON semantic_facts
    FOR ALL
    USING (tenant_id = current_setting('app.tenant_id', true))
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true));
