"""Deny direct PostgREST access to application tables for browser roles.

Revision ID: public_demo_0003
Revises: public_demo_0002
Create Date: 2026-12-29
"""

from typing import Sequence

from alembic import op

revision: str = "public_demo_0003"
down_revision: str | None = "public_demo_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_APPLICATION_TABLES = (
    "workspaces",
    "collections",
    "documents",
    "collection_documents",
    "chunks",
    "background_jobs",
    "conversations",
    "messages",
    "citations",
    "usage_events",
    "evaluation_runs",
    "evaluation_results",
    "daily_usage_counters",
)


def upgrade() -> None:
    # The browser uses Supabase only for Auth. All application data flows through
    # FastAPI, so the public API roles get no direct table or sequence access.
    # RLS adds a deny-by-default barrier if grants are changed later.
    for table in _APPLICATION_TABLES:
        op.execute(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY')

    op.execute(
        """
        DO $lockdown$
        DECLARE role_name text;
        BEGIN
            FOREACH role_name IN ARRAY ARRAY['anon', 'authenticated'] LOOP
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = role_name) THEN
                    EXECUTE format(
                        'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM %I',
                        role_name
                    );
                    EXECUTE format(
                        'REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM %I',
                        role_name
                    );
                    EXECUTE format(
                        'ALTER DEFAULT PRIVILEGES IN SCHEMA public '
                        'REVOKE ALL PRIVILEGES ON TABLES FROM %I',
                        role_name
                    );
                    EXECUTE format(
                        'ALTER DEFAULT PRIVILEGES IN SCHEMA public '
                        'REVOKE ALL PRIVILEGES ON SEQUENCES FROM %I',
                        role_name
                    );
                END IF;
            END LOOP;
        END
        $lockdown$;
        """
    )


def downgrade() -> None:
    # Intentionally keep the deny-by-default grants and RLS on downgrade. Restoring
    # browser access would expose private workspace data after a rollback.
    pass
