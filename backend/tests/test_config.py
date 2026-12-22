import pytest
from pydantic import ValidationError

from app.core.config import (
    DATABASE_VECTOR_DIMENSIONS,
    DEFAULT_EMBEDDING_DIMENSIONS,
    DEFAULT_EMBEDDING_MODEL,
    Settings,
    validate_database_vector_dimension,
)


def test_settings_keep_selected_model_and_vector_dimension_in_sync() -> None:
    settings = Settings(_env_file=None)
    assert settings.embedding_model == DEFAULT_EMBEDDING_MODEL
    assert settings.embedding_dimensions == DEFAULT_EMBEDDING_DIMENSIONS
    validate_database_vector_dimension(settings)


def test_known_embedding_model_rejects_mismatched_dimension() -> None:
    with pytest.raises(
        ValidationError,
        match=f"requires {DEFAULT_EMBEDDING_DIMENSIONS} dimensions",
    ):
        Settings(
            _env_file=None,
            embedding_model=DEFAULT_EMBEDDING_MODEL,
            embedding_dimensions=768,
        )


def test_new_dimension_requires_a_schema_migration() -> None:
    settings = Settings(
        _env_file=None,
        embedding_model="provider/model-v2",
        embedding_dimensions=768,
    )
    with pytest.raises(ValueError, match=str(DATABASE_VECTOR_DIMENSIONS)):
        validate_database_vector_dimension(settings)


def test_pool_settings_are_validated() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, db_pool_size=0)
