"""Seed Qdrant/Postgres for the eval gate without running a worker process.

    uv run python scripts/seed_eval_corpus.py [--corpus data/corpus] [--only slug ...]

Calls the ARQ job function from ``agentic_rag.workers.ingest`` in-process: runs
``WorkerSettings.on_startup`` to build the ctx, registers each document the way POST /ingest
does, then calls ``ingest_document(ctx, source_uri, document_id, strategy)``, then
``on_shutdown``. Needs live QDRANT_URL / DATABASE_URL / REDIS_URL. Downloads the corpus first
if data/corpus is empty.
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from pathlib import Path
from typing import Any

# Small enough for CI (~10 min embedding on a 2-vCPU runner), broad enough for the golden set.
DEFAULT_SLUGS = [
    "kyc_master_direction",
    "digital_lending_2022",
    "irac_prudential_norms",
    "payment_aggregators",
]


async def seed(pdfs: list[Path], strategy: str) -> None:
    from agentic_rag.api.routes.ingest import document_id_for
    from agentic_rag.domain.models import Document
    from agentic_rag.workers import ingest as worker

    settings = worker.WorkerSettings
    ctx: dict[str, Any] = {}
    on_startup = getattr(settings, "on_startup", None)
    on_shutdown = getattr(settings, "on_shutdown", None)
    if on_startup:
        await on_startup(ctx)
    try:
        container = ctx["container"]
        for pdf in pdfs:
            source_uri = str(pdf.resolve())
            document_id = document_id_for(source_uri)
            await container.documents.upsert_document(
                Document(id=document_id, title=pdf.stem, source_uri=source_uri, content_hash="")
            )
            print(f"  ingesting {pdf.name} ...", flush=True)
            await worker.ingest_document(ctx, source_uri, document_id, strategy)
    finally:
        if on_shutdown:
            await on_shutdown(ctx)


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--corpus", type=Path, default=Path("data/corpus"))
    ap.add_argument("--only", nargs="*", default=DEFAULT_SLUGS, help="manifest slugs to ingest")
    ap.add_argument("--strategy", choices=["structure_aware", "fixed"], default="structure_aware")
    args = ap.parse_args()

    pdfs = [args.corpus / f"{slug}.pdf" for slug in args.only]
    if not all(p.exists() for p in pdfs):
        subprocess.run(
            [sys.executable, "scripts/download_corpus.py", "--out", str(args.corpus)], check=False
        )
    pdfs = [p for p in pdfs if p.exists()]
    if not pdfs:
        print("no PDFs to seed; corpus download failed?", file=sys.stderr)
        return 1

    asyncio.run(seed(pdfs, args.strategy))
    print(f"seeded {len(pdfs)} document(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
