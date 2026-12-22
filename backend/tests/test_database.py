from sqlalchemy import Engine, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateIndex, CreateTable

from app.core.config import Settings
from app.db.base import Base
from app.db.database import (
    check_database_connection,
    create_database_engine,
    create_session_factory,
    session_scope,
)


def test_database_health_check_uses_an_independent_connection(engine: Engine) -> None:
    check_database_connection(engine)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT 1")) == 1


def test_session_factory_and_scope_close_sessions(engine: Engine) -> None:
    factory: sessionmaker = create_session_factory(engine)
    with session_scope(factory) as session:
        assert session.execute(text("SELECT 1")).scalar_one() == 1


def test_engine_uses_configured_pool_settings() -> None:
    settings = Settings(
        _env_file=None,
        db_pool_size=3,
        db_max_overflow=2,
        db_pool_timeout_seconds=15,
        db_pool_recycle_seconds=900,
    )
    engine = create_database_engine(settings)
    try:
        assert engine.pool.size() == 3
        assert engine.pool.status().startswith("Pool size: 3")
    finally:
        engine.dispose()


def test_postgresql_vector_index_uses_hnsw_cosine_and_skips_nulls() -> None:
    chunks = Base.metadata.tables["chunks"]
    index = next(
        index for index in chunks.indexes if index.name == "ix_chunks_embedding_cosine"
    )
    ddl = str(CreateIndex(index).compile(dialect=postgresql.dialect()))

    assert "USING hnsw" in ddl
    assert "vector_cosine_ops" in ddl
    assert "WHERE embedding IS NOT NULL" in ddl


def test_postgresql_model_ddl_declares_vector_and_usage_delete_contract() -> None:
    chunks = Base.metadata.tables["chunks"]
    chunks_ddl = str(CreateTable(chunks).compile(dialect=postgresql.dialect()))
    assert "embedding VECTOR(384)" in chunks_ddl
    assert "metadata JSONB" in chunks_ddl

    usage_events = Base.metadata.tables["usage_events"]
    usage_ddl = str(CreateTable(usage_events).compile(dialect=postgresql.dialect()))
    assert (
        "FOREIGN KEY(workspace_id, message_id) REFERENCES messages "
        "(workspace_id, id) ON DELETE SET NULL (message_id)"
    ) in usage_ddl
