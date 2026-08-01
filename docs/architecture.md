# Architecture

Simplified C4 for `agentic-rag`. Everything below is derived from the code under
`src/agentic_rag/`; names in backticks are real classes, functions, constants or env vars.

## 1. System context

```mermaid
flowchart LR
    U["Client (curl, scripts/ingest.py, eval runner)"] -->|HTTP JSON| S["agentic-rag service (api + worker)"]
    S -->|Messages API, tenacity retries| A["Anthropic API (answer, rewrite, judge)"]
    S -->|query_points / upsert| Q[("Qdrant collection rbi_circulars")]
    S -->|asyncpg SQL| P[("Postgres: documents, chunks, eval_runs")]
    S -->|ARQ queue + semantic cache hash| R[("Redis")]
    PDF["RBI circular PDFs on local disk (data/corpus)"] -.read by worker.-> S
```

Trust boundary: clients are unauthenticated; the service holds `ANTHROPIC_API_KEY` as a
`SecretStr` and never returns it. Only the worker opens PDFs (`adapters/pdf.py`).

## 2. Container view

Both app containers are the same image (`infra/docker/Dockerfile`); only `CMD` differs.

```mermaid
flowchart TB
    subgraph app["agentic-rag image"]
        API["api: python -m agentic_rag (uvicorn, FastAPI)"]
        W["worker: arq agentic_rag.workers.ingest.WorkerSettings"]
    end
    C["Client"] -->|HTTP :8000| API
    API -->|"enqueue_job ingest_document over Redis protocol"| R[("redis:7")]
    R -->|"ARQ polls queue, max_jobs=2"| W
    API -->|"hgetall/hset rag:cache (semantic cache)"| R
    API -->|"HTTP :6333 query_points (prefetch + RRF)"| Q[("qdrant v1.12.4")]
    W -->|"HTTP :6333 upsert / delete"| Q
    API -->|"SQL via asyncpg: documents"| P[("postgres:16")]
    W -->|"SQL via asyncpg: documents + chunks"| P
    API -->|HTTPS| LLM["Anthropic API"]
    W -.->|"no LLM calls"| LLM
    M["migrate: alembic upgrade head (runs once)"] --> P
```

Protocol notes:

- API to Qdrant uses `AsyncQdrantClient(url=settings.qdrant_url)`, which is REST over HTTP
  on port 6333. Port 6334 (gRPC) is exposed by compose but not used by the code.
- API to worker is one-way through the ARQ job `ingest_document`; the worker never calls the API.
- Embedding and reranking run in-process in whichever container needs them (API for
  queries, worker for documents), on CPU, via `asyncio.to_thread`.

## 3. Request walkthroughs

### 3a. Query path (`POST /query`)

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant API as api/routes/query.py
    participant AS as AnswerService
    participant CA as RedisSemanticCache
    participant RS as RetrievalService
    participant RW as QueryRewriteService
    participant EM as FastEmbedEmbedder
    participant VS as QdrantVectorStore
    participant RR as CrossEncoderReranker
    participant LLM as AnthropicLLMClient

    C->>API: POST /query (question, top_k, use_rewrite)
    Note over API: middleware binds request_id (X-Request-ID or uuid4 hex, 12 chars)
    API->>AS: answer(Query(text, rewritten=None or text, top_k))
    AS->>EM: embed_query(raw question) in to_thread
    AS->>CA: get(vec): hgetall rag:cache, cosine >= 0.95?
    alt cache hit
        CA-->>AS: answer_json
        AS-->>API: Answer(is_cached=True)
    else miss
        AS->>RS: retrieve(query)
        RS->>RW: rewrite(text) if use_rewrite and at least 6 words
        RW->>LLM: complete(rewriter_model, max_tokens=128)
        LLM-->>RW: search text (falls back to input on UpstreamLLMError)
        RS->>EM: embed_query(search text) in to_thread
        RS->>VS: hybrid_search(query, dense, limit=top_k or 50)
        Note over VS: bm25 sparse query via fastembed Qdrant/bm25 (to_thread)
        VS->>VS: query_points(prefetch=dense + bm25, FusionQuery(RRF))
        VS-->>RS: top-50 ScoredChunk(source=rrf)
        RS->>RR: rerank(search text, candidates, top_k=8)
        Note over RR: CrossEncoder.predict in batches of MAX_RERANK_BATCH=32 (to_thread)
        RR-->>RS: top-8 ScoredChunk(source=rerank)
        RS-->>AS: contexts + rewrite/embed/search/rerank ms
        AS->>LLM: complete(SYSTEM_PROMPT, numbered passages + question, max_tokens=1024)
        LLM-->>AS: answer text with bracketed markers
        AS->>AS: build_citation_map, strip_unsupported_markers, observe_stages
        AS->>CA: put(vec, answer.model_dump_json()) with TTL 3600 s
        AS-->>API: Answer
    end
    API-->>C: 200 QueryResponse + X-Request-ID
