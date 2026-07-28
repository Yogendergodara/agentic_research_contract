-- P0: generation-aware index storage, leases, and active-pointer cutover.

CREATE TABLE IF NOT EXISTS tenant_index_generations (
    tenant_id               TEXT NOT NULL,
    index_generation        BIGINT NOT NULL,
    state                   TEXT NOT NULL
        CHECK (state IN ('indexing', 'ready', 'active', 'failed', 'retired')),
    fingerprint             JSONB NOT NULL DEFAULT '{}'::jsonb,
    fingerprint_hash        TEXT NOT NULL DEFAULT '',
    catalog_snapshot_hash   TEXT NOT NULL DEFAULT '',
    expected_document_count INT,
    build_error             TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    activated_at            TIMESTAMPTZ,
    retired_at              TIMESTAMPTZ,
    PRIMARY KEY (tenant_id, index_generation)
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_tenant_index_generations_one_active
    ON tenant_index_generations (tenant_id)
    WHERE state = 'active';

CREATE TABLE IF NOT EXISTS review_index_leases (
    tenant_id               TEXT NOT NULL,
    review_id               TEXT NOT NULL,
    index_generation        BIGINT NOT NULL,
    expires_at              TIMESTAMPTZ NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_heartbeat_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, review_id),
    FOREIGN KEY (tenant_id, index_generation)
        REFERENCES tenant_index_generations (tenant_id, index_generation)
);

CREATE INDEX IF NOT EXISTS ix_review_index_leases_generation
    ON review_index_leases (tenant_id, index_generation, expires_at);

CREATE TABLE IF NOT EXISTS policy_document_versions (
    tenant_id                 TEXT NOT NULL,
    index_generation          BIGINT NOT NULL,
    document_id               UUID NOT NULL,
    kind                      TEXT NOT NULL CHECK (kind IN ('contract', 'policy')),
    title                     TEXT NOT NULL,
    policy_type               TEXT,
    applies_to_contract_types TEXT[] NOT NULL DEFAULT '{}',
    policy_ref                TEXT,
    content_hash              TEXT NOT NULL,
    source                    TEXT NOT NULL DEFAULT 'upload',
    metadata                  JSONB NOT NULL DEFAULT '{}',
    index_status              TEXT NOT NULL DEFAULT 'indexed'
        CHECK (index_status IN ('pending', 'indexed', 'failed', 'deleted')),
    indexed_at                TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_verified_at          TIMESTAMPTZ,
    PRIMARY KEY (tenant_id, index_generation, document_id),
    FOREIGN KEY (tenant_id, index_generation)
        REFERENCES tenant_index_generations (tenant_id, index_generation)
        ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_policy_document_versions_ref
    ON policy_document_versions (tenant_id, index_generation, policy_ref)
    WHERE policy_ref IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_policy_document_versions_lookup
    ON policy_document_versions (tenant_id, index_generation, kind, index_status);

ALTER TABLE document_chunks
    ADD COLUMN IF NOT EXISTS index_generation BIGINT NOT NULL DEFAULT 0;

ALTER TABLE document_canonical
    ADD COLUMN IF NOT EXISTS index_generation BIGINT NOT NULL DEFAULT 0;

ALTER TABLE policy_catalog_vectors
    ADD COLUMN IF NOT EXISTS index_generation BIGINT NOT NULL DEFAULT 0;

ALTER TABLE document_chunks
    DROP CONSTRAINT IF EXISTS document_chunks_tenant_id_document_id_chunk_id_key;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'document_chunks_tenant_doc_chunk_gen_key'
    ) THEN
        ALTER TABLE document_chunks
            ADD CONSTRAINT document_chunks_tenant_doc_chunk_gen_key
            UNIQUE (tenant_id, document_id, chunk_id, index_generation);
    END IF;
END $$;

ALTER TABLE document_canonical
    DROP CONSTRAINT IF EXISTS document_canonical_pkey;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'document_canonical_tenant_doc_gen_pkey'
    ) THEN
        ALTER TABLE document_canonical
            ADD CONSTRAINT document_canonical_tenant_doc_gen_pkey
            PRIMARY KEY (tenant_id, document_id, index_generation);
    END IF;
END $$;

ALTER TABLE policy_catalog_vectors
    DROP CONSTRAINT IF EXISTS policy_catalog_vectors_pkey;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'policy_catalog_vectors_tenant_doc_gen_pkey'
    ) THEN
        ALTER TABLE policy_catalog_vectors
            ADD CONSTRAINT policy_catalog_vectors_tenant_doc_gen_pkey
            PRIMARY KEY (tenant_id, document_id, index_generation);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS ix_document_chunks_generation
    ON document_chunks (tenant_id, index_generation);

CREATE INDEX IF NOT EXISTS ix_policy_catalog_vectors_generation
    ON policy_catalog_vectors (tenant_id, index_generation);

-- Bootstrap a logical generation-0 active pointer for tenants that already
-- have indexed policies, without rewriting existing document rows.
INSERT INTO tenant_index_generations (
    tenant_id, index_generation, state, fingerprint, fingerprint_hash
)
SELECT DISTINCT pd.tenant_id, 0, 'active', '{}'::jsonb, 'legacy-generation-0'
FROM policy_documents pd
WHERE pd.index_status = 'indexed'
ON CONFLICT (tenant_id, index_generation) DO NOTHING;

INSERT INTO policy_document_versions (
    tenant_id, index_generation, document_id, kind, title, policy_type,
    applies_to_contract_types, policy_ref, content_hash, source, metadata,
    index_status, indexed_at, last_verified_at
)
SELECT
    pd.tenant_id, 0, pd.document_id, pd.kind, pd.title, pd.policy_type,
    pd.applies_to_contract_types, pd.policy_ref,
    COALESCE(pd.content_hash, 'legacy-missing-content-hash'),
    pd.source, pd.metadata, pd.index_status, pd.indexed_at, pd.last_verified_at
FROM policy_documents pd
JOIN tenant_index_generations tig
  ON tig.tenant_id = pd.tenant_id AND tig.index_generation = 0
ON CONFLICT (tenant_id, index_generation, document_id) DO NOTHING;
