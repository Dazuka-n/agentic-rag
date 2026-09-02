"""PDF text extraction with PyMuPDF."""

from pathlib import Path

from agentic_rag.core.exceptions import IngestionError
from agentic_rag.domain.models import PageText


def extract_pages(path: Path) -> list[PageText]:
    """Return one ``PageText`` per page, 1-based, preserving line layout.

    ``get_text("text")`` keeps lines and the multi-space gaps between table columns that
    ``services.chunking.is_table_block`` relies on (ADR-003); "blocks"/"words" modes lose it.

    Raises:
        IngestionError: If the file cannot be opened or parsed.
    """
    import pymupdf  # lazy: heavy native import, API process never needs it

    try:
        with pymupdf.open(path) as doc:  # type: ignore[no-untyped-call]
            return [
                PageText(page=i, text=page.get_text("text")) for i, page in enumerate(doc, start=1)
            ]
    except (RuntimeError, ValueError, OSError) as exc:
        raise IngestionError(f"cannot read pdf {path}: {exc}") from exc
