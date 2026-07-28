-- P0 follow-up: ensure generation build metadata columns exist.
-- Safe for databases where 008 created tenant_index_generations via IF NOT EXISTS
-- against an older partial table definition.

ALTER TABLE tenant_index_generations
    ADD COLUMN IF NOT EXISTS expected_document_count INT;

ALTER TABLE tenant_index_generations
    ADD COLUMN IF NOT EXISTS build_error TEXT;
