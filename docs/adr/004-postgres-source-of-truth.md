# ADR-004: Postgres is the source of truth; Qdrant is an index

Status: Accepted · Date: 2026-12-01

## Context
Chunk text, document versions and eval-run history all need to live somewhere.
Storing everything in Qdrant payloads is tempting but makes the vector DB the
system of record for data it is not designed to version or query relationally.

## Options considered
1. **Qdrant only.** Fewest moving parts; no versioning, no eval history, re-embedding
   means re-parsing every PDF.
2. **Postgres for metadata + chunks + eval runs, Qdrant for vectors + a copy of the
   text needed to answer.** Qdrant can be dropped and rebuilt from Postgres.
3. **pgvector in Postgres for everything.** Viable at this scale, but loses Qdrant's
   native sparse vectors and server-side RRF (ADR-001).

## Decision
Option 2. Tables: `documents` (versioned by `content_hash`), `chunks`, `eval_runs`.
The `VectorStore` port makes Qdrant swappable for pgvector later without touching
services.

## Consequences
+ Re-index from Postgres after an embedding model change without re-parsing PDFs.
+ Eval history is queryable (`SELECT metrics->>'faithfulness' ... ORDER BY created_at`).
- Dual writes on ingestion. The worker upserts Qdrant first, then Postgres chunks, then
  flips the document to `INDEXED`; any failure marks it `FAILED` and a re-enqueue is
  idempotent (chunk ids and point ids are deterministic).
