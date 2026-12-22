from dataclasses import replace
import math
import re
from typing import Protocol, Sequence

from app.core.config import Settings, get_settings
from app.retrieval.types import RetrievedChunk


class RerankerError(RuntimeError):
    """Raised when a cross-encoder cannot score its bounded candidate set."""


class Reranker(Protocol):
    def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievedChunk],
        *,
        top_k: int,
    ) -> list[RetrievedChunk]: ...


class SentenceTransformerCrossEncoder:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        model_factory=None,
    ) -> None:
        self.settings = settings or get_settings()
        self._model_factory = model_factory
        self._model = None

    def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievedChunk],
        *,
        top_k: int,
    ) -> list[RetrievedChunk]:
        limited = list(candidates[: self.settings.reranker_candidate_limit])
        if not limited:
            return []
        model = self._get_model()
        try:
            import torch  # type: ignore[reportMissingImports]

            pairs = [(query, candidate.content) for candidate in limited]
            with torch.inference_mode():
                raw_scores = model.predict(
                    pairs,
                    batch_size=self.settings.embedding_batch_size,
                    show_progress_bar=False,
                )
            scores = [float(score) for score in raw_scores]
        except Exception as exc:
            raise RerankerError("Cross-encoder inference failed") from exc
        if len(scores) != len(limited) or not all(math.isfinite(score) for score in scores):
            raise RerankerError("Cross-encoder returned invalid scores")
        ranked = sorted(
            (
                replace(candidate, rerank_score=score)
                for candidate, score in zip(limited, scores, strict=True)
            ),
            key=lambda candidate: (
                -(candidate.rerank_score or 0.0),
                candidate.chunk_id.hex,
            ),
        )
        return ranked[:top_k]

    def _get_model(self):
        if self._model is not None:
            return self._model
        try:
            if self._model_factory is not None:
                self._model = self._model_factory(
                    self.settings.reranker_model,
                    device=self.settings.embedding_device,
                    local_files_only=self.settings.model_local_files_only,
                )
            else:
                from sentence_transformers import (  # type: ignore[reportMissingImports]
                    CrossEncoder,
                )

                self._model = CrossEncoder(
                    self.settings.reranker_model,
                    device=self.settings.embedding_device,
                    model_kwargs={
                        "local_files_only": self.settings.model_local_files_only
                    },
                    tokenizer_kwargs={
                        "local_files_only": self.settings.model_local_files_only
                    },
                    trust_remote_code=False,
                )
        except Exception as exc:
            raise RerankerError(
                "Reranker model is unavailable; install the local-models extra "
                "and download the configured model explicitly"
            ) from exc
        return self._model


class MockReranker:
    def rerank(
        self,
        query: str,
        candidates: Sequence[RetrievedChunk],
        *,
        top_k: int,
    ) -> list[RetrievedChunk]:
        query_terms = set(re.findall(r"\w+", query.casefold(), flags=re.UNICODE))
        ranked: list[RetrievedChunk] = []
        for candidate in candidates:
            content_terms = set(
                re.findall(r"\w+", candidate.content.casefold(), flags=re.UNICODE)
            )
            score = len(query_terms & content_terms) / max(len(query_terms), 1)
            ranked.append(replace(candidate, rerank_score=float(score)))
        ranked.sort(
            key=lambda candidate: (
                -(candidate.rerank_score or 0.0),
                candidate.chunk_id.hex,
            )
        )
        return ranked[:top_k]
