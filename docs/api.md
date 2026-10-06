# API reference

Base URL: `http://localhost:8000` (compose) or the ALB DNS name (Terraform). No authentication,
no rate limiting in this service. All bodies are JSON. Schemas live in
`src/agentic_rag/api/schemas.py`; routes in `src/agentic_rag/api/routes/`.

## Conventions

### `X-Request-ID`
`api/app.py::_request_id_middleware` reads `X-Request-ID` from the request. If present it is
reused as-is; if absent a 12-char hex id is generated. The id is bound to every structlog line
for the request, echoed back as the `X-Request-ID` response header on every route (including
errors and `/metrics`), and returned in the `request_id` field of `POST /query` and error bodies.

### Error body
Every `AppError` is mapped by `api/errors.py` to:

```json
{"error": "qdrant query failed: ...", "type": "RetrievalError", "request_id": "3f9c1a2b7d4e"}
```

| Status | `type` | When |
|---|---|---|
| 404 | `NotFoundError` | unknown `document_id` |
| 409 | `IngestionError` | enqueue returned no job (practically unreachable) |
| 422 | `ValidationError` | domain validation (not currently raised by any route) |
| 422 | FastAPI default | pydantic schema failure; body is `{"detail": [...]}`, not the shape above |
| 500 | `IngestionError` | PDF or chunking failure surfaced through the API |
| 500 | `InternalError` | any unexpected exception; message is always `internal server error` |
| 502 | `UpstreamLLMError` | Anthropic error after 3 attempts, e.g. `anthropic returned 429: ...` |
| 503 | `RetrievalError` | Qdrant unreachable or query failed |
| 503 | n/a | `GET /health` when any dependency is down (normal `HealthResponse` body) |

## POST /query

Answer a question over the indexed circulars with inline citations.

Request (`QueryRequest`):

| Field | Type | Constraints | Default |
|---|---|---|---|
| `question` | string | 1..2000 chars | required |
| `top_k` | int or null | 1..500; overrides `RETRIEVAL_TOP_K` for the search stage only | null (50) |
| `use_rewrite` | bool | `false` skips the LLM query rewrite | `true` |

```bash
curl -s localhost:8000/query \
  -H 'content-type: application/json' \
  -H 'X-Request-ID: demo-001' \
  -d '{"question": "What is the minimum Liquidity Coverage Ratio a scheduled commercial bank must maintain?"}' | jq
```

Response `200` (`QueryResponse`):

```json
{
  "answer": "Banks must maintain a minimum LCR of 100% on an ongoing basis [1]. ...",
  "citations": [
    {
      "chunk_id": "9b1f3c2a7e5d4b60:17",
      "document_id": "9b1f3c2a7e5d4b60",
      "quote": "Banks are required to maintain LCR of 100% ... (first 200 characters of the chunk)",
      "page": 4
    }
  ],
  "contexts": [
    {
      "id": "9b1f3c2a7e5d4b60:17",
      "document_id": "9b1f3c2a7e5d4b60",
      "score": 2.73,
      "heading_path": ["2. Liquidity Coverage Ratio", "2.1 Minimum requirement"],
      "page": 4
    }
  ],
  "latency_ms": {"embed": 11.2, "rewrite": 412.0, "search": 38.5, "rerank": 640.1, "generate": 1890.4},
  "is_cached": false,
  "request_id": "demo-001"
}
```

Notes:

- `contexts` are the top-8 passages shown to the LLM in prompt order; marker `[n]` in `answer`
  refers to `contexts[n-1]`. `citations` lists only the markers the model actually used,
  deduplicated, in first-appearance order. Markers with no matching context are stripped.
- `contexts[].score` is the cross-encoder score (`source="rerank"`); passage text is not
  returned, fetch it from Postgres by `id` if needed.
- `latency_ms` keys are the stages that ran. Short questions (under 6 words) skip `rewrite`;
  `use_rewrite=false` also omits it. Cache hits return `is_cached: true`, the cached `answer`,
  `citations` and `contexts`, and the original run's `latency_ms`.
