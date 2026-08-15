"""Chunkers for RBI circular PDFs. Pure functions: pages in, chunks out.

Two strategies exist so the eval harness can compare them (ADR-003):

* ``split_fixed``: sliding character window, the baseline.
* ``split_structure_aware``: splits on headings, keeps tables whole, carries the
  heading path so a chunk about "2.1 Eligibility" still knows it lives under
  "2. Scope". Regulatory text is deeply nested and tables lose meaning when cut.
"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from agentic_rag.domain.models import Chunk, ChunkStrategy, PageText

# "2." / "2.1" / "2.1.3" followed by a title, "(i)" / "(a)" style list heads excluded on purpose:
# those are list items, not sections, and would fragment chunks too finely.
_NUMBERED_HEADING = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+[A-Z(“\"]")
_ANNEX_HEADING = re.compile(
    r"^(?:annex(?:ure)?|appendix|schedule|chapter|part|section)\b", re.IGNORECASE
)
# Table rows in pymupdf "text" output: pipes, or 3+ gaps of 2+ spaces between columns.
_SPACE_GAP = re.compile(r" {2,}")
MIN_TABLE_LINES = 2
MAX_HEADING_CHARS = 120
MAX_NUMBERED_HEADING_CHARS = 80


def detect_heading(line: str) -> bool:
    """Return True if ``line`` looks like a section heading in an RBI circular.

    Heuristics: numbered sections ("2.", "2.1 Eligibility"), ALL-CAPS lines with at least
    two letters, and Annex/Appendix/Schedule/Chapter/Part/Section markers. Lines ending in
    sentence punctuation are treated as numbered paragraphs, not headings.
    """
    s = line.strip()
    if not s or len(s) > MAX_HEADING_CHARS or s.endswith((".", ";", ",", ":")):
        return False
    if _NUMBERED_HEADING.match(s) or _ANNEX_HEADING.match(s):
        # ponytail: length is the only thing separating "2. Scope" from a numbered paragraph
        # whose first line happens to be short; good enough until the eval set says otherwise.
        return len(s) <= MAX_NUMBERED_HEADING_CHARS
    letters = [c for c in s if c.isalpha()]
    return len(letters) >= 2 and s.upper() == s and "|" not in s


def _is_table_line(line: str) -> bool:
    return line.count("|") >= 2 or len(_SPACE_GAP.findall(line.strip())) >= 3


def is_table_block(lines: Sequence[str]) -> bool:
    """Return True if ``lines`` form a table: ≥2 non-empty lines, all table-shaped."""
    rows = [ln for ln in lines if ln.strip()]
    return len(rows) >= MIN_TABLE_LINES and all(_is_table_line(ln) for ln in rows)


@dataclass
class _Block:
    """A paragraph, heading or table with the page it came from."""

    text: str
    page: int
    is_table: bool = False
    is_heading: bool = False


@dataclass
class _Builder:
    """Accumulates blocks into chunks without exceeding ``max_chars`` (tables exempt)."""

    document_id: str
    max_chars: int
    chunks: list[Chunk] = field(default_factory=list)
    parts: list[str] = field(default_factory=list)
    heading_path: tuple[str, ...] = ()
    page_start: int | None = None
    page_end: int | None = None
    is_table: bool = False

    def _size(self) -> int:
        return sum(len(p) for p in self.parts) + max(len(self.parts) - 1, 0) * 2

    def flush(self) -> None:
        text = "\n\n".join(self.parts).strip()
        if text:
            self.chunks.append(
                Chunk(
                    id=f"{self.document_id}:{len(self.chunks)}",
                    document_id=self.document_id,
                    ordinal=len(self.chunks),
                    text=text,
                    heading_path=self.heading_path,
                    page_start=self.page_start,
                    page_end=self.page_end,
                    is_table=self.is_table,
                    strategy=ChunkStrategy.STRUCTURE_AWARE,
                )
            )
        self.parts, self.page_start, self.page_end, self.is_table = [], None, None, False

    def add(self, block: _Block, heading_path: tuple[str, ...]) -> None:
        # A table is its own chunk, never merged or split: a half table is worse than
        # an oversized chunk for a reranker (ADR-003).
        is_full = self.parts and self._size() + len(block.text) + 2 > self.max_chars
        if block.is_table or self.is_table or is_full:
            self.flush()
        if not self.parts:
            self.heading_path = heading_path
            self.page_start = block.page
            self.is_table = block.is_table
        self.parts.append(block.text)
        self.page_end = block.page
        if block.is_table:
            self.flush()


def _blocks(pages: Sequence[PageText]) -> Iterator[_Block]:
    """Yield headings, tables and paragraphs in reading order."""
    for page in pages:
        lines = page.text.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            if not line.strip():
                i += 1
                continue
            if _is_table_line(line):
                j = i
                while j < len(lines) and (_is_table_line(lines[j]) or not lines[j].strip()):
                    j += 1
                run = lines[i:j]
                if is_table_block(run):
                    yield _Block(
                        "\n".join(ln for ln in run if ln.strip()), page.page, is_table=True
                    )
                    i = j
                    continue
            if detect_heading(line):
                yield _Block(line.strip(), page.page, is_heading=True)
                i += 1
                continue
            j = i
            while (
                j < len(lines)
                and lines[j].strip()
                and not detect_heading(lines[j])
                and not _is_table_line(lines[j])
            ):
                j += 1
            yield _Block(" ".join(ln.strip() for ln in lines[i:j]), page.page)
            i = max(j, i + 1)


def _heading_level(heading: str) -> int:
    """Depth of a numbered heading: "2." is 1, "2.1" is 2; unnumbered is top level."""
    m = re.match(r"^(\d{1,2}(?:\.\d{1,2}){0,3})", heading)
    return 1 if m is None else m.group(1).count(".") + 1


def _split_long(text: str, max_chars: int) -> list[str]:
    """Split an oversized paragraph on sentence boundaries, hard-cut as last resort."""
    if len(text) <= max_chars:
        return [text]
    out: list[str] = []
    buf = ""
    for sent in re.split(r"(?<=[.;:])\s+", text):
        while len(sent) > max_chars:
            out.append(sent[:max_chars])
            sent = sent[max_chars:]
        if buf and len(buf) + len(sent) + 1 > max_chars:
            out.append(buf)
            buf = sent
        else:
            buf = f"{buf} {sent}".strip()
    if buf:
        out.append(buf)
    return out


def split_structure_aware(
    pages: Sequence[PageText], document_id: str, *, max_chars: int = 1500
) -> list[Chunk]:
    """Chunk pages on section headings, keeping tables intact (ADR-003).

    Args:
        pages: Page texts in order.
        document_id: Owner document; chunk ids are ``f"{document_id}:{ordinal}"``.
        max_chars: Soft limit per chunk. Tables may exceed it; prose never does.

    Returns:
        Chunks with ``heading_path``, page span and ``is_table`` set.
    """
    builder = _Builder(document_id, max_chars)
    path: list[str] = []
    for block in _blocks(pages):
        if block.is_heading:
            # Numbered headings nest by depth; unnumbered (ALL CAPS, Annex) reset to top level.
            level = _heading_level(block.text)
            del path[level - 1 :]
            path.append(block.text)
            builder.flush()
            continue
        for piece in [block.text] if block.is_table else _split_long(block.text, max_chars):
            builder.add(_Block(piece, block.page, is_table=block.is_table), tuple(path))
    builder.flush()
    return builder.chunks


def split_fixed(
    pages: Sequence[PageText], document_id: str, *, max_chars: int = 1500, overlap: int = 200
) -> list[Chunk]:
    """Baseline sliding-window chunker over the concatenated document text.

    Args:
        pages: Page texts in order.
        document_id: Owner document; chunk ids are ``f"{document_id}:{ordinal}"``.
        max_chars: Window size in characters.
        overlap: Characters shared between consecutive windows.

    Returns:
        Chunks with page span but no heading path or table flags.
    """
    if overlap >= max_chars:
        msg = "overlap must be smaller than max_chars"
        raise ValueError(msg)
    # Map every character offset back to its page so page_start/page_end stay correct.
    text = ""
    page_ends: list[tuple[int, int]] = []  # (end_offset_exclusive, page)
    for page in pages:
        text += page.text.strip() + "\n"
        page_ends.append((len(text), page.page))

    def page_at(offset: int) -> int | None:
        return next(
            (p for end, p in page_ends if offset < end), page_ends[-1][1] if page_ends else None
        )

    chunks: list[Chunk] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        piece = text[start:end].strip()
        if piece:
            chunks.append(
                Chunk(
                    id=f"{document_id}:{len(chunks)}",
                    document_id=document_id,
                    ordinal=len(chunks),
                    text=piece,
                    page_start=page_at(start),
                    page_end=page_at(end - 1),
                    strategy=ChunkStrategy.FIXED,
                )
            )
        if end >= len(text):
            break
        start = end - overlap
    return chunks
