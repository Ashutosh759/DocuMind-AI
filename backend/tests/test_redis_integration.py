import os
import uuid

import pytest

from app.cache.embeddings import RedisQueryEmbeddingCache, query_embedding_cache_key
from app.core.config import Settings


def test_redis_query_embedding_cache_round_trip_and_ttl() -> None:
    redis_url = os.getenv("DOCUMIND_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Set DOCUMIND_TEST_REDIS_URL to an isolated disposable Redis instance")

    cache = RedisQueryEmbeddingCache(
        Settings(
            _env_file=None,
            redis_url=redis_url,
            redis_cache_ttl_seconds=60,
        )
    )
    key = query_embedding_cache_key(
        workspace_id=uuid.uuid4(),
        model_name="test-model",
        dimensions=3,
        query="cache integration",
    )
    try:
        cache.delete(key)
        assert cache.get(key) is None
        cache.set(key, [0.1, 0.2, 0.3])
        assert cache.get(key) == [0.1, 0.2, 0.3]
        assert cache._redis.ttl(key) > 0
        cache.delete(key)
        assert cache.get(key) is None
    finally:
        cache.close()
