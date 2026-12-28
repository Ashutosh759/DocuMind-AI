import json
import math
import re
from uuid import uuid4
from urllib.error import HTTPError

import pytest

from app.documents.loaders import SourceSpan
from app.embeddings.providers import (
    EmbeddingError,
    MockEmbeddings,
    validate_embeddings,
)
from app.core.config import Settings
from app.generation.context import BuiltContext, ContextBuilder
from app.generation.providers import (
    ConversationTurn,
    GenerationError,
    OpenAICompatibleProvider,
    SYSTEM_INSTRUCTIONS,
)
from app.ingestion.chunking import DocumentChunker
from app.rag.service import RAGService, ValidatedCitation
from app.retrieval.types import RetrievedChunk


def test_chunker_is_stable_overlapping_and_preserves_page_source_metadata() -> None:
    workspace_id = uuid4()
    document_id = uuid4()
    text = "A B C D E F"
    chunker = DocumentChunker(chunk_size_tokens=3, chunk_overlap_tokens=1)

    chunks = chunker.chunk(
        workspace_id=workspace_id,
        document_id=document_id,
        text=text,
        source_spans=(
            SourceSpan(0, 5, page_number=1, section_heading="First"),
            SourceSpan(6, len(text), page_number=2, section_heading="Second"),
        ),
    )
    repeated = chunker.chunk(
        workspace_id=workspace_id,
        document_id=document_id,
        text=text,
        source_spans=(
            SourceSpan(0, 5, page_number=1, section_heading="First"),
            SourceSpan(6, len(text), page_number=2, section_heading="Second"),
        ),
    )

    assert len(chunks) == 3
    assert [chunk.id for chunk in chunks] == [chunk.id for chunk in repeated]
    assert [chunk.chunk_index for chunk in chunks] == [0, 1, 2]
    assert chunks[0].content.endswith(chunks[1].content.split()[0])
    assert chunks[0].page_number == 1
    assert chunks[0].section_heading == "First"
    assert chunks[-1].page_number == 2
    assert chunks[0].metadata["source_start"] == 0


def test_embedding_validation_rejects_wrong_dimensions_and_non_finite_values() -> None:
    with pytest.raises(EmbeddingError, match="Expected 3"):
        validate_embeddings([[1.0, 0.0]], expected_dimensions=3)
    with pytest.raises(EmbeddingError, match="non-finite"):
        validate_embeddings([[1.0, math.inf]], expected_dimensions=2)


def test_mock_embeddings_are_deterministic_normalized_and_reject_empty_text() -> None:
    provider = MockEmbeddings(8)
    first = provider.embed_query("Cobalt archive")
    second = provider.embed_query("Cobalt archive")

    assert first == second
    assert len(first) == 8
    assert sum(value * value for value in first) == pytest.approx(1.0)
    with pytest.raises(EmbeddingError, match="empty"):
        provider.embed_query("  ")


def test_context_builder_deduplicates_and_obeys_configured_evidence_budget() -> None:
    evidence = " ".join(["Repeated evidence supports a bounded answer."] * 15)
    first = _candidate(evidence)
    duplicate = _candidate(f"  {evidence}  ")
    distinct = _candidate("Different source evidence for another passage.")
    builder = ContextBuilder(
        context_token_budget=128,
        output_token_budget=32,
        token_counter=_WordCounter(),
    )

    context = builder.build(
        question="What is relevant?",
        system_prompt=SYSTEM_INSTRUCTIONS,
        candidates=[first, duplicate, distinct],
    )

    assert context.sources
    assert len({source.content.casefold() for source in context.sources}) == len(
        context.sources
    )
    serialized = json.loads(context.serialized_sources)
    assert [item["source_id"] for item in serialized] == [
        source.source_id for source in context.sources
    ]
    assert all(len(source.content) <= len(first.content) for source in context.sources)
    assert context.sources[0].truncated


def test_generation_provider_rejects_urls_with_embedded_credentials() -> None:
    with pytest.raises(GenerationError, match="credentials"):
        OpenAICompatibleProvider._validate_base_url(
            "https://user:secret@example.invalid/v1"
        )


def test_generation_provider_parses_structured_output_and_real_usage_counts() -> None:
    output = OpenAICompatibleProvider._parse_response(
        json.dumps(
            {
                "choices": [
                    {
                        "message": {
                            "content": '{"answer":"Supported [S1]","citations":["S1"]}'
                        }
                    }
                ],
                "usage": {"prompt_tokens": 23, "completion_tokens": 7},
            }
        ).encode()
    )

    assert output.answer == "Supported [S1]"
    assert output.citation_ids == ("S1",)
    assert output.input_tokens == 23
    assert output.output_tokens == 7


def _completion(content: str) -> bytes:
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


