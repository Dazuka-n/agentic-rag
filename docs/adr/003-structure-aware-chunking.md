# ADR-003: Structure-aware chunking that keeps tables intact

Status: Accepted · Date: 2026-12-01

## Context
RBI circulars are numbered sections with embedded tables (risk weights, timelines,
thresholds). Naive fixed-size chunking (1500 chars, 200 overlap) cut table rows
mid-line so "Risk weight: 100%" landed in a different chunk than the row label.
Context recall on numeric questions suffered the most.

## Options considered
1. **Fixed-size with overlap.** Baseline. Cheap, strategy-free, destroys tables.
2. **Structure-aware**: split on heading boundaries, never split a detected table
   block, carry the heading path into each child chunk as metadata.
3. **LLM-based semantic chunking.** Best quality in theory; one LLM call per page
   makes ingestion 20x more expensive and non-deterministic.

## Decision
Option 2 (`services/chunking.py::split_structure_aware`). Fixed-size is kept as
`split_fixed` so the ablation can be re-run; `ChunkStrategy` is stored on each
chunk so a corpus can be re-indexed under either.

## Consequences
+ Tables survive whole; `heading_path` gives the reranker and the LLM section context.
+ Deterministic, no model dependency, pure function with unit tests.
- Heading detection is heuristic (numbered sections, ALL-CAPS, "Annex"). A circular
  with unusual formatting degrades to fixed-size behaviour, never worse.
- Table chunks can exceed `max_chars`; the reranker batch cap (32) bounds the cost.
