# ADR-001: Fuse BM25 + dense results with Reciprocal Rank Fusion

Status: Accepted · Date: 2026-12-01

## Context
Queries against RBI circulars mix exact tokens (circular numbers, "LCR", "Tier 1",
"Rs. 1 crore") with paraphrased intent ("what happens if a borrower misses EMIs").
Dense retrieval alone misses exact-token matches; BM25 alone misses paraphrase.
Combining them requires merging two score lists whose scales differ: BM25 is
unbounded, cosine similarity lives in [-1, 1].

## Options considered
1. **Weighted score sum** (alpha * dense + (1 - alpha) * bm25). Needs per-corpus
   min-max normalisation and an alpha that drifts as the corpus grows.
2. **Reciprocal Rank Fusion** (score = sum over lists of 1 / (k + rank)).
   Rank-based, no normalisation, one parameter `k`.
3. **Learned fusion** (train a small model on click or judgment data). No data yet.

## Decision
RRF executed natively by Qdrant (`prefetch` + `FusionQuery(RRF)`), which uses its
own fixed constant. The pure-Python reference implementation in `services/fusion.py`
(`RRF_K = 60`, the value from the original paper) is used by unit tests and the eval
ablations and documents the maths; `Settings.rrf_k` only affects that path.

## Consequences
+ Robust across corpora without tuning; the ablation row "+ Hybrid (RRF)" is reproducible.
+ One parameter to document instead of a normalisation pipeline.
- Discards score magnitude: a chunk that wins dense search by a mile and loses BM25
  narrowly is treated the same as a marginal winner. The cross-encoder reranker
  (ADR-006) recovers that signal on the top-50.
- Revisit learned fusion once the eval harness has enough per-chunk relevance labels.