@pytest.mark.parametrize("label", ["json", "JSON", ""])
@pytest.mark.parametrize("ids", [["S1"], ["S1", "S99"]])
def test_hosted_fenced_answer_validates_all_sources(label: str, ids: list[str]) -> None:
    body = json.dumps({"answer": "Blue", "citations": ids})
    response = _completion(f" ```{label}\r\n{body}\r\n```\n")
    output = OpenAICompatibleProvider._parse_response(response, require_json=True)
    assert output.answer == "Blue"
    assert output.citation_ids == tuple(ids)
    source = ValidatedCitation("S1", uuid4(), uuid4(), "atlas.md", None, None, "Blue")
    refs, _, rejected = RAGService._validate_generated_citations(output, {"S1": source})
    assert rejected == ("S99" in ids)
    assert refs == ([] if rejected else [source])


@pytest.mark.parametrize("content", [
    '{"answer":"Blue [S1]",',
    '```json\n{"answer":"Blue [S1]",}\n```',
    '```json\n{"answer":"Blue [S1]","citations":[1]}\n```',
    'Example:\n```json\n{"answer":"Blue [S1]","citations":["S1"]}\n```',
])
def test_hosted_invalid_structure_cannot_fall_back_to_inline_citations(content: str) -> None:
    with pytest.raises(GenerationError):
        OpenAICompatibleProvider._parse_response(_completion(content), require_json=True)


def test_local_fenced_content_keeps_plain_text_behavior() -> None:
    content = '```json\n{"answer":"Blue [S1]","citations":["S2"]}\n```'
    output = OpenAICompatibleProvider._parse_response(_completion(content))
    assert output.answer == content
    assert output.citation_ids == ("S1",)


def test_generation_provider_retries_transient_errors_and_sends_secret_header() -> None:
    settings = Settings(
        _env_file=None,
        llm_base_url="https://provider.invalid/v1",
        llm_model="test-model",
        llm_api_key="test-secret",
        llm_max_retries=1,
    )
    requests = []
    sleeps = []

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return (
                b'{"choices":[{"message":{"content":'
                b'"{\\"answer\\":\\"Supported [S1]\\",\\"citations\\":[\\"S1\\"]}"}}]}'
            )

    def opener(request, *, timeout):
        requests.append(request)
        assert timeout == settings.llm_timeout_seconds
        if len(requests) == 1:
            raise HTTPError(
                "https://provider.invalid/v1/chat/completions",
                503,
                "temporary",
                hdrs=None,
                fp=None,
            )
        return _Response()

    provider = OpenAICompatibleProvider(
        settings,
        opener=opener,
        sleep=sleeps.append,
    )
    context = BuiltContext(
        serialized_sources="[]",
        sources=(),
        system_prompt=SYSTEM_INSTRUCTIONS,
        question="Question",
    )

    output = provider.generate(
        question="Question",
        context=context,
        sources=(),
        max_output_tokens=32,
        temperature=0.0,
    )

    assert output.citation_ids == ("S1",)
    assert len(requests) == 2
    assert requests[0].get_header("Authorization") == "Bearer test-secret"
    assert sleeps == [1]
    assert "test-secret" not in repr(settings.llm_api_key)


def test_generation_stream_parses_tokens_usage_and_bounded_history() -> None:
    settings = Settings(
        _env_file=None,
        llm_base_url="http://127.0.0.1:8001/v1",
        llm_model="test-model",
    )
    sent_requests = []

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def __iter__(self):
            yield b'data: {"choices":[{"delta":{"content":"Seven years [S1]"}}]}\n'
            yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":12,"completion_tokens":4}}\n'
            yield b"data: [DONE]\n"

    def opener(request, *, timeout):
        sent_requests.append(request)
        assert timeout == settings.llm_timeout_seconds
        return _Response()

    context = BuiltContext(
        serialized_sources='[{"source_id":"S1","evidence":"Seven years"}]',
        sources=(),
        system_prompt=SYSTEM_INSTRUCTIONS,
        question="How long?",
    )
    provider = OpenAICompatibleProvider(settings, opener=opener)
    events = list(
        provider.generate_stream(
            question="How long?",
            context=context,
            sources=(),
            history=(ConversationTurn(role="user", content="Earlier question"),),
            max_output_tokens=16,
            temperature=0,
        )
    )

    assert [event.text for event in events if event.text] == ["Seven years [S1]"]
    output = next(event.output for event in events if event.output is not None)
    assert output.citation_ids == ("S1",)
    assert output.input_tokens == 12
    assert output.output_tokens == 4
    payload = json.loads(sent_requests[0].data)
    assert payload["stream"] is True
    assert payload["messages"][1] == {
        "role": "user",
        "content": "Earlier question",
    }


def _candidate(content: str) -> RetrievedChunk:
    document_id = uuid4()
    return RetrievedChunk(
        chunk_id=uuid4(),
        workspace_id=uuid4(),
        document_id=document_id,
        filename="guide.md",
        file_type="text/markdown",
        content=content,
        page_number=1,
        section_heading=None,
        chunk_index=0,
        metadata={"source_start": 0},
    )


class _WordCounter:
    def spans(self, text: str) -> list[tuple[int, int]]:
        return [(match.start(), match.end()) for match in re.finditer(r"\S+", text)]
