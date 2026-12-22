import math
import re
from collections.abc import Sequence


def _tokens(text: str | None) -> list[str]:
    if not text:
        return []
    return re.findall(r"\w+", text.casefold(), flags=re.UNICODE)


def answer_token_f1(expected: str | None, actual: str | None) -> float | None:
    expected_tokens = _tokens(expected)
    if not expected_tokens:
        return None
    actual_tokens = _tokens(actual)
    if not actual_tokens:
        return 0.0
    expected_counts: dict[str, int] = {}
    actual_counts: dict[str, int] = {}
    for token in expected_tokens:
        expected_counts[token] = expected_counts.get(token, 0) + 1
    for token in actual_tokens:
        actual_counts[token] = actual_counts.get(token, 0) + 1
    overlap = sum(
        min(count, actual_counts.get(token, 0))
        for token, count in expected_counts.items()
    )
    precision = overlap / len(actual_tokens)
    recall = overlap / len(expected_tokens)
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def retrieval_metrics(
    expected_source: str | None,
    retrieved_sources: Sequence[str],
    *,
    k: int,
) -> dict[str, float | None]:
    if expected_source is None:
        return {
            "hit_rate": None,
            "precision_at_k": None,
            "recall_at_k": None,
            "mrr": None,
            "ndcg_at_k": None,
        }
    relevant = {expected_source.casefold()}
    top_sources = list(retrieved_sources[:k])
    relevance = [1.0 if source.casefold() in relevant else 0.0 for source in top_sources]
    relevant_count = sum(relevance)
    reciprocal_rank = next(
        (1 / rank for rank, score in enumerate(relevance, start=1) if score > 0),
        0.0,
    )
    dcg = sum(score / math.log2(rank + 1) for rank, score in enumerate(relevance, start=1))
    return {
        "hit_rate": 1.0 if relevant_count else 0.0,
        "precision_at_k": relevant_count / k,
        "recall_at_k": relevant_count,
        "mrr": reciprocal_rank,
        "ndcg_at_k": dcg,
    }