```

Without reranking (`use_rerank=False`, eval configs `naive` and `hybrid`) the candidate list is
truncated to `rerank_top_k` in search order. Without hybrid, `dense_search` is used.

### 3b. Ingestion path (`POST /ingest`)

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant API as api/routes/ingest.py
    participant DR as DocumentRepository
    participant R as Redis (ARQ)
    participant W as workers/ingest.py
    participant PDF as adapters/pdf.py
    participant CH as services/chunking.py
    participant EM as FastEmbedEmbedder
    participant VS as QdrantVectorStore
    participant CR as PostgresChunkRepository

    C->>API: POST /ingest (source_uri, title, strategy)
    API->>API: document_id_for(source_uri) = sha256 prefix, 16 chars
    API->>DR: upsert_document(status=PENDING, content_hash empty)
    API->>R: enqueue_job(ingest_document, source_uri, document_id, strategy)
    API-->>C: 202 (job_id, document_id)
    R-->>W: job (max_jobs=2, job_timeout=1800 s)
    W->>DR: set_status(PROCESSING)
    W->>PDF: extract_pages(path): one PageText per page
    W->>CH: split_structure_aware or split_fixed (ids document_id:ordinal)
    W->>DR: upsert_document(content_hash=sha256 of file bytes)
    W->>EM: embed_documents(chunk texts) in to_thread, batch 64
    W->>VS: ensure_collection, delete_document(document_id), upsert in batches of 128
    W->>CR: save_chunks (ON CONFLICT DO UPDATE, batch 500)
    W->>DR: set_status(INDEXED)
    Note over W: any exception: set_status(FAILED), log, re-raise so ARQ retries
    C->>API: GET /documents/(document_id) to poll
    API-->>C: status indexed
```

## 4. Data model

```mermaid
erDiagram
    documents ||--o{ chunks : "document_id, ON DELETE CASCADE"
    documents {
        varchar id PK "sha256 of source_uri, first 16 hex"
        text title
        text source_uri
        varchar content_hash "sha256 of file bytes, empty until worker runs"
        int version "default 1, never incremented by code"
        varchar status "pending, processing, indexed, failed"
        timestamptz created_at
    }
    chunks {
        varchar id PK "document_id colon ordinal"
        varchar document_id FK
        int ordinal
        text text
        jsonb heading_path
        int page_start
        int page_end
        bool is_table
        varchar strategy "fixed or structure_aware"
    }
    eval_runs {
        varchar id PK
        timestamptz created_at
        jsonb config
        jsonb metrics
        varchar git_sha
    }
```

`eval_runs` has no FK to the other tables; it is written by the eval harness. Note that
`tests/evals/run.py::store_run` creates and inserts into its own ad hoc `eval_runs` shape
(`id SERIAL`, `run_at`, `config TEXT`) that differs from the alembic/ORM definition above.

**What Qdrant stores.** One collection (`QDRANT_COLLECTION`, default `rbi_circulars`) with two
named vectors per point: `dense` (cosine, size from `FastEmbedEmbedder.dimension`) and `bm25`
(sparse, `Modifier.IDF`, computed inside `QdrantVectorStore` with fastembed `Qdrant/bm25`).
Point id is `uuid5(NAMESPACE_URL, chunk.id)`. The payload is the full `Chunk.model_dump()`
(id, document_id, ordinal, text, heading_path, pages, is_table, strategy) plus a keyword
payload index on `document_id` so `delete_document` is a filtered delete.

