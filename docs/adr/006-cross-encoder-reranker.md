# ADR-006: Cross-encoder reranking of top-50 to top-8

Status: Accepted · Date: 2026-12-01

## Context
Bi-encoder retrieval scores query and chunk independently, so it cannot see
query-chunk token interactions ("exemption" vs "not exempt"). The LLM context
window is the scarce resource; sending 50 chunks dilutes faithfulness and
doubles cost.

## Options considered
1. **No reranking**, pass top-8 from RRF straight to the LLM.
2. **Cross-encoder** (`bge-reranker-v2-m3`) scoring (query, chunk) pairs for the
   top-50, keep top-8.
3. **LLM-as-reranker.** Highest quality, ~1 s extra and 10x the token cost.

## Decision
Option 2. Batched at `MAX_RERANK_BATCH = 32` in a thread, lazy-loaded on first use.

## Consequences
+ Largest single faithfulness gain in the ablation table.
- Adds measurable latency on CPU; this is the p95 story in the README. GPU or a
  smaller reranker are the knobs if p95 must drop.
- Loses the RRF score; `ScoredChunk.source` records which stage produced each score
  so the eval harness can compare.
