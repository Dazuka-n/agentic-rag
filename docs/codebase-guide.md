# Codebase guide

## How to read this codebase

Read in dependency order, inside out: `core/config` (what can be configured), `domain`
(the nouns and the ports), `adapters` (the only I/O), `services` (pure-ish orchestration),
`api` and `workers` (the two entry points), then `tests/evals` (how quality is measured).
Every file below is small enough to read top to bottom; the whole `src/` tree is under
2,000 lines.

**Dependency rule** (from `CONTRIBUTING.md`): `api -> services -> adapters / domain`.
Nothing imports `api`. Services import only `domain` and `core`, never an adapter.
Adapters implement the `typing.Protocol` classes in `domain/ports.py`. `core/container.py`
is the single composition root that knows concrete adapters. One known violation:
`adapters/reranker.py` imports `MAX_RERANK_BATCH` from `services/retrieval.py`.

## Module map

| Path | Responsibility | Key classes / functions |
|---|---|---|
| `src/agentic_rag/__main__.py` | `python -m agentic_rag` starts uvicorn with the app factory | `uvicorn.run("agentic_rag.api.app:create_app", factory=True)` |
| `core/config.py` | Typed env settings, fail fast | `Settings`, `get_settings()` |
| `core/container.py` | Composition root, wires adapters into services | `Container`, `build_container()`, `Container.queue()`, `Container.close()` |
| `core/exceptions.py` | App error hierarchy with HTTP status per class | `AppError`, `RetrievalError` 503, `UpstreamLLMError` 502, `NotFoundError` 404, `ValidationError` 422, `IngestionError`, `ConfigError` |
| `core/logging.py` | structlog JSON + request_id contextvar | `configure_logging()`, `get_logger()`, `request_context()` |
| `core/metrics.py` | Prometheus singletons | `REQUESTS_TOTAL`, `REQUEST_LATENCY`, `STAGE_LATENCY`, `CACHE_HITS`, `observe_stages()`, `STAGES` |
| `domain/models.py` | Frozen pydantic entities | `Document`, `PageText`, `Chunk`, `ScoredChunk`, `Citation`, `Query`, `Answer`, `ChunkStrategy`, `DocumentStatus` |
| `domain/ports.py` | Protocols services depend on | `Embedder`, `VectorStore`, `Reranker`, `QueryRewriter`, `LLMClient`, `SemanticCache`, `ChunkRepository` |
| `adapters/cache.py` | Semantic cache over one Redis hash | `RedisSemanticCache`, `cosine()`, `CACHE_KEY`, `DEFAULT_TTL_S`, `DEFAULT_MAX_ENTRIES` |
| `adapters/embeddings.py` | Dense embeddings via fastembed (ONNX, CPU) | `FastEmbedEmbedder`, `FALLBACK_MODEL`, `EMBED_BATCH_SIZE` |
| `adapters/llm.py` | Anthropic Messages API with tenacity retries | `AnthropicLLMClient`, `MAX_ATTEMPTS`, `_RETRYABLE` |
| `adapters/pdf.py` | PyMuPDF page extraction | `extract_pages()` |
| `adapters/postgres.py` | Async SQLAlchemy repositories | `PostgresChunkRepository`, `DocumentRepository`, `SAVE_BATCH` |
| `adapters/postgres_models.py` | ORM tables, shared with alembic | `Base`, `DocumentRow`, `ChunkRow`, `EvalRunRow` |
| `adapters/reranker.py` | Cross-encoder reranker | `CrossEncoderReranker` |
| `adapters/vector_store.py` | Qdrant hybrid index (dense + bm25, RRF) | `QdrantVectorStore`, `DENSE_VECTOR`, `SPARSE_VECTOR`, `SPARSE_MODEL`, `UPSERT_BATCH`, `_point_id()` |
| `services/answer.py` | Cache check, retrieve, prompt, cite, cache put | `AnswerService`, `SYSTEM_PROMPT`, `MAX_ANSWER_TOKENS`, `_format_contexts()` |
| `services/chunking.py` | Pure chunkers, two strategies | `split_structure_aware()`, `split_fixed()`, `detect_heading()`, `is_table_block()`, `_Builder` |
| `services/citations.py` | Bracket markers to `Citation` objects | `build_citation_map()`, `strip_unsupported_markers()`, `QUOTE_CHARS` |
| `services/fusion.py` | Reference RRF implementation | `reciprocal_rank_fusion()`, `RRF_K` |
| `services/retrieval.py` | rewrite, embed, search, rerank with ablation flags | `RetrievalService`, `MAX_RERANK_BATCH`, `_timed()` |
| `services/rewrite.py` | Small-LLM query rewrite with graceful fallback | `QueryRewriteService`, `MIN_WORDS_TO_REWRITE`, `MAX_REWRITE_TOKENS` |
| `api/app.py` | App factory, lifespan, request-id middleware | `create_app()`, `_lifespan()`, `_request_id_middleware()`, `REQUEST_ID_HEADER` |
| `api/deps.py` | FastAPI dependency returning the container | `get_container()` |
| `api/errors.py` | `AppError` to JSON mapping | `register_exception_handlers()`, `app_error_handler()`, `unhandled_error_handler()` |
| `api/schemas.py` | Wire models, separate from domain | `QueryRequest`, `QueryResponse.from_answer()`, `ContextOut`, `IngestRequest`, `IngestResponse`, `DocumentResponse`, `HealthResponse` |
| `api/routes/query.py` | `POST /query` | `post_query()` |
| `api/routes/ingest.py` | `POST /ingest`, `GET /documents/{id}` | `post_ingest()`, `get_document()`, `document_id_for()` |
| `api/routes/health.py` | `GET /health`, `GET /metrics` | `get_health()`, `get_metrics()`, `_probe()`, `HEALTH_TIMEOUT_S` |
| `workers/ingest.py` | ARQ worker process | `ingest_document()`, `WorkerSettings`, `startup()`, `shutdown()`, `_local_path()` |
| `tests/evals/run.py` | Golden-set runner, one config, optional gate | `CONFIGS`, `run_config()`, `compute_ragas()`, `summarize()`, `write_results()`, `store_run()`, `main()` |
| `tests/evals/ablation.py` | Runs all four configs, writes `eval-results/ablation.md` | `main()` |
| `tests/evals/gate.py` | Pure regression check | `check_regression()`, `format_table()`, `GateRow`, `GateResult` |
| `tests/evals/metrics.py` | Custom metrics: citation judge, numeric match | `citation_accuracy()`, `exact_numeric_match()`, `extract_numbers()`, `claim_for_citation()`, `JUDGE_SYSTEM` |
| `tests/evals/golden.jsonl` | 90 question/answer rows | fields `id, question, ground_truth, source_hint, category, difficulty` |
| `tests/evals/baseline.json` | Gate baseline, updated by commit | `faithfulness`, `context_precision`, `context_recall`, `citation_accuracy`, `answer_relevancy`, `p95_latency_ms` |

