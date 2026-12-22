from dataclasses import dataclass
from uuid import UUID

from app.db.models import Chunk, Document


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: UUID
    workspace_id: UUID
    document_id: UUID
    filename: str
    file_type: str
    content: str
    page_number: int | None
    section_heading: str | None
    chunk_index: int
    metadata: dict[str, object]
    vector_rank: int | None = None
    cosine_distance: float | None = None
    cosine_similarity: float | None = None
    bm25_rank: int | None = None
    bm25_score: float | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None

    @classmethod
    def from_entities(
        cls,
        chunk: Chunk,
        document: Document,
        **scores,
    ) -> "RetrievedChunk":
        return cls(
            chunk_id=chunk.id,
            workspace_id=chunk.workspace_id,
            document_id=chunk.document_id,
            filename=document.original_filename,
            file_type=document.file_type,
            content=chunk.content,
            page_number=chunk.page_number,
            section_heading=chunk.section_heading,
            chunk_index=chunk.chunk_index,
            metadata=dict(chunk.chunk_metadata),
            **scores,
        )
