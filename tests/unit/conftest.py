from agentic_rag.domain.models import Chunk, ChunkStrategy, ScoredChunk


def make_chunk(
    id: str = "doc:0",
    text: str = "some text",
    *,
    document_id: str | None = None,
    ordinal: int = 0,
    heading_path: tuple[str, ...] = (),
    page_start: int | None = 1,
    page_end: int | None = 1,
    is_table: bool = False,
    strategy: ChunkStrategy = ChunkStrategy.STRUCTURE_AWARE,
) -> Chunk:
    return Chunk(
        id=id,
        document_id=document_id or id.split(":")[0],
        ordinal=ordinal,
        text=text,
        heading_path=heading_path,
        page_start=page_start,
        page_end=page_end,
        is_table=is_table,
        strategy=strategy,
    )


def make_scored(chunk: Chunk, score: float = 1.0, source: str = "dense") -> ScoredChunk:
    return ScoredChunk(chunk=chunk, score=score, source=source)