Supporting, not covered below: `alembic/` (migration `0001_initial` mirrors `postgres_models`),
`scripts/download_corpus.py` (manifest of 12 RBI PDFs, resumable download),
`scripts/ingest.py` (POST each PDF, `--wait` polls `/documents/{id}`),
`scripts/seed_eval_corpus.py` (calls `ingest_document` in-process for CI),
`scripts/load_test.js` (k6 script).

## Deep dives

### core/config.py
**Purpose:** one `Settings` class holding every knob the app reads, loaded from env and `.env`.
**Why it exists separately:** config is validated once; nothing else reads `os.environ`.
**Inputs-outputs:** env vars in; a frozen-by-convention `Settings` out via `get_settings()` (`lru_cache(maxsize=1)`).
**Collaborators:** `build_container`, `api/app._lifespan`, `workers/ingest.startup`, `WorkerSettings.redis_settings`, eval runner.
**Extension points:** add a field with a `Field(ge=..., le=...)` bound; it is immediately an env var.
**Gotchas:** `anthropic_api_key` is the only required field, so an API without a key dies in lifespan, not at import. `WorkerSettings` calls `get_settings()` at class-definition time, so importing `workers.ingest` without a key fails. `extra="ignore"` means typos in `.env` are silent.

### core/container.py
**Purpose:** build every adapter and service once per process and hand them out as one `Container` dataclass.
**Why it exists separately:** the only module allowed to import concrete adapters (hexagonal rule).
**Inputs-outputs:** `Settings` in; `Container` out. `build_container` opens no connections and loads no models.
**Collaborators:** everything in `adapters/` and `services/`; consumed by `api/deps.get_container` and the worker `startup`.
**Extension points:** swap an adapter here (pgvector for `QdrantVectorStore`) without touching services.
**Gotchas:** `Container` is typed with concrete adapter classes, not ports, so tests fake at the service level instead. `queue()` lazily opens an ARQ pool on first `/ingest`. `vector_store` receives `embedder.dimension`, which triggers a fastembed metadata lookup (no download) at build time.

