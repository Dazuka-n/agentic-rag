import pytest

from agentic_rag.core.exceptions import NotFoundError
from agentic_rag.domain.models import Chunk, Document, DocumentStatus

pytestmark = pytest.mark.integration


@pytest.fixture
async def engine(postgres_url):
    from sqlalchemy.ext.asyncio import create_async_engine

    from agentic_rag.adapters.postgres_models import Base

    engine = create_async_engine(postgres_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
def repos(engine):
    from agentic_rag.adapters.postgres import DocumentRepository, PostgresChunkRepository

    return PostgresChunkRepository(engine), DocumentRepository(engine)


DOC = Document(
    id="kyc-md", title="KYC Master Direction", source_uri="file://kyc.pdf", content_hash="abc"
)


async def test_document_status_transitions(repos):
    _, docs = repos
    stored = await docs.upsert_document(DOC)
    assert stored.status == DocumentStatus.PENDING
    assert stored.created_at is not None

    await docs.set_status(DOC.id, DocumentStatus.PROCESSING)
    assert (await docs.get(DOC.id)).status == DocumentStatus.PROCESSING
    await docs.set_status(DOC.id, DocumentStatus.INDEXED)
    assert (await docs.get(DOC.id)).status == DocumentStatus.INDEXED


async def test_missing_document_raises_not_found(repos):
    _, docs = repos
    with pytest.raises(NotFoundError):
        await docs.get("nope")
    with pytest.raises(NotFoundError):
        await docs.set_status("nope", DocumentStatus.FAILED)


async def test_upsert_document_bumps_fields_in_place(repos):
    _, docs = repos
    await docs.upsert_document(DOC)
    again = await docs.upsert_document(DOC.model_copy(update={"version": 2, "title": "KYC MD v2"}))
    assert again.version == 2
    assert (await docs.get(DOC.id)).title == "KYC MD v2"


async def test_save_and_get_chunks_round_trip(repos):
    chunks_repo, docs = repos
    await docs.upsert_document(DOC)
    chunks = [
        Chunk(
            id=f"{DOC.id}:{i}",
            document_id=DOC.id,
            ordinal=i,
            text=f"para {i}",
            heading_path=("2. CDD", f"2.{i}"),
            page_start=i,
            page_end=i,
            is_table=(i == 1),
        )
        for i in range(3)
    ]
    await chunks_repo.save_chunks(chunks)
    got = await chunks_repo.get_chunks([c.id for c in chunks])
    assert got == chunks  # order requested is preserved


async def test_save_chunks_is_idempotent(repos):
    chunks_repo, docs = repos
    await docs.upsert_document(DOC)
    c = Chunk(id=f"{DOC.id}:0", document_id=DOC.id, ordinal=0, text="v1")
    await chunks_repo.save_chunks([c])
    await chunks_repo.save_chunks([c.model_copy(update={"text": "v2"})])
    (got,) = await chunks_repo.get_chunks([c.id])
    assert got.text == "v2"


async def test_get_chunks_unknown_ids_are_dropped(repos):
    chunks_repo, _ = repos
    assert await chunks_repo.get_chunks(["missing:0"]) == []
    assert await chunks_repo.get_chunks([]) == []
