# Evaluation

How answer quality is measured, ablated and gated. Code: `tests/evals/`.

## Golden set

`tests/evals/golden.jsonl`: 90 question/answer pairs, one JSON object per line.

```json
{"id": "q002",
 "question": "How often must a regulated entity carry out periodic updation of KYC for high, medium and low risk customers?",
 "ground_truth": "At least once in every two years for high risk customers, once in every eight years for medium risk customers and once in every ten years for low risk customers, ...",
 "source_hint": "Master Direction - KYC, Section 38 (Periodic Updation of KYC)",
 "category": "numeric",
 "difficulty": "easy"}
```

Fields: `id`, `question`, `ground_truth`, `source_hint` (document and section to verify
against), `category` in `factual | numeric | procedural | multi_hop`, `difficulty` in
`easy | medium | hard`. Only `question`, `ground_truth` and `category` are read by the runner;
`numeric` rows additionally get `exact_numeric_match`.

Distribution (counted from the file):

| category | easy | medium | hard | total |
|---|---:|---:|---:|---:|
| factual | 15 | 16 | 5 | 36 |
| numeric | 9 | 16 | 1 | 26 |
| procedural | 2 | 10 | 4 | 16 |
| multi_hop | 0 | 2 | 10 | 12 |
| **total** | **26** | **44** | **20** | **90** |

Corpus covered: KYC Master Direction, Digital Lending Guidelines 2022, Priority Sector Lending,
NBFC Scale Based Regulation, IRAC prudential norms, Basel III capital, Liquidity Coverage Ratio,
Payment Aggregators, Card tokenisation, Fair Practices Code, Outsourcing of IT services,
Cyber security framework (`scripts/download_corpus.py::CORPUS_MANIFEST`). CI seeds only four of
these (`scripts/seed_eval_corpus.py::DEFAULT_SLUGS`: KYC, digital lending, IRAC, payment
aggregators), so questions about the other eight have no supporting context in CI runs.

> **Provenance.** Ground-truth answers were drafted from the public circulars as issued and
> amended up to the drafting date. RBI amends these documents frequently (thresholds,
> timelines, glide paths). Before trusting a score, re-verify each `ground_truth` against the
> exact corpus version ingested into `data/corpus/`; a "wrong" answer may simply be a newer
> circular. `source_hint` names the document and section to check.

## Ablation configs

`tests/evals/run.py::CONFIGS` builds a `RetrievalService` per config with these flags. Each row
adds one stage on top of the previous one; the semantic cache is always off (`AnswerService`
receives `cache=None`) so repeated runs measure the pipeline, not Redis.

| Config | `use_hybrid` | `use_rerank` | `use_rewrite` | Effective pipeline |
|---|---|---|---|---|
| `naive` | False | False | False | embed, `dense_search(limit=50)`, truncate to top-8 in search order |
| `hybrid` | True | False | False | embed, `hybrid_search` (dense + bm25 prefetch, Qdrant RRF), truncate to top-8 |
| `rerank` | True | True | False | as `hybrid`, then `CrossEncoderReranker` top-50 to top-8 |
| `full` | True | True | True | `QueryRewriteService` first (questions of 6+ words), then as `rerank` |

`top_k` and `rerank_top_k` come from `Settings` (`RETRIEVAL_TOP_K=50`, `RERANK_TOP_K=8`).
Generation uses `LLM_MODEL` for every config; only retrieval changes.

## Metrics

Per config the runner reports:

| Key | Source | Meaning |
|---|---|---|
| `faithfulness` | Ragas | fraction of answer claims supported by retrieved contexts (the gated metric) |
| `context_precision` | Ragas | how much of the retrieved context is relevant, rank-weighted |
| `context_recall` | Ragas | how much of `ground_truth` is covered by the contexts |
| `answer_relevancy` | Ragas | how well the answer addresses the question |
| `citation_accuracy` | `tests/evals/metrics.py::citation_accuracy` | fraction of bracket citations whose chunk supports the cited sentence |
| `numeric_match_rate` | `metrics.py::exact_numeric_match` | over `numeric` rows: every number in `ground_truth` appears in the answer |
| `p50_latency_ms`, `p95_latency_ms` | runner | end-to-end `AnswerService.answer` wall time |

Ragas runs through `compute_ragas`: `langchain_anthropic.ChatAnthropic(model=JUDGE_MODEL,
temperature=0)` wrapped in `LangchainLLMWrapper`, embeddings `HuggingfaceEmbeddings(EMBEDDING_MODEL)`.
Ragas is optional (`uv sync --extra eval`); without it the four Ragas keys are absent and a
warning is printed. Ragas judge variance is roughly plus or minus 0.02 on faithfulness between
identical runs, which is why the gate uses a band rather than equality.

**Citation accuracy.** For each `Citation` in the `Answer`, the sentence(s) carrying its marker
are extracted (`claim_for_citation`), paired with the full chunk text from `answer.contexts`
(not the 200-char quote), and sent to the judge (`JUDGE_MODEL`, `max_tokens=4`, at most 8 calls
in parallel) with this system prompt:

```
You are a strict fact checker for answers about Reserve Bank of India regulations.
Given a passage and a claim, reply with exactly one word: yes if the passage supports
the claim, no otherwise.
```

User turn: `Passage:\n{chunk}\n\nClaim:\n{sentence}\n\nAnswer yes or no.` Anything not starting
with `yes` is a no (`parse_judge_verdict`). An answer with no citations scores 1.0.

