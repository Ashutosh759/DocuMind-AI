import hashlib
import json
import logging
from typing import Protocol
from uuid import UUID

from app.core.config import Settings

logger = logging.getLogger(__name__)


class QueryEmbeddingCache(Protocol):
    def get(self, key: str) -> list[float] | None: ...

    def set(self, key: str, vector: list[float]) -> None: ...

    def delete(self, key: str) -> None: ...

    def close(self) -> None: ...


class NoOpQueryEmbeddingCache:
    def get(self, key: str) -> list[float] | None:
        return None

    def set(self, key: str, vector: list[float]) -> None:
        return None

    def delete(self, key: str) -> None:
        return None

    def close(self) -> None:
        return None


class RedisQueryEmbeddingCache:
    def __init__(self, settings: Settings) -> None:
        if settings.redis_url is None:
            raise ValueError("REDIS_URL is required for Redis query cache")
        try:
            from redis import Redis

            self._redis = Redis.from_url(
                settings.redis_url.get_secret_value(),
                decode_responses=True,
                socket_connect_timeout=1,
                socket_timeout=1,
            )
        except ImportError as exc:
            raise RuntimeError(
                "Install the backend cache extra to enable Redis caching"
            ) from exc
        self._ttl_seconds = settings.redis_cache_ttl_seconds

    def get(self, key: str) -> list[float] | None:
        try:
            value = self._redis.get(key)
            if value is None:
                return None
            vector = json.loads(value)
            if not isinstance(vector, list) or not all(
                isinstance(item, (int, float)) for item in vector
            ):
                logger.warning("Ignoring malformed Redis query embedding")
                self.delete(key)
                return None
            return [float(item) for item in vector]
        except Exception:
            logger.warning("Redis query cache read failed; computing embedding", exc_info=True)
            return None

    def set(self, key: str, vector: list[float]) -> None:
        try:
            self._redis.setex(
                key,
                self._ttl_seconds,
                json.dumps(vector, separators=(",", ":")),
            )
        except Exception:
            logger.warning("Redis query cache write failed", exc_info=True)

    def delete(self, key: str) -> None:
        try:
            self._redis.delete(key)
        except Exception:
            logger.warning("Redis query cache invalidation failed", exc_info=True)

    def close(self) -> None:
        try:
            self._redis.close()
        except Exception:
            logger.warning("Redis query cache client close failed", exc_info=True)


def create_query_embedding_cache(settings: Settings) -> QueryEmbeddingCache:
    if settings.redis_url is None:
        return NoOpQueryEmbeddingCache()
    try:
        return RedisQueryEmbeddingCache(settings)
    except RuntimeError:
        logger.warning(
            "Redis URL is configured but the cache extra is unavailable; caching is disabled"
        )
        return NoOpQueryEmbeddingCache()


def query_embedding_cache_key(
    *,
    workspace_id: UUID,
    model_name: str,
    dimensions: int,
    query: str,
) -> str:
    fingerprint = hashlib.sha256(
        f"{model_name}:{dimensions}:{query}".encode("utf-8")
    ).hexdigest()
    return f"documind:query-embedding:v1:{workspace_id}:{fingerprint}"
