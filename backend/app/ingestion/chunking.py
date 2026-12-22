from dataclasses import dataclass
import hashlib
import re
from typing import Protocol
from uuid import UUID, NAMESPACE_URL, uuid5

from app.documents.loaders import SourceSpan

_TOKEN_PATTERN = re.compile(r"\w+|[^\w\s]", re.UNICODE)
_HEADING_PATTERN = re.compile(r"^\s*#{1,6}\s+(.+?)\s*$")


class TokenCounter(Protocol):
    def spans(self, text: str) -> list[tuple[int, int]]: ...


class UnicodeTokenCounter:
    """Conservative Unicode word/punctuation estimate; model limits are checked later."""

    def spans(self, text: str) -> list[tuple[int, int]]:
        spans: list[tuple[int, int]] = []
        for match in _TOKEN_PATTERN.finditer(text):
            token = match.group(0)
            if token.isalnum() or "_" in token:
                width = 1 if not token.isascii() else 4
                spans.extend(
                    (start, min(start + width, match.end()))
                    for start in range(match.start(), match.end(), width)
                )
            else:
                spans.append((match.start(), match.end()))
        return spans


@dataclass(frozen=True)
class ChunkInput:
    id: UUID
    workspace_id: UUID
    document_id: UUID
    chunk_index: int
    content: str
    token_count: int
    source_start: int
    source_end: int
    page_number: int | None
    section_heading: str | None
    metadata: dict[str, object]


class DocumentChunker:
    def __init__(
        self,
        *,
        chunk_size_tokens: int = 220,
        chunk_overlap_tokens: int = 40,
        token_counter: TokenCounter | None = None,
    ) -> None:
        if chunk_size_tokens <= 0:
            raise ValueError("Chunk size must be positive")
        if chunk_overlap_tokens < 0 or chunk_overlap_tokens >= chunk_size_tokens:
            raise ValueError("Chunk overlap must be non-negative and smaller than chunk size")
        self.chunk_size_tokens = chunk_size_tokens
        self.chunk_overlap_tokens = chunk_overlap_tokens
        self.token_counter = token_counter or UnicodeTokenCounter()

    def chunk(
        self,
        *,
        workspace_id: UUID,
        document_id: UUID,
        text: str,
        source_spans: tuple[SourceSpan, ...] = (),
    ) -> list[ChunkInput]:
        token_spans = self.token_counter.spans(text)
        if not token_spans:
            return []

        chunks: list[ChunkInput] = []
        token_start = 0
        last_normalized = ""
        current_heading: str | None = None
        heading_offsets = self._heading_offsets(text)

        while token_start < len(token_spans):
            token_end = min(token_start + self.chunk_size_tokens, len(token_spans))
            if token_end < len(token_spans):
                token_end = self._prefer_natural_boundary(
                    text,
                    token_spans,
                    token_start,
                    token_end,
                )
            char_start = token_spans[token_start][0]
            char_end = token_spans[token_end - 1][1]
            content = text[char_start:char_end].strip()
            normalized = " ".join(content.split())
            if content and normalized != last_normalized:
                heading = self._heading_at(heading_offsets, char_start) or current_heading
                if heading:
                    current_heading = heading
                overlapping_sources = [
                    source
                    for source in source_spans
                    if source.start_offset < char_end and source.end_offset > char_start
                ]
                page_numbers = sorted(
                    {
                        source.page_number
                        for source in overlapping_sources
                        if source.page_number is not None
                    }
                )
                source_headings = [
                    source.section_heading
                    for source in overlapping_sources
                    if source.section_heading
                ]
                section_heading = (
                    source_headings[-1] if source_headings else current_heading
                )
                content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
                chunk_id = uuid5(
                    NAMESPACE_URL,
                    f"documind:{workspace_id}:{document_id}:{len(chunks)}:{content_hash}",
                )
                chunks.append(
                    ChunkInput(
                        id=chunk_id,
                        workspace_id=workspace_id,
                        document_id=document_id,
                        chunk_index=len(chunks),
                        content=content,
                        token_count=token_end - token_start,
                        source_start=char_start,
                        source_end=char_end,
                        page_number=page_numbers[0] if len(page_numbers) == 1 else None,
                        section_heading=section_heading,
                        metadata={
                            "source_start": char_start,
                            "source_end": char_end,
                            "source_pages": page_numbers,
                        },
                    )
                )
                last_normalized = normalized
            if token_end >= len(token_spans):
                break
            next_start = max(token_start + 1, token_end - self.chunk_overlap_tokens)
            if next_start <= token_start:
                raise RuntimeError("Chunker failed to advance its token window")
            token_start = next_start
        return chunks

    @staticmethod
    def _prefer_natural_boundary(
        text: str,
        spans: list[tuple[int, int]],
        start: int,
        end: int,
    ) -> int:
        minimum_end = start + max(1, (end - start) // 2)
        for candidate in range(end, minimum_end - 1, -1):
            if candidate >= len(spans):
                continue
            separator = text[spans[candidate - 1][1] : spans[candidate][0]]
            if "\n\n" in separator or re.search(r"[.!?;:]\s*$", text[: spans[candidate - 1][1]]):
                return candidate
        return end

    @staticmethod
    def _heading_offsets(text: str) -> list[tuple[int, int, str]]:
        offsets: list[tuple[int, int, str]] = []
        for match in re.finditer(r"(?m)^[^\S\n]*#{1,6}[ \t]+(.+?)[ \t]*$", text):
            offsets.append((match.start(), match.end(), match.group(1).strip()))
        return offsets

    @staticmethod
    def _heading_at(
        headings: list[tuple[int, int, str]],
        offset: int,
    ) -> str | None:
        matching = [heading for start, _end, heading in headings if start <= offset]
        return matching[-1] if matching else None