### core/exceptions.py
**Purpose:** typed failures with a default `status_code` per class.
**Why it exists separately:** services raise domain errors without knowing HTTP; `api/errors.py` maps them once.
**Inputs-outputs:** message (and optional `status_code` override) in; exception with `.message`, `.status_code`.
**Collaborators:** raised by adapters and the worker; caught by `api/errors.py`.
**Extension points:** subclass `AppError`, set `status_code`; the handler needs no change.
**Gotchas:** `UpstreamLLMError` has a different constructor (`provider, status, detail`). `IngestionError` defaults to 500; `/ingest` passes `status_code=409` explicitly. `ValidationError` shadows the pydantic name; import carefully.

### core/logging.py
**Purpose:** structlog configuration and the `request_context` binder.
**Why it exists separately:** both processes (API and worker) need the same JSON format.
**Inputs-outputs:** level and `json_output` flag in; a configured global structlog.
**Collaborators:** `api/app` (middleware), `workers/ingest` (per job), `api/errors` (reads `request_id` from contextvars).
**Extension points:** add processors (e.g. OpenTelemetry trace id) to the list in `configure_logging`.
**Gotchas:** `PrintLoggerFactory(sys.stdout)` bypasses stdlib logging, so third-party `logging` output (uvicorn, sqlalchemy) is not JSON. `request_context` generates `uuid4().hex[:12]` when no id is given.

### core/metrics.py
**Purpose:** Prometheus counters and histograms as module singletons.
**Why it exists separately:** registered on the default registry at import, so `/metrics` works even before the container exists.
**Inputs-outputs:** `observe_stages(latency_ms)` converts ms to seconds into `rag_stage_latency_seconds`.
**Collaborators:** `api/app` middleware (`rag_requests_total`, `rag_request_latency_seconds`), `AnswerService` (`rag_cache_hits_total`, stages).
**Extension points:** new stage names flow through automatically; `STAGES` is documentation only.
**Gotchas:** custom buckets 5 ms to 30 s because embed and generate live at opposite ends. Route label is the raw URL path.

### domain/models.py
**Purpose:** immutable entities (`frozen=True, extra="forbid"`).
**Why it exists separately:** no I/O; shared vocabulary for every layer.
**Inputs-outputs:** constructors only; `Answer.model_dump_json()` is the cache wire format.
**Collaborators:** everything.
**Extension points:** add fields with defaults; `extra="forbid"` means old cached `Answer` JSON with unknown keys fails to parse.
**Gotchas:** `ScoredChunk.source` is a free string (`dense|sparse|rrf|rerank`), not an enum. `Query.rewritten` doubles as a control flag: non-None skips the rewriter. `Chunk.heading_path` is a tuple; Postgres and Qdrant store it as a list.

### domain/ports.py
**Purpose:** `Protocol` interfaces for every external capability.
**Why it exists separately:** services depend on these, so unit tests use plain fake classes with no mocking library.
**Inputs-outputs:** signatures only.
**Collaborators:** implemented by `adapters/*`; consumed by `services/*`.
**Extension points:** a new backend only needs the methods present (structural typing).
**Gotchas:** `ChunkRepository` covers chunks only; `DocumentRepository` has no port and is used concretely by routes and worker. `Embedder` is dense-only; BM25 sparse vectors are built inside `QdrantVectorStore`.

