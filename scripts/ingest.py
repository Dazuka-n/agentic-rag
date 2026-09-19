"""Ingest PDFs through the API: POST /ingest per file, then optionally poll until INDEXED.

    uv run python scripts/ingest.py data/corpus [--strategy structure_aware|fixed]
    uv run python scripts/ingest.py data/corpus --wait
    uv run python scripts/ingest.py data/corpus --remote-dir /app/data/corpus   # compose

The API only records the document and enqueues a job; the *worker* reads the file, so the
``source_uri`` sent must be a path the worker container can open. ``--remote-dir`` rewrites
the directory part for that case (compose mounts ./data/corpus at /app/data/corpus).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
from pathlib import Path

import httpx

JOB_NAME = "ingest_document"
POLL_SECONDS = 3.0
WAIT_TIMEOUT_SECONDS = 1800


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def pdfs_in(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    return sorted(p for p in path.rglob("*.pdf") if p.is_file())


def ingest_via_api(client: httpx.Client, pdf: Path, strategy: str, remote_dir: str | None) -> str:
    source_uri = f"{remote_dir.rstrip('/')}/{pdf.name}" if remote_dir else str(pdf.resolve())
    r = client.post(
        "/ingest", json={"source_uri": source_uri, "title": pdf.stem, "strategy": strategy}
    )
    r.raise_for_status()
    return str(r.json()["document_id"])


def wait_indexed(client: httpx.Client, doc_ids: list[str]) -> bool:
    pending = set(doc_ids)
    deadline = time.monotonic() + WAIT_TIMEOUT_SECONDS
    while pending and time.monotonic() < deadline:
        for doc_id in list(pending):
            r = client.get(f"/documents/{doc_id}")
            if r.status_code == 404:
                continue
            r.raise_for_status()
            status = str(r.json().get("status", "")).lower()
            if status == "indexed":
                print(f"  {doc_id}  indexed")
                pending.discard(doc_id)
            elif status == "failed":
                print(f"  {doc_id}  FAILED", file=sys.stderr)
                pending.discard(doc_id)
        if pending:
            time.sleep(POLL_SECONDS)
    if pending:
        print(f"timed out waiting on {len(pending)} document(s)", file=sys.stderr)
    return not pending


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("path", type=Path, help="PDF file or directory")
    ap.add_argument("--strategy", choices=["structure_aware", "fixed"], default="structure_aware")
    ap.add_argument("--api", default=os.environ.get("API_URL", "http://localhost:8000"))
    ap.add_argument("--remote-dir", help="directory the worker sees (compose: /app/data/corpus)")
    ap.add_argument("--wait", action="store_true", help="poll GET /documents/{id} until INDEXED")
    args = ap.parse_args()

    pdfs = pdfs_in(args.path)
    if not pdfs:
        print(f"no PDFs under {args.path}", file=sys.stderr)
        return 1

    doc_ids: list[str] = []
    with httpx.Client(base_url=args.api, timeout=120.0) as client:
        for pdf in pdfs:
            doc_id = ingest_via_api(client, pdf, args.strategy, args.remote_dir)
            doc_ids.append(doc_id)
            print(f"  {doc_id}  {pdf.name}")
        if args.wait:
            return 0 if wait_indexed(client, doc_ids) else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
