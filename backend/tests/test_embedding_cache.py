from uuid import uuid4

from app.cache.embeddings import (
    NoOpQueryEmbeddingCache,
    query_embedding_cache_key,
)


def test_query_embedding_cache_keys_are_versioned_and_workspace_model_scoped() -> None:
    workspace_one = uuid4()
    workspace_two = uuid4()
    first = query_embedding_cache_key(
        workspace_id=workspace_one,
        model_name="embedding-v1",
        dimensions=384,
        query="  normalize this query ",
    )
    assert first.startswith(f"documind:query-embedding:v1:{workspace_one}:")
    assert first != query_embedding_cache_key(
        workspace_id=workspace_two,
        model_name="embedding-v1",
        dimensions=384,
        query="  normalize this query ",
    )
    assert first != query_embedding_cache_key(
        workspace_id=workspace_one,
        model_name="embedding-v2",
        dimensions=384,
        query="  normalize this query ",
    )


def test_noop_cache_preserves_operation_when_redis_is_disabled() -> None:
    cache = NoOpQueryEmbeddingCache()
    assert cache.get("key") is None
    cache.set("key", [1.0, 0.0])
    cache.delete("key")
    cache.close()
