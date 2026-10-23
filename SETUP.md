# Setup & Run Guide: agentic-rag

A production-shaped RAG service over RBI circulars (Reserve Bank of India regulatory PDFs). Hybrid retrieval (BM25 + dense embeddings via bge-m3, fused with Reciprocal Rank Fusion), cross-encoder reranking (bge-reranker-v2-m3), LLM query rewriting, citation mapping, 90-question golden set with Ragas + citation-accuracy evals, and a CI eval gate that fails if faithfulness drops >5%. Ingestion runs as a separate ARQ worker; Postgres is the source of truth, Qdrant is a rebuildable index, Redis provides semantic cache.

## Prerequisites

| Tool | Version | Why | Install hint |
|------|---------|-----|--------------|
| Python | ≥3.11 (project uses 3.12) | Required by `requires-python` | `uv python install 3.12` |
| uv | ≥0.5 | Fast package manager, runs scripts | `pipx install uv` or `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Docker Desktop + compose | ≥2.20 | Runs Qdrant, Postgres, Redis, API, worker | Docker Desktop installer |
| make | any | Runs Makefile targets | Git for Windows includes it, or `choco install make` |
| git | ≥2.40 | Version control | Git for Windows |

No GPU required; all models (bge-m3, bge-reranker-v2-m3) run locally on CPU via `fastembed` and `sentence-transformers`.

## Accounts & credentials

| Env var | Where to get it | Plan / scopes | What breaks without it | Approx. cost |
|---------|-----------------|---------------|------------------------|--------------|
| `ANTHROPIC_API_KEY` | https://console.anthropic.com | API key with Messages access | LLM calls (query rewrite, answer generation, eval judge) | Pay-per-token |
| `QDRANT_URL` (optional) | https://cloud.qdrant.io or self-hosted | If not using local Docker Qdrant | Vector search (embeddings have nowhere to go) | Free tier exists |
| AWS credentials (for Terraform) | AWS console → IAM | User with ECS, RDS, ElastiCache, ECR, IAM, SSM permissions | `terraform apply` in `infra/terraform/` | AWS resource charges |
| GitHub secrets (for CI) | Repo → Settings → Secrets | `ANTHROPIC_API_KEY`, `AWS_*` | CI eval gate and deploy steps | Free on GitHub Actions |

`ANTHROPIC_API_KEY` is **required** for the API and evals. Everything else has a local Docker default in `.env.example` and compose.

## Environment variables

From `.env.example` and `src/agentic_rag/core/config.py`:

| Variable | Default | Required? | Meaning |
|----------|---------|-----------|---------|
| `ANTHROPIC_API_KEY` | — | **yes** | Anthropic API key for LLM calls |
| `ANTHROPIC_BASE_URL` | (empty) | no | Route through llm-gateway (e.g. `http://localhost:8080`) |
| `LLM_MODEL` | `claude-sonnet-5-5` | no | Model for answer generation |
| `REWRITER_MODEL` | `claude-haiku-5-5` | no | Model for query rewriting |
| `JUDGE_MODEL` | `claude-sonnet-5-5` | no | Model for Ragas / citation-accuracy judge |
| `QDRANT_URL` | `http://localhost:6333` | no | Qdrant HTTP endpoint |
| `QDRANT_COLLECTION` | `rbi_circulars` | no | Collection name |
| `DATABASE_URL` | `postgresql+asyncpg://rag:rag@localhost:5432/rag` | no | Postgres async connection string |
| `REDIS_URL` | `redis://localhost:6379/0` | no | Redis connection string |
| `EMBEDDING_MODEL` | `BAAI/bge-m3` | no | FastEmbed model id (downloaded on first run) |
| `RERANKER_MODEL` | `BAAI/bge-reranker-v2-m3` | no | Cross-encoder model id |
| `RETRIEVAL_TOP_K` | `50` | no | Initial hybrid search top-k |
| `RERANK_TOP_K` | `8` | no | Reranker output top-k |
| `RRF_K` | `60` | no | Reciprocal Rank Fusion constant |
| `SEMANTIC_CACHE_THRESHOLD` | `0.95` | no | Cosine threshold for Redis semantic cache |
| `LOG_LEVEL` | `INFO` | no | Structlog level |
| `ENV` | `dev` | no | `dev` \| `test` \| `prod` |

> `.env.example` is committed; `.env` is **never** committed (gitignored). Copy `.env.example` → `.env` and fill in your keys.

## Local development (step by step)

