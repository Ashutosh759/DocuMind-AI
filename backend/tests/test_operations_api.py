from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.db.bootstrap import ensure_default_workspace
from app.db.database import create_session_factory
from app.db.repositories.usage import UsageRepository
from app.main import create_app


def test_health_usage_dashboard_and_request_correlation_are_scoped(
    session,
    engine,
) -> None:
    workspace = ensure_default_workspace(session)
    scope = WorkspaceScope(workspace_id=workspace.id)
    UsageRepository(session, scope).create(
        model_name="test-model",
        provider="test",
        input_tokens=12,
        output_tokens=8,
        estimated_cost=None,
        latency_ms=27,
        cache_hit=True,
    )
    session.commit()
    app = create_app(
        settings=Settings(_env_file=None),
        session_factory=create_session_factory(engine),
    )

    with TestClient(app) as client:
        live = client.get("/health/live", headers={"X-Request-ID": "phase5-test-1"})
        ready = client.get("/health/ready")
        usage = client.get("/api/v1/usage/summary?window_hours=24")
        dashboard = client.get("/api/v1/dashboard/summary")
        invalid_request_id = client.get(
            "/health/live",
            headers={"X-Request-ID": "invalid value with spaces"},
        )

    assert live.status_code == 200
    assert live.headers["x-request-id"] == "phase5-test-1"
    assert ready.status_code == 200
    assert usage.json()["total_requests"] == 1
    assert usage.json()["input_tokens"] == 12
    assert usage.json()["output_tokens"] == 8
    assert usage.json()["cache_hits"] == 1
    assert dashboard.json()["usage"]["total_requests"] == 1
    assert invalid_request_id.headers["x-request-id"] != "invalid value with spaces"