### adapters/cache.py
**Purpose:** `RedisSemanticCache`: answers keyed by query embedding, matched by cosine.
**Why it exists separately:** caching is optional (eval runner passes `cache=None`).
**Inputs-outputs:** `get(dense) -> answer_json | None`; `put(dense, answer_json)`.
**Collaborators:** `AnswerService`; Redis hash `rag:cache`.
**Extension points:** replace with a Qdrant collection keyed on query vectors when entries grow.
**Gotchas:** `get` does `HGETALL` and a Python linear scan over every entry per lookup (marked `ponytail:` in code, fine to a few thousand). Eviction drops the entire hash when `hlen >= 2000`. TTL (3600 s) is on the whole hash and is refreshed by every `put`, so a busy cache never expires between evictions. Threshold 0.95 is on the raw question embedding, not the rewrite.

### adapters/embeddings.py
**Purpose:** `FastEmbedEmbedder`, dense vectors on CPU via fastembed/ONNX (ADR-005).
**Why it exists separately:** isolates the model choice behind `Embedder`.
**Inputs-outputs:** text in; `list[float]` out. `dimension` from model metadata without downloading weights.
**Collaborators:** `AnswerService` (cache key), `RetrievalService`, worker, `build_container` (dimension).
**Extension points:** change `EMBEDDING_MODEL`; any model in `TextEmbedding.list_supported_models()` works.
**Gotchas:** if the configured model is not in fastembed's list it silently falls back to `FALLBACK_MODEL = "BAAI/bge-base-en-v1.5"` (768-dim) with one warning log. Switching models changes `dimension`, which breaks an existing collection; drop and re-index. `embed_query` uses `query_embed`, `embed_documents` uses `embed` (batch 64), which matters for asymmetric models.

### adapters/llm.py
**Purpose:** `AnthropicLLMClient.complete(system, user, model, max_tokens) -> str`.
**Why it exists separately:** one place for retries and error translation.
**Inputs-outputs:** prompt strings in; concatenated text blocks out; raises `UpstreamLLMError`.
**Collaborators:** `AnswerService`, `QueryRewriteService`, `citation_accuracy` judge.
**Extension points:** `base_url` to point at an LLM gateway.
**Gotchas:** SDK `max_retries=0`; tenacity owns the policy (3 attempts, jitter 1..10 s, only `RateLimitError`, `InternalServerError`, `APIConnectionError`). Non-retryable 4xx becomes a 502 immediately. No streaming, no tool use, `temperature` is left at default.

### adapters/pdf.py
**Purpose:** `extract_pages(path) -> list[PageText]` with PyMuPDF.
**Why it exists separately:** the API image never imports pymupdf; the import is inside the function.
**Inputs-outputs:** file path in; 1-based page texts out; `IngestionError` on open/parse failure.
**Collaborators:** worker only.
**Extension points:** OCR for scanned circulars would go here, returning the same `PageText`.
**Gotchas:** uses `get_text("text")` on purpose; "blocks" and "words" modes lose the multi-space column gaps `is_table_block` relies on.

### adapters/postgres.py
**Purpose:** `PostgresChunkRepository` (chunks) and `DocumentRepository` (document lifecycle).
**Why it exists separately:** all SQL in one file; Postgres is the source of truth (ADR-004).
**Inputs-outputs:** domain objects in and out; `NotFoundError` on missing document.
**Collaborators:** worker, `/ingest`, `/documents/{id}`.
**Extension points:** a `get_chunks_for_document` for re-indexing from Postgres is the obvious next method.
**Gotchas:** `save_chunks` is `INSERT ... ON CONFLICT (id) DO UPDATE` in batches of 500; a re-ingest that produces fewer chunks leaves stale higher-ordinal rows in Postgres (Qdrant side is cleaned by `delete_document`). `upsert_document` excludes `created_at` and never bumps `version`. `get_chunks` preserves request order and drops unknown ids.

