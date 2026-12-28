from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import (
    Field,
    PostgresDsn,
    SecretStr,
    TypeAdapter,
    ValidationInfo,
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
    runtime_mode: Literal["local", "hosted_demo"] = "local"
    embedding_provider: Literal["local", "cloudflare"] = "local"
    storage_backend: Literal["local", "supabase"] = "local"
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
    max_pdf_pages: int | None = Field(default=None, ge=1, le=10000)
    max_active_documents: int = Field(default=3, ge=1, le=100)
    max_questions_per_workspace_per_day: int = Field(default=5, ge=1, le=1000)
    document_lifetime_hours: int = Field(default=72, ge=1, le=720)
    global_daily_inference_budget: int = Field(default=50000, ge=1)
    global_daily_upload_count: int = Field(default=5, ge=1)
    global_daily_upload_bytes: int = Field(default=25 * 1024 * 1024, ge=1)
    global_active_document_bytes_limit: int = Field(default=500 * 1024 * 1024, ge=1)
    upload_storage_path: Path = Path("./data/uploads")
    supabase_url: str | None = None
    supabase_service_role_key: SecretStr | None = None
    supabase_storage_bucket: str = "documind-private"
    supabase_jwks_url: str | None = None
    supabase_jwt_issuer: str | None = None
    cleanup_secret: SecretStr | None = None
    cloudflare_account_id: str | None = None
    cloudflare_api_token: SecretStr | None = None
    job_worker_enabled: bool = False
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

    @field_validator("supabase_url", "supabase_jwks_url", "supabase_jwt_issuer")
    @classmethod
    def validate_optional_https_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Hosted Supabase URLs must be HTTPS URLs without credentials")
        return value.rstrip("/")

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
    def validate_cors_origins(
        cls, values: tuple[str, ...], info: ValidationInfo
    ) -> tuple[str, ...]:
        normalized = tuple(value.strip().rstrip("/") for value in values)
        for value in normalized:
            parsed = urlsplit(value)
            if (
                parsed.scheme not in {"http", "https"}
                or (
                    info.data.get("runtime_mode", "local") == "local"
                    and (
                        parsed.hostname not in {"localhost", "127.0.0.1"}
                        or parsed.port is None
                    )
                )
                or parsed.username
                or parsed.password
                or parsed.path
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    "CORS_ALLOWED_ORIGINS must contain explicit origins without paths"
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
        if self.runtime_mode == "hosted_demo":
            database_host = self.database_url.hosts()[0]["host"]
            if database_host in {"localhost", "127.0.0.1", "::1"}:
                raise ValueError("Hosted mode requires a remote DATABASE_URL")
            if self.db_pool_size > 2 or self.db_max_overflow != 0:
                raise ValueError(
                    "Hosted mode requires DB_POOL_SIZE <= 2 and DB_MAX_OVERFLOW=0"
                )
            if self.storage_backend != "supabase":
                raise ValueError("Hosted mode requires STORAGE_BACKEND=supabase")
            if not self.supabase_url or not self.supabase_service_role_key:
                raise ValueError(
                    "Hosted mode requires SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY"
                )
            if not self.supabase_storage_bucket.strip():
                raise ValueError("SUPABASE_STORAGE_BUCKET must not be empty")
            if not self.cleanup_secret:
                raise ValueError("Hosted mode requires CLEANUP_SECRET")
            if self.embedding_provider != "cloudflare":
                raise ValueError("Hosted mode requires EMBEDDING_PROVIDER=cloudflare")
            if not self.cloudflare_account_id or not self.cloudflare_api_token:
                raise ValueError(
                    "Hosted mode requires CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN"
                )
            if self.embedding_model != "@cf/baai/bge-small-en-v1.5":
                raise ValueError(
                    "Hosted mode requires @cf/baai/bge-small-en-v1.5 for indexing and queries"
                )
            if self.embedding_dimensions != 384:
                raise ValueError("Hosted BGE embeddings require 384 dimensions")
            if self.chunk_size_tokens > 100 or self.chunk_overlap_tokens > 20:
                raise ValueError(
                    "Hosted chunks must use at most 100 estimated tokens and 20 overlap tokens"
                )
            if self.embedding_batch_size > 16 or self.max_document_chunks > 500:
                raise ValueError(
                    "Hosted embedding batches and document chunk counts exceed the public limits"
                )
            if self.llm_provider != "openai_compatible":
                raise ValueError("Hosted mode requires the OpenAI-compatible LLM provider")
            if not self.llm_base_url or not self.llm_model:
                raise ValueError("Hosted mode requires LLM_BASE_URL and LLM_MODEL")
            expected_llm_url = (
                "https://api.cloudflare.com/client/v4/accounts/"
                f"{self.cloudflare_account_id}/ai/v1"
            )
            if self.llm_base_url.rstrip("/") != expected_llm_url:
                raise ValueError("Hosted mode must use the configured Cloudflare AI endpoint")
            if self.llm_model != "@cf/google/gemma-4-26b-a4b-it":
                raise ValueError(
                    "Hosted mode requires the reviewed Gemma 4 Workers AI model"
                )
            if self.generation_max_output_tokens > 512:
                raise ValueError("Hosted output is limited to 512 tokens")
            if self.max_upload_size_mb > 5:
                raise ValueError("Hosted uploads are limited to 5 MB")
            if self.max_pdf_pages != 30:
                raise ValueError("Hosted PDFs are limited to 30 pages")
            if self.document_lifetime_hours != 72:
                raise ValueError("Hosted documents must expire after 72 hours")
            if not self.job_worker_enabled:
                raise ValueError("Hosted mode requires the in-process job worker")
            if self.reranker_enabled or self.redis_url is not None:
                raise ValueError("Hosted mode requires reranking and Redis to be disabled")
            if self.context_token_budget > 2000:
                raise ValueError("Hosted context budget must not exceed 2000 tokens")
            if self.max_active_documents != 3:
                raise ValueError("Hosted workspaces are limited to 3 active documents")
            if self.max_questions_per_workspace_per_day != 5:
                raise ValueError("Hosted workspaces are limited to 5 questions per day")
            if (
                len(self.cors_allowed_origins) != 1
                or not self.cors_allowed_origins[0].startswith("https://")
            ):
                raise ValueError("Hosted mode requires exactly one HTTPS CORS origin")
            if not self.supabase_jwks_url:
                object.__setattr__(
                    self,
                    "supabase_jwks_url",
                    f"{self.supabase_url}/auth/v1/.well-known/jwks.json",
                )
            if not self.supabase_jwt_issuer:
                object.__setattr__(
                    self,
                    "supabase_jwt_issuer",
                    f"{self.supabase_url}/auth/v1",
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