**Numeric exact match.** `extract_numbers` pulls integers, decimals, percentages and comma
grouped numbers (Western `2,000` and Indian lakh `1,00,000`) plus a small set of number words
(one..ten, twelve, fifteen, thirty, sixty, ninety). `exact_numeric_match(pred, truth)` is true
when `numbers(truth)` is a subset of `numbers(pred)`; extra numbers in the answer are allowed.

## The gate

`tests/evals/gate.py::check_regression(current, baseline, max_drop, keys=("faithfulness",))`:

- For each gated key present in `baseline`: `threshold = baseline * (1 - max_drop)`; pass when
  `current >= threshold`. With `--max-drop 0.05` and baseline faithfulness 0.87 the threshold is
  0.8265. The band is relative, not absolute.
- A key missing from `current` (Ragas not installed, or it crashed) fails the gate. The gate
  exists to stop silent regressions and "could not measure" is one.
- A key missing from `baseline` is skipped.
- Only `faithfulness` is gated. `baseline.json` also records `context_precision`,
  `context_recall`, `citation_accuracy`, `answer_relevancy`, `p95_latency_ms`, `git_sha` and
  `n_questions` for reference.

`run.py::main` prints `format_table(result)` and exits 1 on failure.

**Baseline update policy.** `tests/evals/baseline.json` is never written by the runner. When a
deliberate improvement lands, run the full set, copy the new numbers into `baseline.json`, set
`git_sha` to the producing commit, and commit it in the same PR with the ablation output. A
baseline bump in a PR that also changes retrieval code should be reviewed as such. The current
file has `git_sha: "placeholder"`, meaning no real run has been pinned yet.

## Running

Locally (stores up via `make dev`, corpus ingested via `make ingest`, `ANTHROPIC_API_KEY` set):

```bash
make eval        # full config, 90 questions, writes eval-results/<ts>-full.json
make eval-gate   # same plus --gate tests/evals/baseline.json --max-drop 0.05, exit 1 on regression

uv run python -m tests.evals.run --golden tests/evals/golden.jsonl --config naive --limit 10
uv run python -m tests.evals.ablation            # all four configs -> eval-results/ablation.md
uv run python -m tests.evals.ablation --limit 20 # cheaper smoke run
```

Outputs: one `eval-results/<UTC timestamp>-<config>.json` per config containing `summary` and
per-question `rows` (answer, contexts, citation ids, citation accuracy, numeric match, stage
latencies). `store_run` also tries to insert the summary into Postgres `eval_runs` and only
warns on failure.

In CI (`.github/workflows/ci.yml`, job `eval-gate`): runs after `lint` and `unit` when the
`ANTHROPIC_API_KEY` secret exists (`preflight` job). It starts Qdrant, Postgres and Redis as
services, runs `alembic upgrade head`, seeds four documents with
`scripts/seed_eval_corpus.py` (in-process `ingest_document`, no worker), then
`python -m tests.evals.run --gate tests/evals/baseline.json --max-drop 0.05`. Pull requests use
`--limit 30` (first 30 rows of the golden set); pushes to `main` run all 90. Results are
uploaded as the `eval-results` artifact and the latest markdown is posted or updated as a PR
comment. `build-push` and `deploy` need this job to pass.

Nightly (`.github/workflows/eval-nightly.yml`, 03:00 IST): same gate on `main`; a failure opens
or comments on an issue labelled `eval-regression`.

## Results

### Retrieval ablation

Numbers are written by `tests/evals/ablation.py` into `eval-results/ablation.md`
(`MARKDOWN_HEADER` + one `markdown_row` per config). The table below is the template; paste the
generated rows here and into the README after a full run.

| Configuration | Faithfulness | Ctx Precision | Ctx Recall | Citation Acc | p95 ms |
|---|---|---|---|---|---|
| naive | | | | | |
| hybrid | | | | | |
| rerank | | | | | |
| full | | | | | |

Expected shape, from the ADRs: `hybrid` lifts context recall on exact-token questions
(circular numbers, acronyms); `rerank` is the largest faithfulness gain and the largest latency
cost (CPU cross-encoder); `rewrite` helps conversational multi-hop questions and adds one small
LLM round trip.

### Chunking ablation

Same `full` pipeline, different `ChunkStrategy` (ADR-003). There is no dedicated script; run the
corpus through each strategy and compare `full` rows:

```bash
uv run python scripts/ingest.py data/corpus --remote-dir /app/data/corpus --strategy fixed --wait
uv run python -m tests.evals.run --golden tests/evals/golden.jsonl --out eval-results/fixed
uv run python scripts/ingest.py data/corpus --remote-dir /app/data/corpus --strategy structure_aware --wait
uv run python -m tests.evals.run --golden tests/evals/golden.jsonl --out eval-results/structure_aware
```

| ChunkStrategy | Faithfulness | Ctx Recall | Ctx Recall (numeric rows) | Numeric match |
|---|---|---|---|---|
| `fixed` (1500 chars, 200 overlap) | | | | |
| `structure_aware` (headings, tables whole) | | | | |

Re-ingesting replaces chunks in place (deterministic ids, `delete_document` then `upsert` in
Qdrant), so the two runs cannot coexist in one collection; run them back to back. Per-category
numbers come from the `rows[].category` field in the result JSON.


## Known limits of the CI gate

- Pull requests run `--limit 30` against a baseline measured on all 90 questions. The 5% band absorbs some of that sampling noise; the nightly job runs the full set.
- CI seeds four of the twelve corpus documents (`scripts/seed_eval_corpus.py::DEFAULT_SLUGS`) to keep the job under ten minutes. Questions about the other circulars retrieve nothing in CI and depress the score equally for every PR, so the gate still catches regressions, but the absolute CI number is not the README number.