### adapters/postgres_models.py
**Purpose:** SQLAlchemy declarative tables `documents`, `chunks`, `eval_runs`.
**Why it exists separately:** shared by repositories and `alembic/env.py`.
**Inputs-outputs:** schema only.
**Collaborators:** `adapters/postgres.py`, alembic.
**Extension points:** add a column here and a migration under `alembic/versions/`.
**Gotchas:** `EvalRunRow` is not what `tests/evals/run.py::store_run` writes; the runner creates its own `eval_runs` shape with `CREATE TABLE IF NOT EXISTS` and its insert fails (warns, continues) against the migrated table. `status` and `strategy` are plain strings, not DB enums.

### adapters/reranker.py
**Purpose:** `CrossEncoderReranker` over `sentence_transformers.CrossEncoder` (ADR-006).
**Why it exists separately:** torch import is lazy; the API starts without it.
**Inputs-outputs:** query + candidates in; `top_k` `ScoredChunk(source="rerank")` out.
**Collaborators:** `RetrievalService`.
**Extension points:** a GPU is a config change (`CrossEncoder(device=...)`), not a code change elsewhere.
**Gotchas:** batches of `MAX_RERANK_BATCH = 32` imported from `services/retrieval.py` (the one adapter-to-service import). Scores are raw cross-encoder logits, not comparable to RRF scores. Reranks `chunk.text` only; `heading_path` is not in the pair. First call downloads ~1 GB of weights.

### adapters/vector_store.py
**Purpose:** `QdrantVectorStore`: hybrid collection with named `dense` and `bm25` vectors, server-side RRF (ADR-001).
**Why it exists separately:** the only module that knows Qdrant types.
**Inputs-outputs:** `hybrid_search(query, dense, limit)`, `dense_search`, `upsert(chunks, dense)`, `delete_document`, `ensure_collection`; raises `RetrievalError`.
**Collaborators:** `RetrievalService`, worker.
**Extension points:** metadata filters (by `document_id`) would be a `query_filter` on `_query`.
**Gotchas:** `rrf_k` is stored but never sent; Qdrant's `Fusion.RRF` uses its own constant, so `RRF_K` only governs the Python reference in `services/fusion.py`. Point ids are `uuid5(NAMESPACE_URL, chunk.id)`, not the chunk id. Sparse vectors are computed in this adapter (fastembed `Qdrant/bm25`, `Modifier.IDF`), so the BM25 vocabulary is per model, not per corpus. `delete_document` has no try/except, so a Qdrant error there surfaces as a 500 in the worker log, not a `RetrievalError`.

### services/answer.py
**Purpose:** `AnswerService.answer(Query) -> Answer`: cache, retrieve, generate, cite, cache put.
**Why it exists separately:** generation and citation policy, independent of transport.
**Inputs-outputs:** `Query` in; `Answer` with `citations`, `contexts`, `latency_ms`, `is_cached`.
**Collaborators:** `RetrievalService`, `LLMClient`, `SemanticCache | None`, `Embedder`, `core/metrics`.
**Extension points:** `SYSTEM_PROMPT` and `_format_contexts` define the prompt contract with the citation parser.
**Gotchas:** with a cache, the raw question is embedded once for the key and the rewritten text is embedded again inside retrieval; `timings["embed"]` is overwritten by the second. Cache hits return the cached `Answer` with the new `Query` attached and skip `observe_stages`. Citations are built from the raw LLM text; the stripped text is what the client sees.

### services/chunking.py
**Purpose:** pure chunkers `split_structure_aware` and `split_fixed` (ADR-003).
**Why it exists separately:** no I/O, fully unit-tested, both strategies kept for the ablation.
**Inputs-outputs:** `Sequence[PageText]` + `document_id` in; `list[Chunk]` with ids `f"{document_id}:{ordinal}"`.
**Collaborators:** worker; `ChunkStrategy` enum.
**Extension points:** heading heuristics in `detect_heading` (`_NUMBERED_HEADING`, `_ANNEX_HEADING`, ALL-CAPS); table detection in `_is_table_line` (2+ pipes or 3+ double-space gaps).
**Gotchas:** chunk ids are deterministic by position, so re-ingesting a changed PDF overwrites ids with different text (ADR-004 relies on this for idempotent retries). Tables are never split and may exceed `max_chars` (1500). Unnumbered headings (ALL CAPS, Annex) reset `heading_path` to top level. `split_fixed` rejects `overlap >= max_chars`.

