from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import (
    Field,
    PostgresDsn,
    SecretStr,
    TypeAdapter,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_EMBEDDING_DIMENSIONS = 384
DATABASE_VECTOR_DIMENSIONS = 384
_DEFAULT_DATABASE_URL: PostgresDsn = TypeAdapter(PostgresDsn).validate_python(
    "postgresql+psycopg://documind:documind@localhost:5432/documind"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        env_ignore_empty=True,
        extra="ignore",
        frozen=True,
    )

    database_url: PostgresDsn = _DEFAULT_DATABASE_URL
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    db_pool_timeout_seconds: float = Field(default=30, gt=0)
    db_pool_recycle_seconds: int = Field(default=1800, gt=0)
    api_v1_prefix: str = "/api/v1"
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    embedding_dimensions: int = Field(
        default=DEFAULT_EMBEDDING_DIMENSIONS,
        gt=0,
        le=2000,
    )
    max_upload_size_mb: int = Field(default=20, ge=1, le=1024)
    upload_storage_path: Path = Path("./data/uploads")
    allowed_document_extensions: tuple[str, ...] = (
        ".pdf",
        ".docx",
        ".html",
        ".htm",
        ".md",
        ".markdown",
    )
    allowed_document_mime_types: tuple[str, ...] = (
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "text/html",
        "text/markdown",
        "text/plain",
        "application/octet-stream",
    )
    chunk_size_tokens: int = Field(default=220, ge=16, le=256)
    chunk_overlap_tokens: int = Field(default=40, ge=0, le=255)
    embedding_batch_size: int = Field(default=32, ge=1, le=256)
    max_document_chunks: int = Field(default=5000, ge=1, le=50000)
    retrieval_mode: Literal["vector", "bm25", "hybrid"] = "hybrid"
    retrieval_candidate_count: int = Field(default=20, ge=1, le=100)
    retrieval_top_k: int = Field(default=5, ge=1, le=50)
    bm25_max_chunks: int = Field(default=10000, ge=1, le=100000)
    rrf_constant: int = Field(default=60, ge=1, le=1000)
    reranker_enabled: bool = False
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    reranker_candidate_limit: int = Field(default=20, ge=1, le=100)
    reranker_failure_fallback: bool = True
    model_local_files_only: bool = True
    embedding_device: str = "cpu"
    context_token_budget: int = Field(default=3000, ge=128, le=32000)
    generation_max_output_tokens: int = Field(default=512, ge=1, le=4096)
    llm_provider: str = "openai_compatible"
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: SecretStr | None = None
    llm_timeout_seconds: float = Field(default=30, gt=0, le=300)
    llm_temperature: float = Field(default=0.2, ge=0, le=2)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    max_question_characters: int = Field(default=2000, ge=1, le=10000)
    conversation_history_max_messages: int = Field(default=10, ge=0, le=50)
    conversation_history_max_characters: int = Field(default=12000, ge=256, le=50000)
    conversation_turn_lease_seconds: int = Field(default=900, ge=30, le=3600)
    redis_url: SecretStr | None = None
    redis_cache_ttl_seconds: int = Field(default=3600, ge=1, le=604800)
    cors_allowed_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    )
    otel_enabled: bool = False
    otel_exporter_otlp_endpoint: SecretStr | None = None
    otel_service_name: str = "documind-api"
    job_worker_poll_seconds: float = Field(default=1, gt=0, le=60)
    job_lease_seconds: int = Field(default=300, ge=30, le=3600)
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    job_retry_base_seconds: int = Field(default=5, ge=1, le=3600)

    @field_validator("database_url")
    @classmethod
    def require_psycopg_driver(cls, value: PostgresDsn) -> PostgresDsn:
        if value.scheme != "postgresql+psycopg":
            raise ValueError("DATABASE_URL must use the postgresql+psycopg driver")
        return value

    @field_validator("embedding_model")
    @classmethod
    def require_embedding_model(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("EMBEDDING_MODEL must not be empty")
        return normalized

    @field_validator("api_v1_prefix")
    @classmethod
    def validate_api_v1_prefix(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        if not normalized.startswith("/") or normalized == "/":
            raise ValueError("API_V1_PREFIX must be a non-root absolute path")
        return normalized

    @field_validator("allowed_document_extensions")
    @classmethod
    def normalize_document_extensions(
        cls, values: tuple[str, ...]
    ) -> tuple[str, ...]:
        normalized = tuple(value.strip().lower() for value in values)
        if not normalized or any(
            not value.startswith(".") or value == "." for value in normalized
        ):
            raise ValueError("ALLOWED_DOCUMENT_EXTENSIONS must contain file extensions")
        if len(set(normalized)) != len(normalized):
            raise ValueError("ALLOWED_DOCUMENT_EXTENSIONS must not contain duplicates")
        return normalized

    @field_validator("allowed_document_mime_types")
    @classmethod
    def normalize_document_mime_types(
        cls, values: tuple[str, ...]
    ) -> tuple[str, ...]:
        normalized = tuple(value.strip().lower() for value in values)
        if not normalized or any(
            "/" not in value or value.startswith("/") or value.endswith("/")
            for value in normalized
        ):
            raise ValueError("ALLOWED_DOCUMENT_MIME_TYPES must contain MIME types")
        if len(set(normalized)) != len(normalized):
            raise ValueError("ALLOWED_DOCUMENT_MIME_TYPES must not contain duplicates")
        return normalized

    @field_validator("cors_allowed_origins")
    @classmethod
    def validate_cors_origins(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        normalized = tuple(value.strip().rstrip("/") for value in values)
        for value in normalized:
            parsed = urlsplit(value)
            if (
                parsed.scheme not in {"http", "https"}
                or parsed.hostname not in {"localhost", "127.0.0.1"}
                or parsed.port is None
                or parsed.username
                or parsed.password
                or parsed.path
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    "CORS_ALLOWED_ORIGINS must contain explicit loopback development origins"
                )
        if len(set(normalized)) != len(normalized):
            raise ValueError("CORS_ALLOWED_ORIGINS must not contain duplicates")
        return normalized

    @field_validator("otel_exporter_otlp_endpoint")
    @classmethod
    def validate_otel_endpoint(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        parsed = urlsplit(value.get_secret_value())
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "OTEL_EXPORTER_OTLP_ENDPOINT must be an HTTP(S) collector base URL"
            )
        return value

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        parsed = urlsplit(value.get_secret_value())
        if parsed.scheme not in {"redis", "rediss"} or not parsed.hostname:
            raise ValueError("REDIS_URL must be a redis:// or rediss:// URL")
        return value

    @field_validator("retrieval_mode")
    @classmethod
    def validate_retrieval_mode(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"vector", "bm25", "hybrid"}:
            raise ValueError("RETRIEVAL_MODE must be vector, bm25, or hybrid")
        return normalized

    @field_validator("llm_provider")
    @classmethod
    def validate_llm_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"openai_compatible", "mock"}:
            raise ValueError("LLM_PROVIDER must be openai_compatible or mock")
        return normalized

    @model_validator(mode="after")
    def validate_known_model_dimension(self) -> "Settings":
        if self.chunk_overlap_tokens >= self.chunk_size_tokens:
            raise ValueError("CHUNK_OVERLAP_TOKENS must be smaller than chunk size")
        if (
            self.embedding_model == DEFAULT_EMBEDDING_MODEL
            and self.embedding_dimensions != DEFAULT_EMBEDDING_DIMENSIONS
        ):
            raise ValueError(
                f"{DEFAULT_EMBEDDING_MODEL} requires "
                f"{DEFAULT_EMBEDDING_DIMENSIONS} dimensions"
            )
        if self.otel_enabled and self.otel_exporter_otlp_endpoint is None:
            raise ValueError(
                "OTEL_EXPORTER_OTLP_ENDPOINT is required when OTEL_ENABLED is true"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


def validate_database_vector_dimension(settings: Settings) -> None:
    if settings.embedding_dimensions != DATABASE_VECTOR_DIMENSIONS:
        raise ValueError(
            "EMBEDDING_DIMENSIONS does not match the current database schema "
            f"({DATABASE_VECTOR_DIMENSIONS}). Change the vector column through "
            "a reviewed Alembic migration before changing this setting."
        )
