# ADR: Generation-aware policy index storage (P0-4a)

## Status
Accepted for P0 implementation.

## Context
Current uniqueness keys overwrite in place:
- `policy_documents (tenant_id, document_id)`
- `ix_policy_documents_ref (tenant_id, policy_ref)`
- `document_canonical (tenant_id, document_id)`
- `document_chunks (tenant_id, document_id, chunk_id)`
- `policy_catalog_vectors (tenant_id, document_id)`

A metadata-only `index_generation` cannot provide rollback.

## Decision
Keep `policy_documents` as the logical registry. Version the searchable payloads:

1. `tenant_index_generations` owns generation state and fingerprint.
2. `document_chunks`, `document_canonical`, and `policy_catalog_vectors` include `index_generation` in their uniqueness keys.
3. Reviews acquire a lease and pin one generation for all chunk/catalog/list reads.
4. Cutover flips exactly one active generation per tenant under an advisory lock.
5. Garbage collection refuses leased or active generations.

## Consequences
- N and N-1 coexist for leased reviews.
- Embedding/hash changes write into a target generation and never delete another generation.
- Production cutover requires staging failure-injection before activation.