### services/citations.py
**Purpose:** map `[n]` markers in LLM output to `Citation` objects and strip invalid markers.
**Why it exists separately:** pure functions, tested without an LLM.
**Inputs-outputs:** answer text + contexts in; `tuple[Citation, ...]` in first-appearance order, deduplicated.
**Collaborators:** `AnswerService`; `tests/evals/metrics.citation_accuracy` relies on the same numbering.
**Extension points:** `QUOTE_CHARS = 200` caps `Citation.quote`.
**Gotchas:** out-of-range markers are dropped silently, never raised. `_MARKER` accepts up to 3 digits, so `[2024]` in regulatory text is not matched but `[100]` is and would be stripped. `Citation.page` is `page_start` only.

### services/fusion.py
**Purpose:** `reciprocal_rank_fusion(rankings, k=RRF_K)` reference implementation.
**Why it exists separately:** documents the algorithm Qdrant runs server-side; used by unit tests and ablations.
**Inputs-outputs:** several ranked lists in; one deduplicated list, `source="rrf"`, descending.
**Collaborators:** none at runtime; `QdrantVectorStore` performs the real fusion.
**Extension points:** weighted RRF would be a per-ranking multiplier here.
**Gotchas:** this function is not on the request path. `RRF_K = 60` and `Settings.rrf_k` are not wired into Qdrant.

### services/retrieval.py
**Purpose:** `RetrievalService.retrieve(Query) -> (contexts, timings)`: rewrite, embed, search, rerank.
**Why it exists separately:** every stage is a flag (`use_hybrid`, `use_rerank`, `use_rewrite`) so `tests/evals/run.py::CONFIGS` runs ablations through the same code.
**Inputs-outputs:** `Query` in; up to `rerank_top_k` `ScoredChunk` plus ms per stage that ran.
**Collaborators:** `Embedder`, `VectorStore`, `Reranker`, `QueryRewriter` ports.
**Extension points:** add a stage by wrapping it in `_timed(name, timings, coro)`.
**Gotchas:** `Query.top_k` overrides the search `limit` but not `rerank_top_k`. Rewriting is skipped whenever `query.rewritten` is already set (that is how `use_rewrite=false` on the API works). Without rerank, results are truncated in search order. `MAX_RERANK_BATCH` lives here but is only used by the adapter.

### services/rewrite.py
**Purpose:** `QueryRewriteService.rewrite(text) -> str` with a small model.
**Why it exists separately:** rewriting is an optimisation that must never fail a request.
**Inputs-outputs:** question in; search text out; falls back to input.
**Collaborators:** `LLMClient` with `REWRITER_MODEL`.
**Extension points:** `_SYSTEM` prompt; `MIN_WORDS_TO_REWRITE = 6`, `MAX_REWRITE_TOKENS = 128`.
**Gotchas:** questions under 6 words skip the LLM entirely, so short queries show no `rewrite` stage timing. Only `UpstreamLLMError` is caught; any other exception propagates.

### api/app.py
**Purpose:** `create_app()` factory, lifespan, request-id middleware, router registration.
**Why it exists separately:** importing it loads no models and opens no connections.
**Inputs-outputs:** HTTP in; `X-Request-ID` echoed on every response.
**Collaborators:** `build_container` (lifespan), `register_exception_handlers`, three routers, metrics.
**Extension points:** CORS, auth or rate limiting would be additional middleware here.
**Gotchas:** metrics are recorded after `call_next`, so exceptions turned into responses by handlers are counted with their final status. `request_context` unbinds on exit, so anything logged after the middleware returns has no `request_id`.