- Semantic cache: the raw question is embedded and matched against earlier questions at cosine
  >= `SEMANTIC_CACHE_THRESHOLD` (0.95); TTL 3600 s.

Errors: 422 (schema), 502 (`UpstreamLLMError`), 503 (`RetrievalError`), 500.

## POST /ingest

Register a document and enqueue it for the worker. Returns immediately with `202`.

Request (`IngestRequest`):

| Field | Type | Constraints | Default |
|---|---|---|---|
| `source_uri` | string | 1..2000 chars; local path or `file://` URI readable **by the worker process** | required |
| `title` | string or null | display title | file name from `source_uri` |
| `strategy` | `"structure_aware"` or `"fixed"` | `ChunkStrategy` | `"structure_aware"` |

```bash
# compose: the worker sees ./data/corpus at /app/data/corpus
curl -s -X POST localhost:8000/ingest \
  -H 'content-type: application/json' \
  -d '{"source_uri": "/app/data/corpus/lcr_framework.pdf", "title": "LCR framework"}' | jq
```

Response `202` (`IngestResponse`):

```json
{"job_id": "4f1c0f3d2a6e4b8f9c7d1e2f3a4b5c6d", "document_id": "9b1f3c2a7e5d4b60"}
```

`document_id` is `sha256(source_uri)[:16]` (`api/routes/ingest.py::document_id_for`), so
re-posting the same URI replaces the document rather than duplicating it: status resets to
`pending`, the worker deletes the old Qdrant points and upserts chunks by id. The API does not
check that the file exists; a bad path shows up as `status: failed` later. Only `file` and
bare-path schemes are supported (`_local_path`); `http://` or `s3://` fail in the worker.

Errors: 422 (schema), 409 (`IngestionError`, see above), 500.

## GET /documents/{document_id}

Poll ingestion status.

```bash
curl -s localhost:8000/documents/9b1f3c2a7e5d4b60 | jq
```

Response `200` (`DocumentResponse`):

```json
{
  "id": "9b1f3c2a7e5d4b60",
  "title": "LCR framework",
  "source_uri": "/app/data/corpus/lcr_framework.pdf",
  "status": "indexed",
  "version": 1
}
```

`status` is one of `pending` (registered, not picked up), `processing` (worker running),
`indexed` (queryable), `failed` (see worker logs, event `ingest_failed`). `version` is
always 1 today. `scripts/ingest.py --wait` polls this endpoint every 3 s.

Errors: 404 (`NotFoundError`).

## GET /health

Probes Qdrant (`get_collections`), Postgres (`SELECT 1`) and Redis (`PING`) concurrently, each
with a 2 s timeout (`HEALTH_TIMEOUT_S`).

```bash
curl -s -w '\n%{http_code}\n' localhost:8000/health
```

Response `200` when every dependency is `ok`, `503` otherwise (`HealthResponse`):

```json
{"status": "ok", "dependencies": {"qdrant": "ok", "postgres": "ok", "redis": "ok"}}
```

```json
{"status": "degraded", "dependencies": {"qdrant": "down: ConnectError", "postgres": "ok", "redis": "ok"}}
```

The Anthropic API and model weights are not probed; the first `/query` after a cold start
still pays model load time. The Dockerfile `HEALTHCHECK` curls this endpoint every 30 s.

## GET /metrics

Prometheus exposition format (`text/plain; version=0.0.4`). No container needed, so it works
even when stores are down.

```bash
curl -s localhost:8000/metrics | grep '^rag_'
```

Series (defined in `core/metrics.py`):

| Metric | Type | Labels |
|---|---|---|
| `rag_requests_total` | counter | `route` (raw path), `status` |
| `rag_request_latency_seconds` | histogram | `route` |
| `rag_stage_latency_seconds` | histogram | `stage` in `rewrite`, `embed`, `search`, `rerank`, `generate` |
| `rag_cache_hits_total` | counter | none |

Plus the default `python_*` and `process_*` collectors from `prometheus_client`.
The compose `observability` profile scrapes this into Prometheus and a provisioned Grafana
dashboard (`infra/docker/grafana/dashboards/agentic-rag.json`).