```bash
# 1. Clone & enter
git clone <your-fork> agentic-rag && cd agentic-rag

# 2. Environment
cp .env.example .env
# Edit .env and add ANTHROPIC_API_KEY at minimum

# 3. Install Python deps (all extras)
uv sync --all-extras

# 4. Start infra (Qdrant, Postgres, Redis)
docker compose -f infra/docker/compose.yml up -d qdrant postgres redis

# 5. Run migrations
docker compose -f infra/docker/compose.yml run --rm migrate

# 6. Start API (in one terminal)
docker compose -f infra/docker/compose.yml up api

# 7. Start worker (in another terminal)
docker compose -f infra/docker/compose.yml up worker

# 8. Download corpus (RBI PDFs)
uv run python scripts/download_corpus.py

# 9. Ingest corpus (enqueues jobs; worker processes them)
make ingest
# or explicitly: uv run python scripts/ingest.py data/corpus --remote-dir /app/data/corpus --wait

# 10. Smoke test
curl -s localhost:8000/health | jq
curl -s localhost:8000/query -H 'content-type: application/json' \
  -d '{"question": "What is the minimum Liquidity Coverage Ratio a scheduled commercial bank must maintain?"}' | jq
```

### Endpoints to verify

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/health` | GET | Dependency health (qdrant, postgres, redis); 503 if any down |
| `/metrics` | GET | Prometheus text: `rag_requests_total{route,status}`, `rag_request_latency_seconds`, `rag_stage_latency_seconds{stage}`, `rag_cache_hits_total` |
| `/query` | POST | Main RAG endpoint; body: `{"question": "..."}`; returns answer + citations + per-stage latency |
| `/ingest` | POST | Enqueue a document; body: `{"source_uri": "...", "title": "...", "strategy": "structure_aware"}` |
| `/documents/{id}` | GET | Document status (`pending` → `indexing` → `indexed` \| `failed`) |

### Observability (opt-in)

```bash
docker compose -f infra/docker/compose.yml --profile observability up -d
# Prometheus: http://localhost:9090
# Grafana:    http://localhost:3000 (admin/admin, anonymous viewer enabled)
```

## Running tests and evals

| Command | What it runs | Needs |
|---------|--------------|-------|
| `make test-unit` | `pytest tests/unit` (80 tests) | Only Python deps (`uv sync --extra dev`) |
| `make test-integration` | `pytest tests/integration -m integration` | Docker (testcontainers spins up postgres/redis/qdrant) |
| `make test` | Unit + integration | Docker |
| `make eval` | Golden set (90 Qs) → `eval-results/run-<ts>.json` + ablation table | `ANTHROPIC_API_KEY`, running API + stores (local compose is fine) |
| `make eval-gate` | Same as eval but fails if faithfulness drops >5% vs `tests/evals/baseline.json` | Same as eval + baseline file |

### Eval details

- `tests/evals/golden.jsonl` — 90 questions with expected citations.
- `tests/evals/baseline.json` — committed faithfulness baseline (update deliberately by commit).
- `tests/evals/run.py` — runs the set, computes Ragas metrics + citation accuracy (LLM judge).
- `tests/evals/ablation.py` — ablation runner (writes `eval-results/ablation.md`).
- CI gate (`eval-gate` job in `.github/workflows/ci.yml`) runs `make eval-gate` and fails the PR if faithfulness regression >5%.

**Cost estimate**: ~90 questions × 3 LLM calls (rewrite, answer, judge) ≈ 270 calls. At Sonnet 5.5 pricing (~$3/MTok in, ~$15/MTok out) ≈ $0.10–0.30 per run depending on context length.

### Refreshing the baseline

```bash
make eval
# Inspect eval-results/run-<ts>.json → copy faithfulness to tests/evals/baseline.json
# Commit the baseline update
git add tests/evals/baseline.json
git commit -m "chore(eval): update faithfulness baseline to X.XX"
```

## Running in Docker (full stack)

```bash
# Everything including observability
docker compose -f infra/docker/compose.yml --profile observability up --build

# Services and ports:
# qdrant:       6333 (HTTP), 6334 (gRPC)
# postgres:     5432
# redis:        6379
# api:          8000
# worker:       (no external port)
# prometheus:   9090 (observability profile)
# grafana:      3000 (observability profile)