### api/deps.py
**Purpose:** `get_container(request)` returns `app.state.container`.
**Why it exists separately:** routes use `Depends(get_container)` so tests can override it.
**Inputs-outputs:** `Request` in; `Container` out.
**Collaborators:** all routes; `tests/unit/test_api_errors.py` monkeypatches `container_mod.build_container`.
**Extension points:** per-request scoping if a session-per-request were needed.
**Gotchas:** if lifespan did not run (test clients), it lazily builds a real container, which needs `ANTHROPIC_API_KEY` in the environment.

### api/errors.py
**Purpose:** two exception handlers producing `{"error", "type", "request_id"}`.
**Why it exists separately:** the single boundary where `AppError` becomes HTTP.
**Inputs-outputs:** exception in; `JSONResponse` with the class's `status_code`.
**Collaborators:** `core/exceptions`, structlog contextvars for `request_id`.
**Extension points:** add a handler for pydantic `RequestValidationError` to unify the 422 shape.
**Gotchas:** FastAPI validation errors keep the default `{"detail": [...]}` body. Unknown exceptions return the fixed string "internal server error" with `type: InternalError`.

### api/schemas.py
**Purpose:** request/response models separate from domain models.
**Why it exists separately:** the wire format can change without touching `Answer` or `Chunk`.
**Inputs-outputs:** `QueryResponse.from_answer(answer, request_id)` flattens contexts to `ContextOut` (no chunk text).
**Collaborators:** routes.
**Extension points:** return `text` in `ContextOut` if clients need the passage.
**Gotchas:** `QueryRequest.question` is 1..2000 chars, `top_k` 1..500. `Citation` is reused directly from the domain, so its shape is part of the API. `IngestRequest.strategy` is the `ChunkStrategy` enum (`fixed` or `structure_aware`).

### api/routes/query.py
**Purpose:** `POST /query`.
**Why it exists separately:** one route per concern.
**Inputs-outputs:** `QueryRequest` in; `QueryResponse` out.
**Collaborators:** `AnswerService` from the container.
**Extension points:** streaming would need a different `LLMClient` surface.
**Gotchas:** `use_rewrite=false` is implemented by setting `Query.rewritten = question`, which the service treats as already rewritten.

### api/routes/ingest.py
**Purpose:** `POST /ingest` (202) and `GET /documents/{document_id}`.
**Why it exists separately:** the API only registers and enqueues; the worker does the work (ADR-002).
**Inputs-outputs:** `IngestRequest` in; `IngestResponse(job_id, document_id)` out.
**Collaborators:** `DocumentRepository`, ARQ pool via `Container.queue()`.
**Extension points:** `document_id_for(source_uri)` = `sha256(source_uri)[:16]` is the identity rule.
**Gotchas:** `source_uri` must be a path the worker container can open, not the API container (see `scripts/ingest.py --remote-dir`). The 409 branch (`job is None`) is effectively unreachable because ARQ generates a fresh job id each call. Re-posting the same URI resets status to `PENDING` and re-queues.

### api/routes/health.py
**Purpose:** `GET /health` (200 or 503) and `GET /metrics`.
**Why it exists separately:** operational endpoints, no business logic.
**Inputs-outputs:** none in; `HealthResponse(status, dependencies)` with `ok` or `down: <ExceptionName>` per store.
**Collaborators:** `container.qdrant.get_collections()`, `engine.connect()` + `SELECT 1`, `redis.ping()`, each under `HEALTH_TIMEOUT_S = 2.0`.
**Extension points:** add a probe to the `asyncio.gather`.
**Gotchas:** the probe reaches into concrete clients on the container, so it cannot be unit-tested with a stubbed service; it needs real stores (or a fake container exposing `qdrant`, `engine`, `redis`). It does not check the Anthropic API or whether models are loaded. `/metrics` works without a container at all.

