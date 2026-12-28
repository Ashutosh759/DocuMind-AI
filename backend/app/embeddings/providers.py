from collections.abc import Sequence
from functools import cached_property
import json
import math
import re
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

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


class CloudflareWorkersAIEmbeddings:
    """Remote BGE embeddings with bounded input and response validation."""

    dimensions = 384
    model_name = "@cf/baai/bge-small-en-v1.5"

    def __init__(self, settings: Settings | None = None, *, opener=urlopen) -> None:
        self.settings = settings or get_settings()
        if not self.settings.cloudflare_account_id or not self.settings.cloudflare_api_token:
            raise EmbeddingError("Cloudflare Workers AI is not configured")
        self._opener = opener

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if any(not text.strip() for text in texts):
            raise EmbeddingError("Embedding inputs must not be empty")
        if any(len(text.encode("utf-8")) > 480 for text in texts):
            raise EmbeddingInputTooLongError(
                "Hosted embedding input exceeds the conservative 480-byte limit"
            )
        batch_size = min(self.settings.embedding_batch_size, 16)
        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            batch = list(texts[start : start + batch_size])
            vectors.extend(self._embed_batch(batch))
        if len(vectors) != len(texts):
            raise EmbeddingError("Cloudflare returned a different number of vectors than requested")
        return vectors

    def embed_query(self, text: str) -> list[float]:
        vectors = self.embed_documents([text])
        if len(vectors) != 1:
            raise EmbeddingError("Cloudflare returned no query embedding")
        return vectors[0]

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        account_id = quote(self.settings.cloudflare_account_id or "", safe="")
        token = self.settings.cloudflare_api_token
        if token is None:
            raise EmbeddingError("Cloudflare Workers AI is not configured")
        request = Request(
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/embeddings",
            data=json.dumps({"model": self.model_name, "input": texts}).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token.get_secret_value()}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with self._opener(request, timeout=self.settings.llm_timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            if exc.code in {401, 403, 429}:
                raise EmbeddingError(
                    f"Cloudflare Workers AI rejected the embedding request (HTTP {exc.code})"
                ) from None
            raise EmbeddingError(
                f"Cloudflare Workers AI returned HTTP {exc.code}"
            ) from None
        except (TimeoutError, URLError, OSError) as exc:
            raise EmbeddingError("Cloudflare Workers AI embedding request failed") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise EmbeddingError("Cloudflare returned an invalid embedding response") from exc

        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list) or len(rows) != len(texts):
            raise EmbeddingError("Cloudflare returned a different number of vectors than requested")
        indexed: list[list[float] | None] = [None] * len(texts)
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("index"), int):
                raise EmbeddingError("Cloudflare returned an invalid embedding order")
            index = row["index"]
            vector = row.get("embedding")
            if index < 0 or index >= len(texts) or indexed[index] is not None:
                raise EmbeddingError("Cloudflare returned an invalid embedding order")
            if not isinstance(vector, list):
                raise EmbeddingError("Cloudflare returned an invalid embedding vector")
            indexed[index] = self._validate_vector(vector)
        if any(vector is None for vector in indexed):
            raise EmbeddingError("Cloudflare omitted an embedding result")
        return [vector for vector in indexed if vector is not None]

    def _validate_vector(self, vector: Sequence[object]) -> list[float]:
        try:
            values = [float(value) for value in vector]
        except (TypeError, ValueError) as exc:
            raise EmbeddingError("Cloudflare returned a non-numeric vector") from exc
        if len(values) != self.dimensions:
            raise EmbeddingError(
                f"Expected {self.dimensions} embedding dimensions, received {len(values)}"
            )
        if not all(math.isfinite(value) for value in values):
            raise EmbeddingError("Cloudflare returned a non-finite embedding value")
        return values


def create_embedding_provider(settings: Settings) -> EmbeddingProvider:
    if settings.runtime_mode == "hosted_demo":
        return CloudflareWorkersAIEmbeddings(settings)
    return SentenceTransformerEmbeddings(settings)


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
