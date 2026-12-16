# ADR 0004 — Embeddings contract and chunking

Status: accepted (Phase 2)

Decision: Embedding vectors are fixed at 384 dimensions by the schema contract
(`document_chunks.embedding vector(384)` and `embedding_dimension` metadata). The
provider adapter validates the returned dimension and fails fast on mismatch. The
default local model is `intfloat/multilingual-e5-small` with `query:`/`passage:`
prefixes and normalized vectors. Deterministic fake embeddings are allowed for CI
and unit/integration tests and are explicitly labeled by provider metadata.

Chunking targets 250 word/punctuation tokens with 40 overlap (conservative proxy for
model tokens) and never mixes PDF pages; page ranges are stored per chunk. TXT and
Markdown use null page references.

Consequences: Model switches require matching dimension or a reindex/migration
procedure. Chunk size can be tuned later against evaluation recall.
