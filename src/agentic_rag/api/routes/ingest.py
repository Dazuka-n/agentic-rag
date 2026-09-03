"""POST /ingest and GET /documents/{id}.

Ingestion runs in a separate ARQ worker process (ADR-002): CPU-bound embedding would
starve the API event loop, and the two scale on different curves.
"""

import hashlib
from pathlib import PurePosixPath
from typing import Annotated

from fastapi import APIRouter, Depends

from agentic_rag.api.deps import get_container
from agentic_rag.api.schemas import DocumentResponse, IngestRequest, IngestResponse
from agentic_rag.core.container import Container
from agentic_rag.core.exceptions import IngestionError
from agentic_rag.domain.models import Document, DocumentStatus

router = APIRouter()


def document_id_for(source_uri: str) -> str:
    """Stable id for a source so re-ingesting the same file replaces, not duplicates."""
    return hashlib.sha256(source_uri.encode()).hexdigest()[:16]


@router.post("/ingest", response_model=IngestResponse, status_code=202)
async def post_ingest(
    body: IngestRequest, container: Annotated[Container, Depends(get_container)]
) -> IngestResponse:
    """Register a document as PENDING and enqueue the ingestion job."""
    document_id = document_id_for(body.source_uri)
    await container.documents.upsert_document(
        Document(
            id=document_id,
            title=body.title or PurePosixPath(body.source_uri.replace("\\", "/")).name,
            source_uri=body.source_uri,
            # Real hash is computed by the worker once it has read the bytes.
            content_hash="",
            status=DocumentStatus.PENDING,
        )
    )
    queue = await container.queue()
    job = await queue.enqueue_job(
        "ingest_document", body.source_uri, document_id, body.strategy.value
    )
    if job is None:
        raise IngestionError(f"ingestion already queued for {document_id}", status_code=409)
    return IngestResponse(job_id=job.job_id, document_id=document_id)


@router.get("/documents/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: str, container: Annotated[Container, Depends(get_container)]
) -> DocumentResponse:
    """Return a document's ingestion status."""
    doc = await container.documents.get(document_id)
    return DocumentResponse(
        id=doc.id,
        title=doc.title,
        source_uri=doc.source_uri,
        status=doc.status.value,
        version=doc.version,
    )
