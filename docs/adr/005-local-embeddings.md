# ADR-005: Local embedding model instead of a hosted embeddings API

Status: Accepted · Date: 2026-12-01

## Context
Every chunk is embedded once at ingestion and every query once at serving time.
At 50k chunks and 100k queries/month a hosted API is cheap in absolute terms, but
it adds a network hop to the hot path, a second vendor, and a dependency for the
CI eval job.

## Options considered
1. **Hosted embeddings API.** Zero ops, best-in-class quality, per-token billing,
   vendor lock, network latency on every query.
2. **Local `bge-m3` (multilingual, 1024-dim) via fastembed/ONNX.** Runs on CPU,
   ~30 ms per query embedding on a t3.medium, no per-call cost. Multilingual
   matters: circulars quote Hindi terms and Indian number formats.
3. **Smaller local model (`bge-small`, 384-dim).** 3x faster, measurably worse
   recall on numeric questions in the ablation.

## Decision
Option 2 by default (`EMBEDDING_MODEL`), with the model name a setting so the
ablation can swap it. The `Embedder` port isolates the choice. If fastembed does not
ship the configured model, the adapter falls back to `BAAI/bge-base-en-v1.5` (768-dim)
and logs a warning; the collection dimension follows whatever model actually loads.

## Consequences
+ No vendor key needed for retrieval; CI eval job needs only the LLM key.
+ Deterministic offline tests.
- First start downloads ~500 MB of weights; compose mounts a model-cache volume so
  this happens once.
- CPU-bound work runs in `asyncio.to_thread` so the event loop stays free.