# Volumes (persist across restarts):
# qdrant-data, postgres-data, model-cache, prometheus-data
```

### Rebuild a single service

```bash
docker compose -f infra/docker/compose.yml build api
docker compose -f infra/docker/compose.yml up -d api
```

## Deployment

### Terraform (AWS ECS Fargate)

`infra/terraform/` provisions:
- VPC, subnets, security groups (`network.tf`)
- ECS cluster, Fargate services for API and worker (`ecs.tf`)
- ECR repository (`ecr.tf`)
- RDS Postgres (`rds.tf`)
- ElastiCache Redis (`elasticache.tf`)
- EFS for Qdrant persistence (`efs.tf` implied by ecs task)
- IAM roles, SSM parameters for secrets (`iam.tf`, `backend.tf.example`)

```bash
cd infra/terraform
cp backend.tf.example backend.tf   # configure S3 backend
terraform init
terraform plan -var-file=prod.tfvars   # create prod.tfvars from variables.tf
terraform apply
```

**Required TF variables** (see `variables.tf`): `vpc_cidr`, `db_instance_class`, `redis_node_type`, `ecs_task_cpu`, `ecs_task_memory`, `desired_count`, `domain_name` (optional), `acm_cert_arn` (optional).

**Secrets via SSM Parameter Store** (set before apply):
- `/agentic-rag/ANTHROPIC_API_KEY` (SecureString)
- `/agentic-rag/DATABASE_URL` (SecureString)
- `/agentic-rag/REDIS_URL` (SecureString)
- `/agentic-rag/QDRANT_URL` (SecureString)

**Destroy**: `terraform destroy`

### Local Dockerfile notes

- Multi-stage: `builder` (uv sync) → `runtime` (python:3.12-slim, non-root uid 1001)
- Model cache persisted via `HF_HOME=/home/app/.cache/huggingface` and compose volume `model-cache`
- Healthcheck: `curl /health`

## CI/CD

Workflows in `.github/workflows/`:
- `ci.yml` — on push/PR: lint → typecheck → unit tests → integration tests (testcontainers) → **eval gate** → build Docker image → push to ECR (on main) → Terraform plan (on main, manual approve) → apply (manual)
- `eval-nightly.yml` — scheduled: runs full eval suite nightly, uploads artifact

**Required GitHub repository secrets**:
| Secret | Used by |
|--------|---------|
| `ANTHROPIC_API_KEY` | eval gate, nightly eval |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | ECR push, Terraform |
| `AWS_REGION` | ECR, Terraform |
| `TF_VAR_*` | Terraform variables (or use tfvars file) |

The **eval gate** step runs `make eval-gate` and fails the PR if faithfulness drops >5% below `tests/evals/baseline.json`.

## Troubleshooting

| Problem | Cause | Fix |
|---------|-------|-----|
| `fastembed` downloads bge-m3 slowly / fails offline | First run downloads ~600 MB model weights | Pre-pull: `docker run --rm -v model-cache:/home/app/.cache python:3.12-slim python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-m3')"` |
| Qdrant collection `rbi_circulars` not found | Worker hasn't created it yet or wrong collection name | Check `QDRANT_COLLECTION` in `.env`; worker creates on first ingest |
| `alembic upgrade head` fails: "Can't locate revision" | Migration history diverged (manual DB edits) | `alembic stamp head` then `alembic upgrade head`, or drop DB volume and re-run migrate |
| Integration tests skipped with "no module named testcontainers" | Docker not running or testcontainers can't connect | Start Docker Desktop; `docker ps` works |
| Port 8000 / 5432 / 6333 / 6379 already in use | Another service on host | `docker compose down` other stacks; or change compose port mappings |
| ARQ worker not picking jobs | Redis not reachable or wrong `REDIS_URL` | Check worker logs: `docker compose logs worker`; verify `REDIS_URL=redis://redis:6379/0` in compose |
| `make ingest` enqueues but documents stay `pending` | Worker not running or crashed | `docker compose up -d worker`; check worker logs for tracebacks |
| Approval threshold never triggers in evals | `RETRIEVAL_TOP_K` / `RERANK_TOP_K` too small | Ensure golden set questions actually hit the threshold; default 50→8 is correct |
| `uv sync --all-extras` fails on Windows with long paths | Python path length limit | `git config --system core.longpaths true`; or use WSL |
| Terraform `ECS service has a desired count of 0` | `desired_count` variable not set | Pass `-var desired_count=2` or set in tfvars |

## Make targets reference

| Target | Description |
|--------|-------------|
| `dev` | `docker compose -f infra/docker/compose.yml up --build` (full stack) |
| `test` | Unit + integration tests |
| `test-unit` | Unit tests only (`pytest tests/unit`) |
| `test-integration` | Integration tests only (needs Docker) |
| `eval` | Run golden set, write `eval-results/run-<ts>.json` |
| `eval-gate` | Run eval and fail if faithfulness regresses >5% vs baseline |
| `lint` | `ruff check . && ruff format --check . && mypy` |
| `typecheck` | `mypy` only |
| `fmt` | `ruff format . && ruff check --fix .` |
| `ingest` | `uv run python scripts/ingest.py data/corpus --remote-dir /app/data/corpus --wait` |

---

Full setup, credentials and troubleshooting: [SETUP.md](SETUP.md)