**Source-of-truth rule (ADR-004).** Postgres owns documents and chunks; Qdrant is a rebuildable
index. Any point in Qdrant can be regenerated from `chunks` rows plus the embedder, so the
collection can be dropped after an embedding model change without re-parsing PDFs. The worker
writes Qdrant before Postgres chunks and only then flips status to `INDEXED`.

## 5. Cross-cutting concerns

### Logging
`core/logging.py::configure_logging` sets up structlog with `merge_contextvars`, ISO UTC
timestamps and `JSONRenderer` (or `ConsoleRenderer` when `ENV=dev`). `request_context()` binds
`request_id` via contextvars. It is entered in two places: `api/app.py::_request_id_middleware`
(id from `X-Request-ID` or `uuid4().hex[:12]`, echoed back in the response header) and
`workers/ingest.py::ingest_document` (id = ARQ `job_id`). The logger factory prints to stdout;
uvicorn is started with `log_config=None` so structlog owns output.

### Error handling
`core/exceptions.py` defines the hierarchy; `api/errors.py::register_exception_handlers`
maps it once. Body shape is `{"error", "type", "request_id"}`.

| Exception | Raised by | HTTP |
|---|---|---|
| `ValidationError` | domain validation (no route raises it today) | 422 |
| `NotFoundError` | `DocumentRepository.get` / `set_status` | 404 |
| `IngestionError` | `adapters/pdf.py`, `workers/ingest.py`; `/ingest` when enqueue returns None (explicit 409) | 500 (409) |
| `UpstreamLLMError` | `AnthropicLLMClient.complete` after `MAX_ATTEMPTS=3` | 502 |
| `RetrievalError` | `QdrantVectorStore` ensure/upsert/query | 503 |
| `ConfigError` | reserved for startup misconfiguration | 500 |
| any other `Exception` | `unhandled_error_handler`, logged with traceback | 500 "internal server error" |

Pydantic request validation failures bypass this and use FastAPI's default 422 `{"detail": [...]}`.

### Configuration
`core/config.py::Settings` (pydantic-settings, reads `.env`, `extra="ignore"`). The only required
field is `anthropic_api_key`; missing it raises at `get_settings()` so the process fails fast
during lifespan. Bounded knobs: `retrieval_top_k` (1..500, default 50), `rerank_top_k`
(1..50, default 8), `rrf_k` (>=1, default 60), `semantic_cache_threshold` (0..1, default 0.95),
`env` in `dev|test|prod`. Models: `LLM_MODEL`, `REWRITER_MODEL`, `JUDGE_MODEL`,
`EMBEDDING_MODEL`, `RERANKER_MODEL`. Stores: `QDRANT_URL`, `QDRANT_COLLECTION`, `DATABASE_URL`,
`REDIS_URL`. `get_settings()` is `lru_cache`d; `core/container.py::build_container` is the only
place that turns settings into clients, and it opens no connections and loads no models.

### Metrics
`core/metrics.py`, exposed at `GET /metrics` via `prometheus_client.generate_latest()`:

| Name | Type | Labels | Observed in |
|---|---|---|---|
| `rag_requests_total` | Counter | `route`, `status` | `_request_id_middleware` (route is the raw path, so `/documents/{id}` is high-cardinality) |
| `rag_request_latency_seconds` | Histogram | `route` | `_request_id_middleware` |
| `rag_stage_latency_seconds` | Histogram, buckets 5 ms to 30 s | `stage` in `rewrite, embed, search, rerank, generate` | `AnswerService.answer` via `observe_stages` (cache hits skip it) |
| `rag_cache_hits_total` | Counter | none | `AnswerService.answer` |

### Rate limiting
None in this service. There is no per-client throttle on `/query` or `/ingest`. Retries toward
Anthropic are bounded (`tenacity`, 3 attempts, exponential jitter 1..10 s, SDK retries disabled).
Rate limiting and budgets are the responsibility of the separate LLM gateway project;
`AnthropicLLMClient(base_url=...)` exists so this service can be pointed at it.