### workers/ingest.py
**Purpose:** ARQ job `ingest_document(ctx, source_uri, document_id, strategy) -> chunk count` and `WorkerSettings`.
**Why it exists separately:** CPU-bound ingestion in its own process (ADR-002).
**Inputs-outputs:** local path or `file://` URI in; Qdrant points + Postgres chunks + status `INDEXED` out.
**Collaborators:** `extract_pages`, both chunkers, `FastEmbedEmbedder`, `QdrantVectorStore`, both repositories.
**Extension points:** `_local_path` is where S3/HTTP sources would be fetched.
**Gotchas:** write order is Qdrant first, then Postgres chunks, then status; a crash between leaves `FAILED` (via the `except`), and the retry is idempotent because chunk ids are deterministic. `max_jobs = 2`, `job_timeout = 1800`. Any exception sets `FAILED` and re-raises so ARQ retries; the retry flips status back to `PROCESSING`. `request_id` in logs is the ARQ `job_id`.

### tests/evals/run.py
**Purpose:** run one retrieval config over the golden set, compute metrics, optionally gate.
**Why it exists separately:** the eval is a program, not a pytest; CI calls `python -m tests.evals.run`.
**Inputs-outputs:** `--golden`, `--config`, `--limit`, `--gate`, `--max-drop`, `--out`; writes `eval-results/<ts>-<config>.json`, prints a summary and a markdown row; exit 1 on gate failure.
**Collaborators:** `build_container`, `RetrievalService(**CONFIGS[config])`, `AnswerService(cache=None)`, `citation_accuracy`, `exact_numeric_match`, ragas via `langchain_anthropic`.
**Extension points:** add a config to `CONFIGS`; add a metric key to `RAGAS_METRICS`.
**Gotchas:** ragas is optional; without it, `faithfulness` is missing and the gate fails by design (missing current metric counts as a regression). `store_run` writes an ad hoc `eval_runs` table that conflicts with the alembic schema and only warns. `MAX_CONCURRENCY = 8` questions in flight share one CPU reranker.

### tests/evals/ablation.py
**Purpose:** run all four `CONFIGS` sequentially and write `eval-results/ablation.md`.
**Why it exists separately:** the README table comes from this file, not from `run.py`.
**Inputs-outputs:** `--golden`, `--limit`, `--out`; one JSON per config plus the markdown table.
**Collaborators:** everything in `run.py`.
**Extension points:** none needed; it is a loop over `CONFIGS`.
**Gotchas:** sequential on purpose (shared CPU reranker and one rate limit). Four configs times 90 questions times LLM calls (answer + judge per citation + ragas) is the expensive run.

### tests/evals/gate.py
**Purpose:** `check_regression(current, baseline, max_drop, keys=("faithfulness",))` with no I/O.
**Why it exists separately:** pure, unit-tested in `tests/unit/test_eval_gate.py`.
**Inputs-outputs:** two metric dicts in; `GateResult(passed, rows)` out; `format_table` renders it.
**Collaborators:** `run.py::main`.
**Extension points:** pass more `keys` to gate on context recall or citation accuracy too.
**Gotchas:** the drop is relative (`threshold = baseline * (1 - max_drop)`), not absolute. A key missing from `current` fails (NaN compares false); a key missing from `baseline` is skipped. Only `faithfulness` is gated by default even though `baseline.json` carries six metrics.

### tests/evals/metrics.py
**Purpose:** custom metrics: `citation_accuracy` (LLM judge), `exact_numeric_match`, `extract_numbers`.
**Why it exists separately:** Ragas does not check that each bracket marker points at a supporting chunk.
**Inputs-outputs:** `Answer` + judge `LLMClient` in; fraction of citations judged "yes" out (1.0 when there are no citations).
**Collaborators:** `run.py`; `JUDGE_SYSTEM` prompt, `JUDGE_MAX_TOKENS = 4`, `MAX_PARALLEL_JUDGE_CALLS = 8`.
**Extension points:** `_WORD_NUMBERS` covers a handful of number words only.
**Gotchas:** the judge sees the full chunk text from `answer.contexts`, not the 200-char quote. `claim_for_citation` falls back to the whole answer when a marker is missing from the text. `extract_numbers` accepts Indian lakh grouping (`1,00,000`) and ignores identifiers like `2.1` inside words. An answer with zero citations scores 1.0, which rewards citing nothing.
