# ADR-002: Run ingestion as a separate async worker, not inline in the API

Status: Accepted · Date: 2026-12-01

## Context
Ingesting a 120-page circular means PDF parsing, chunking, embedding ~400 chunks
on CPU, and bulk upserts. That is tens of seconds of CPU-bound work. The query
path must stay at p95 ≈ 2 s. Ingestion is bursty (a batch of circulars lands,
then nothing for a week); serving is steady.

## Options considered
1. **Inline in the request** (`POST /ingest` blocks until indexed). Simple, but one
   upload starves the event loop and every concurrent query.
2. **FastAPI `BackgroundTasks`**. Same process, same CPU, no retries, lost on restart.
3. **Separate worker process over a Redis queue** (ARQ). Different process,
   independently scalable, retries and job status for free.

## Decision
ARQ worker (`workers/ingest.py`) consuming jobs from Redis. The API only validates
the request, records the document as `PENDING` in Postgres and enqueues.

Ingestion is bursty and slow; serving must stay fast. They have different scaling
profiles, so they are different processes.

## Consequences
+ API replicas scale on query RPS; worker replicas scale on queue depth.
+ Failed ingestion is observable (`FAILED` status + structured error log) and retryable.
- Two deployables to operate; compose and ECS both run `api` and `worker` from the same image.
- Eventual consistency: a document is queryable only after the job finishes; clients
  poll `GET /documents/{id}`.