### Async and CPU policy
I/O is `async` end to end (asyncpg, redis.asyncio, AsyncQdrantClient, AsyncAnthropic). CPU-bound
model work never runs on the event loop: `FastEmbedEmbedder.embed_query/embed_documents`,
`QdrantVectorStore._sparse_query/_sparse_docs` and `CrossEncoderReranker._score` all go through
`asyncio.to_thread`. Models are lazy-loaded on first call, so the API boots without importing
torch. Bulk document embedding lives in the worker (`max_jobs=2`), not the API.

## 6. Decision log

| ADR | Decision | Where it lives in code |
|---|---|---|
| [ADR-001](adr/001-hybrid-search-rrf.md) | Fuse BM25 + dense with RRF, not weighted sum | `QdrantVectorStore.hybrid_search` (server-side `Fusion.RRF`), `services/fusion.py::reciprocal_rank_fusion` (`RRF_K=60`, reference impl) |
| [ADR-002](adr/002-separate-ingestion-worker.md) | Ingestion in a separate ARQ worker | `workers/ingest.py`, `api/routes/ingest.py`, `Container.queue()` |
| [ADR-003](adr/003-structure-aware-chunking.md) | Structure-aware chunking, tables never split | `services/chunking.py::split_structure_aware`; `split_fixed` kept for the ablation |
| [ADR-004](adr/004-postgres-source-of-truth.md) | Postgres is source of truth, Qdrant an index | `adapters/postgres*.py`, `alembic/versions/0001_initial.py`, write order in `ingest_document` |
| [ADR-005](adr/005-local-embeddings.md) | Local `bge-m3` via fastembed, no hosted embeddings API | `adapters/embeddings.py::FastEmbedEmbedder`, `EMBEDDING_MODEL` |
| [ADR-006](adr/006-cross-encoder-reranker.md) | Cross-encoder rerank top-50 to top-8 | `adapters/reranker.py::CrossEncoderReranker`, `MAX_RERANK_BATCH=32`, `RETRIEVAL_TOP_K`, `RERANK_TOP_K` |

## 7. Deployment

| | Local (`infra/docker/compose.yml`) | AWS (`infra/terraform`) |
|---|---|---|
| api | `api` service, `python -m agentic_rag`, port 8000 | ECS Fargate task (1 vCPU / 4 GiB) behind ALB :80 |
| worker | `worker` service, `arq ...WorkerSettings`, mounts `./data/corpus:/app/data/corpus:ro` | ECS Fargate task (1 vCPU / 4 GiB), same image, different command |
| qdrant | `qdrant/qdrant:v1.12.4`, volume `qdrant-data` | ECS Fargate task (0.5 vCPU / 2 GiB), EFS storage, Cloud Map DNS `qdrant.<name>` |
| postgres | `postgres:16-alpine`, volume `postgres-data` | RDS Postgres 16, `db.t4g.micro`, private subnet |
| redis | `redis:7-alpine` | ElastiCache `cache.t4g.micro` |
| migrations | `migrate` one-shot service (`alembic upgrade head`); api and worker wait for it to complete | one-off `aws ecs run-task` with a command override |
| secrets | `.env` via `env_file`; in-network hostnames set in `environment` | SSM Parameter Store SecureString injected as task `secrets` |
| model weights | named volume `model-cache` at `/home/app/.cache` (`HF_HOME`, `FASTEMBED_CACHE_PATH`) | downloaded on task start (no persistent cache) |
| observability | opt-in `--profile observability`: Prometheus 9090 + Grafana 3000 scraping `/metrics` | CloudWatch logs only |
| rollout | `make dev` rebuilds | CI `build-push` tags `:sha` and `:latest`; `deploy` force-redeploys `api` and `worker` |

```mermaid
flowchart LR
    subgraph aws["AWS, single region, one task each"]
        ALB["ALB :80"] --> API["ECS api :8000"]
        API --> RDS[("RDS Postgres 16")]
        API --> EC[("ElastiCache Redis")]
        API --> QD["ECS qdrant on EFS"]
        WK["ECS worker"] --> EC
        WK --> RDS
        WK --> QD
        SSM["SSM SecureString ANTHROPIC_API_KEY"] -.-> API
        SSM -.-> WK
    end
    GH["GitHub Actions ci.yml"] -->|push image| ECR["ECR agentic-rag"]
    GH -->|"update-service --force-new-deployment"| API
    GH --> WK
```
