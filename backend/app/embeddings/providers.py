from collections.abc import Sequence
from functools import cached_property
import math
import re
from typing import Protocol

from app.core.config import Settings, get_settings


class EmbeddingError(RuntimeError):
    """Raised when an embedding provider cannot produce valid vectors."""


class EmbeddingInputTooLongError(EmbeddingError):
    """Raised instead of silently truncating input beyond the model token limit."""


class EmbeddingProvider(Protocol):
    @property
    def dimensions(self) -> int: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class SentenceTransformerEmbeddings:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        model_factory=None,
    ) -> None:
        self.settings = settings or get_settings()
        self._model_factory = model_factory
        self._model = None

    @property
    def dimensions(self) -> int:
        return self.settings.embedding_dimensions

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._get_model()
        self._validate_model_inputs(model, texts)
        try:
            import torch  # type: ignore[reportMissingImports]

            with torch.inference_mode():
                vectors = model.encode(
                    list(texts),
                    batch_size=self.settings.embedding_batch_size,
                    convert_to_numpy=True,
                    normalize_embeddings=True,
                    show_progress_bar=False,
                )
        except EmbeddingError:
            raise
        except Exception as exc:
            raise EmbeddingError("Embedding inference failed") from exc
        return [self._validate_vector(vector) for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        vectors = self.embed_documents([text])
        if not vectors:
            raise EmbeddingError("Embedding provider returned no query vector")
        return vectors[0]

    def _get_model(self):
        if self._model is not None:
            return self._model
        try:
            if self._model_factory is not None:
                model = self._model_factory(
                    self.settings.embedding_model,
                    device=self.settings.embedding_device,
                    local_files_only=self.settings.model_local_files_only,
                )
            else:
                from sentence_transformers import (  # type: ignore[reportMissingImports]
                    SentenceTransformer,
                )

                model = SentenceTransformer(
                    self.settings.embedding_model,
                    device=self.settings.embedding_device,
                    local_files_only=self.settings.model_local_files_only,
                    trust_remote_code=False,
                )
        except Exception as exc:
            raise EmbeddingError(
                "Embedding model is unavailable; install the local-models extra "
                "and download the configured model explicitly"
            ) from exc
        self._model = model
        return model

    def _validate_model_inputs(self, model, texts: Sequence[str]) -> None:
        if any(not text.strip() for text in texts):
            raise EmbeddingError("Embedding inputs must not be empty")
        max_length = getattr(model, "max_seq_length", None)
        tokenizer = getattr(model, "tokenizer", None)
        if max_length is None or tokenizer is None:
            return
        for text in texts:
            encoded = tokenizer(
                text,
                add_special_tokens=True,
                truncation=False,
                return_attention_mask=False,
                return_token_type_ids=False,
            )
            if len(encoded["input_ids"]) > max_length:
                raise EmbeddingInputTooLongError(
                    f"Input exceeds the embedding model limit of {max_length} tokens"
                )

    def _validate_vector(self, vector) -> list[float]:
        values = [float(value) for value in vector]
        if len(values) != self.dimensions:
            raise EmbeddingError(
                f"Expected {self.dimensions} embedding dimensions, received {len(values)}"
            )
        if not all(math.isfinite(value) for value in values):
            raise EmbeddingError("Embedding contains non-finite values")
        return values


class MockEmbeddings:
    """Deterministic signed feature hashing for tests and offline demos."""

    def __init__(self, dimensions: int = 384) -> None:
        if dimensions < 2:
            raise ValueError("Mock embedding dimensions must be at least two")
        self._dimensions = dimensions

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        if not text.strip():
            raise EmbeddingError("Embedding inputs must not be empty")
        vector = [0.0] * self.dimensions
        for token in re.findall(r"\w+", text.casefold(), flags=re.UNICODE):
            digest = __import__("hashlib").sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimensions
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            raise EmbeddingError("Mock embedding has no usable tokens")
        return [value / norm for value in vector]


def validate_embeddings(
    vectors: Sequence[Sequence[float]],
    *,
    expected_dimensions: int,
) -> list[list[float]]:
    validated: list[list[float]] = []
    for vector in vectors:
        values = [float(value) for value in vector]
        if len(values) != expected_dimensions:
            raise EmbeddingError(
                f"Expected {expected_dimensions} embedding dimensions, received {len(values)}"
            )
        if not all(math.isfinite(value) for value in values):
            raise EmbeddingError("Embedding contains non-finite values")
        validated.append(values)
    return validated
