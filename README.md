# agentic-rag — citation-checked answers over RBI circulars, with an eval gate in CI

A production-shaped RAG service over messy regulatory PDFs (Reserve Bank of India
circulars and master directions: tables, numbered sections, annexes). Hybrid
retrieval (BM25 + dense, fused with RRF), cross-encoder reranking, LLM query
rewriting, citation mapping back to the exact chunk, and a 90-question golden set
whose faithfulness score gates every pull request. Ingestion runs as a separate
worker; Postgres is the source of truth and Qdrant is an index.

## Results

Ablation on the 90-question golden set (`tests/evals/golden.jsonl`). Each row adds
one stage on top of the previous one. Numbers are produced by `uv run python -m tests.evals.ablation` and
written to `eval-results/ablation.md`; the table below is the latest committed run.

| Configuration            | Faithfulness | Ctx Precision | Ctx Recall | Citation Acc | p95 latency |
|--------------------------|-------------:|--------------:|-----------:|-------------:|------------:|
| Naive dense (top-8)      | _pending first run_ | | | | |
| + Hybrid BM25+dense (RRF)| _pending first run_ | | | | |
| + Cross-encoder rerank   | _pending first run_ | | | | |
| + Query rewrite (full)   | _pending first run_ | | | | |

Chunking ablation (same pipeline, different `ChunkStrategy`): see [docs/evals.md](docs/evals.md).

> The CI job `eval-gate` fails the PR if faithfulness drops more than 5% below
> `tests/evals/baseline.json`. The baseline is updated deliberately, by commit.

## Architecture

```mermaid
flowchart LR
    C[Client] -->|POST /query| API[FastAPI]
    API --> RW[Query rewriter<br/>small LLM call]
    RW --> VS[(Qdrant<br/>dense + bm25 named vectors<br/>server-side RRF)]
    VS -->|top-50| RR[Cross-encoder reranker<br/>bge-reranker-v2-m3]
    RR -->|top-8| GEN[LLM<br/>answer with [n] citations]
    GEN --> API
    API -.semantic cache.-> R[(Redis)]
    API --> PG[(Postgres<br/>documents · chunks · eval_runs)]
    W[Ingest worker<br/>ARQ] --> PG
    W --> VS
    API -->|enqueue| R
    R --> W
```

- **Hexagonal layout.** `api → services → adapters/domain`. Routes never touch Qdrant; they call a service that depends on a `VectorStore` protocol, so the store can be swapped for pgvector or faked in tests.
- **Hybrid retrieval fused with RRF** rather than a weighted sum, because BM25 and cosine scores live on different scales ([ADR-001](docs/adr/001-hybrid-search-rrf.md)).
- **Ingestion is a separate worker process.** Ingestion is bursty and slow; serving must stay fast. Different scaling profiles, different processes ([ADR-002](docs/adr/002-separate-ingestion-worker.md)).
- **Structure-aware chunking** keeps tables whole and carries the heading path. It moved context recall more than the embedding model did ([ADR-003](docs/adr/003-structure-aware-chunking.md)).
- **Postgres is the source of truth**, Qdrant is a rebuildable index ([ADR-004](docs/adr/004-postgres-source-of-truth.md)).

Full design, sequence diagrams and data model: [docs/architecture.md](docs/architecture.md).

## Demo

```bash
curl -s localhost:8000/query -H 'content-type: application/json' \
  -d '{"question": "What is the minimum Liquidity Coverage Ratio a scheduled commercial bank must maintain?"}' | jq
```

Returns the answer, `[n]`-style citations mapped to chunk ids, the chunk headings and
page numbers, and per-stage latency (`rewrite`, `embed`, `search`, `rerank`, `generate`).

## Quickstart

```bash
git clone <repo> && cd agentic-rag
cp .env.example .env            # add ANTHROPIC_API_KEY
make dev                        # docker compose: qdrant, postgres, redis, migrate, api, worker
```

Full setup, credentials and troubleshooting: [SETUP.md](SETUP.md)

Then, in another shell:

```bash
uv run python scripts/download_corpus.py      # ~12 public RBI PDFs into data/corpus/
make ingest                                   # enqueue them; worker indexes in the background
make eval                                     # run the golden set, print the ablation row
```

Local development without Docker for the app itself: `uv sync --extra dev --extra eval`,
start the three stores from compose, then `uv run python -m agentic_rag`.

## Key design decisions

1. RRF over weighted-sum fusion: no cross-scale normalisation to tune ([ADR-001](docs/adr/001-hybrid-search-rrf.md)).
2. Separate ingestion worker over inline/background tasks ([ADR-002](docs/adr/002-separate-ingestion-worker.md)).
3. Structure-aware chunking over fixed-size ([ADR-003](docs/adr/003-structure-aware-chunking.md)).
4. Postgres as source of truth, Qdrant as index ([ADR-004](docs/adr/004-postgres-source-of-truth.md)).
5. Local `bge-m3` embeddings over a hosted API ([ADR-005](docs/adr/005-local-embeddings.md)).
6. Cross-encoder reranker top-50 → top-8, and the latency it costs ([ADR-006](docs/adr/006-cross-encoder-reranker.md)).

## What failed / what I'd do differently

- **Fixed-size chunking destroyed table rows.** Risk-weight tables lost their row labels; numeric questions had the worst context recall. Switched to structure-aware chunking that never splits a detected table block.
- **Weighted score fusion was fragile.** A single alpha tuned on 20 questions regressed when the corpus doubled. RRF removed the parameter.
- **Reranking on CPU is the p95.** The cross-encoder is the largest faithfulness gain and the largest latency cost. Batching at 32 and lazy loading keep it bounded; GPU is the next knob.
- **Semantic cache is a linear scan** over Redis entries. Fine under a few thousand entries; the upgrade path is a Qdrant collection keyed on query embeddings.
- **Ragas judge variance.** Faithfulness moves ±0.02 run to run with the same code. The CI gate uses a 5% band, not equality, for that reason.

## Operations

- `GET /health` reports each dependency (qdrant, postgres, redis) and returns 503 if any is down.
- `GET /metrics` is Prometheus text: request rate, per-stage latency histograms, cache hits.
- Logs are structured JSON with `request_id` bound on every line (`X-Request-ID` header is honoured).
- `infra/terraform` provisions ECS Fargate (api + worker + qdrant on EFS), RDS Postgres, ElastiCache Redis, ECR and an ALB. `infra/docker/compose.yml` is the local equivalent.
- CI: lint → unit → integration → **eval gate** → build → push to ECR → deploy. See [.github/workflows/ci.yml](.github/workflows/ci.yml).

## Project docs

[architecture.md](docs/architecture.md) · [codebase-guide.md](docs/codebase-guide.md) · [evals.md](docs/evals.md) · [api.md](docs/api.md) · [ADRs](docs/adr/) · [CONTRIBUTING.md](CONTRIBUTING.md)
