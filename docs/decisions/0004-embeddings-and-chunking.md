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

Calibration note (Phase 3): `intfloat/multilingual-e5-small` produced related
similarities around 0.82-0.89 and unrelated around 0.64-0.68 on the synthetic
fixtures, so the initial local threshold was set near that gap. Phase 5 evaluation with
additional Portuguese fixtures showed unrelated questions scored up to ~0.77 while
expected evidence scored >= 0.874, so the default was tuned to
`RETRIEVAL_MIN_SIMILARITY=0.79` (see `docs/evaluation.md`). The fake provider uses a
lower test-only threshold.
