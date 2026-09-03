"""POST /query."""

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends

from agentic_rag.api.deps import get_container
from agentic_rag.api.schemas import QueryRequest, QueryResponse
from agentic_rag.core.container import Container
from agentic_rag.domain.models import Query

router = APIRouter()


@router.post("/query", response_model=QueryResponse)
async def post_query(
    body: QueryRequest, container: Annotated[Container, Depends(get_container)]
) -> QueryResponse:
    """Answer a question about the indexed circulars with citations."""
    # ``rewritten=text`` short-circuits the rewriter: RetrievalService only rewrites when None.
    query = Query(
        text=body.question,
        rewritten=None if body.use_rewrite else body.question,
        top_k=body.top_k,
    )
    answer = await container.answer_service.answer(query)
    rid = structlog.contextvars.get_contextvars().get("request_id")
    return QueryResponse.from_answer(answer, str(rid) if rid else None)
