from datetime import UTC, datetime, timedelta
from io import BytesIO
import json
from uuid import UUID
from urllib.error import HTTPError

from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
import pytest
import jwt
from cryptography.hazmat.primitives.asymmetric import ec

from app.core.config import Settings
from app.core.auth_context import bind_authenticated_user, reset_authenticated_user
from app.core.scope import LOCAL_WORKSPACE_ID, WorkspaceScope
from app.db.repositories.documents import DocumentRepository
from app.db.repositories.jobs import JobRepository
from app.db.repositories.usage import DailyUsageRepository, UsageLimitExceeded
from app.db.database import create_session_factory
from app.embeddings.providers import CloudflareWorkersAIEmbeddings
from app.generation.context import BuiltContext
from app.generation.providers import OpenAICompatibleProvider
from app.main import create_app
from app.documents.loaders import DocumentValidationError
from app.documents.service import DocumentService
from app.documents.storage import DocumentStorageError, LocalDocumentStorage, SupabaseDocumentStorage
from app.auth.supabase import SupabaseTokenVerifier, TokenVerificationError


def hosted_settings(**overrides) -> Settings:
    values = {
        "_env_file": None,
        "runtime_mode": "hosted_demo",
        "database_url": "postgresql+psycopg://demo:secret@db.example.test:5432/postgres",
        "db_pool_size": 2,
        "db_max_overflow": 0,
        "supabase_url": "https://project.supabase.co",
        "supabase_service_role_key": SecretStr("service-role-test"),
        "cleanup_secret": SecretStr("cleanup-test"),
        "cloudflare_account_id": "account-test",
        "cloudflare_api_token": SecretStr("cloudflare-test"),
        "embedding_provider": "cloudflare",
        "storage_backend": "supabase",
        "embedding_model": "@cf/baai/bge-small-en-v1.5",
        "embedding_dimensions": 384,
        "chunk_size_tokens": 100,
        "chunk_overlap_tokens": 20,
        "embedding_batch_size": 16,
        "max_document_chunks": 500,
        "llm_base_url": "https://api.cloudflare.com/client/v4/accounts/account-test/ai/v1",
        "llm_model": "@cf/google/gemma-4-26b-a4b-it",
        "context_token_budget": 1800,
        "max_upload_size_mb": 5,
        "max_pdf_pages": 30,
        "max_active_documents": 3,
        "max_questions_per_workspace_per_day": 5,
        "document_lifetime_hours": 72,
        "job_worker_enabled": True,
        "cors_allowed_origins": ("https://demo.vercel.app",),
    }
    return Settings(**(values | overrides))


def test_hosted_configuration_fails_closed_and_local_defaults_remain() -> None:
    local = Settings(_env_file=None)
    assert local.runtime_mode == "local"
    assert local.global_daily_upload_count == 5
    assert local.global_daily_upload_bytes == 25 * 1024 * 1024
    with pytest.raises(ValidationError, match="Hosted mode requires"):
        Settings(_env_file=None, runtime_mode="hosted_demo")
    assert hosted_settings().runtime_mode == "hosted_demo"


def test_daily_usage_reservation_is_atomic_and_rejects_over_limit(session) -> None:
    repository = DailyUsageRepository(session)
    assert repository.reserve("global:test-day", 7, 10) == 7
    assert repository.reserve("global:test-day", 3, 10) == 10
    with pytest.raises(UsageLimitExceeded):
        repository.reserve("global:test-day", 1, 10)
    session.rollback()


def test_system_job_claim_can_claim_across_workspaces_but_retains_owner(session) -> None:
    from tests.conftest import create_document, create_workspace

    first = create_workspace(session)
    second = create_workspace(session)
    first_document = create_document(session, first.id)
    second_document = create_document(session, second.id)
    session.commit()
    with session.begin():
        first_job = JobRepository(session, WorkspaceScope(workspace_id=first.id)).enqueue_document_index(first_document.id)
        second_job = JobRepository(session, WorkspaceScope(workspace_id=second.id)).enqueue_document_index(second_document.id)
        first_id, second_id = first_job.id, second_job.id
    with session.begin():
        claimed = JobRepository(
            session, WorkspaceScope(workspace_id=LOCAL_WORKSPACE_ID)
        ).claim_next(worker_id="hosted-worker", lease_seconds=60, global_claim=True)
        assert claimed is not None
        assert (claimed.id, claimed.workspace_id) in {
            (first_id, first.id),
            (second_id, second.id),
        }


def test_expired_documents_are_hidden_from_scoped_repository(session) -> None:
    from tests.conftest import create_document, create_workspace

    workspace = create_workspace(session)
    document = create_document(session, workspace.id)
    document.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    session.commit()
    assert DocumentRepository.expired(session) == [document]
    repository = DocumentRepository(session, WorkspaceScope(workspace_id=workspace.id))
    assert repository.get(document.id) is None
    assert repository.get_any(document.id) is not None


def test_hosted_document_limit_is_enforced_by_backend(session, tmp_path) -> None:
    from uuid import uuid4

    user_id = uuid4()
    token = bind_authenticated_user(user_id)
    try:
        settings = hosted_settings(upload_storage_path=tmp_path)
        service = DocumentService(
            session,
            settings=settings,
            storage=LocalDocumentStorage(settings),
        )
        for index in range(3):
            service.upload(
                filename=f"doc-{index}.md",
                content_type="text/markdown",
                stream=BytesIO(f"Document {index} text".encode()),
            )
        with pytest.raises(DocumentValidationError, match="at most 3"):
            service.upload(
                filename="doc-3.md",
                content_type="text/markdown",
                stream=BytesIO(b"Fourth document"),
            )
        assert DocumentRepository(session, WorkspaceScope(workspace_id=user_id)).count_active() == 3
    finally:
        reset_authenticated_user(token)


def test_global_stored_document_budget_spans_anonymous_workspaces(session, tmp_path) -> None:
    from uuid import uuid4

    settings = hosted_settings(
        upload_storage_path=tmp_path,
        global_active_document_bytes_limit=15,
    )
    service = DocumentService(
        session,
        settings=settings,
        storage=LocalDocumentStorage(settings),
    )
    first_token = bind_authenticated_user(uuid4())
    try:
        service.upload(
            filename="first.md",
            content_type="text/markdown",
            stream=BytesIO(b"1234567890"),
        )
    finally:
        reset_authenticated_user(first_token)

    second_token = bind_authenticated_user(uuid4())
    try:
        with pytest.raises(UsageLimitExceeded):
            service.upload(
                filename="second.md",
                content_type="text/markdown",
                stream=BytesIO(b"123456"),
            )
    finally:
        reset_authenticated_user(second_token)


def test_expired_document_cleanup_is_idempotent(session, tmp_path) -> None:
    from tests.conftest import create_document, create_workspace

    workspace = create_workspace(session)
    document = create_document(session, workspace.id)
    document.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    session.commit()
    assert DocumentRepository.expired(session) == [document]
    settings = hosted_settings(upload_storage_path=tmp_path)
    service = DocumentService(
        session,
        settings=settings,
        storage=LocalDocumentStorage(settings),
    )
    assert service.cleanup_expired() == 1
    assert service.cleanup_expired() == 0
    assert DocumentRepository(session, WorkspaceScope(workspace_id=workspace.id)).get_any(document.id) is None


class _Response:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self) -> bytes:
        return self.data


def test_cloudflare_embedding_response_order_and_validation() -> None:
    vectors = [[float(index)] * 384 for index in (2, 1)]

    def opener(_request, timeout):
        assert timeout > 0
        return _Response(json.dumps({
            "data": [
                {"index": 1, "embedding": vectors[0]},
                {"index": 0, "embedding": vectors[1]},
            ]
        }).encode())

    provider = CloudflareWorkersAIEmbeddings(
        hosted_settings(_env_file=None), opener=opener
    )
    result = provider.embed_documents(["first", "second"])
    assert result[0][0] == 1.0
    assert result[1][0] == 2.0


def test_supabase_token_verifier_checks_signature_and_expiration() -> None:
    settings = hosted_settings()
    verifier = SupabaseTokenVerifier(settings)
    private_key = ec.generate_private_key(ec.SECP256R1())

    class SigningKey:
        key = private_key.public_key()

    class Jwks:
        def get_signing_key_from_jwt(self, _token):
            return SigningKey()

    verifier.client = Jwks()
    now = datetime.now(UTC)
    subject = UUID("00000000-0000-0000-0000-0000000000ab")
    claims = {
        "sub": str(subject),
        "role": "authenticated",
        "iss": settings.supabase_jwt_issuer,
        "aud": "authenticated",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
    }
    token = jwt.encode(claims, private_key, algorithm="ES256")
    assert verifier.verify(token) == subject
    expired = jwt.encode(
        claims | {"exp": int((now - timedelta(minutes=5)).timestamp())},
        private_key,
        algorithm="ES256",
    )
    with pytest.raises(TokenVerificationError):
        verifier.verify(expired)
    with pytest.raises(TokenVerificationError):
        verifier.verify("invalid")


def test_hosted_generation_uses_cloudflare_openai_compatible_request() -> None:
    captured = []

    def opener(request, timeout):
        assert timeout > 0
        captured.append(request)
        return _Response(json.dumps({
            "choices": [{"message": {"content": '{"answer":"Supported.","citations":[]}'}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 4},
        }).encode())

    provider = OpenAICompatibleProvider(hosted_settings(), opener=opener, sleep=lambda _: None)
    output = provider.generate(
        question="What is supported?",
        context=BuiltContext("[]", (), "Answer from evidence.", "What is supported?"),
        sources=(),
        max_output_tokens=512,
        temperature=0.1,
    )
    assert output.answer == "Supported."
    assert captured[0].full_url.endswith("/chat/completions")
    assert captured[0].get_header("Authorization") == "Bearer cloudflare-test"
    request_body = json.loads(captured[0].data)
    assert request_body["model"] == "@cf/google/gemma-4-26b-a4b-it"
    assert request_body["max_tokens"] == 512


def test_supabase_storage_uses_private_authenticated_object_requests() -> None:
    captured = []

    def opener(request, timeout):
        captured.append(request)
        return _Response(b"")

    settings = Settings(
        _env_file=None,
        supabase_url="https://project.supabase.co",
        supabase_service_role_key=SecretStr("private-storage-key"),
    )
    storage = SupabaseDocumentStorage(settings, opener=opener)
    workspace_id = UUID("00000000-0000-0000-0000-000000000001")
    document_id = UUID("00000000-0000-0000-0000-000000000002")
    key = storage.save_original(
        workspace_id=workspace_id,
        document_id=document_id,
        extension=".md",
        original=b"private document",
    )
    assert key.startswith(f"{workspace_id}/")
    assert captured[0].get_header("Authorization") == "Bearer private-storage-key"
    assert "/object/" in captured[0].full_url


def test_supabase_storage_compensates_for_partial_extraction_upload() -> None:
    methods = []

    def opener(request, timeout):
        methods.append(request.method)
        if len(methods) == 2:
            raise HTTPError(request.full_url, 500, "mock failure", {}, BytesIO())
        return _Response(b"")

    settings = Settings(
        _env_file=None,
        supabase_url="https://project.supabase.co",
        supabase_service_role_key=SecretStr("private-storage-key"),
    )
    storage = SupabaseDocumentStorage(settings, opener=opener)
    with pytest.raises(DocumentStorageError):
        storage.save_extracted_text("workspace/document.md", "extracted text")
    assert methods == ["POST", "POST", "DELETE"]


def test_hosted_api_requires_bearer_and_isolates_anonymous_workspaces(engine) -> None:
    from uuid import uuid4

    settings = hosted_settings()
    app = create_app(settings=settings, session_factory=create_session_factory(engine))

    user_a, user_b = uuid4(), uuid4()

    class Verifier:
        def verify(self, token: str) -> UUID:
            return {"browser-a": user_a, "browser-b": user_b}[token]

    app.state.token_verifier = Verifier()
    client = TestClient(app)
    assert client.get("/api/v1/collections").status_code == 401
    created = client.post(
        "/api/v1/collections",
        headers={"Authorization": "Bearer browser-a"},
        json={"name": "Private to A"},
    )
    assert created.status_code == 201
    visible_to_other = client.get(
        "/api/v1/collections", headers={"Authorization": "Bearer browser-b"}
    )
    assert visible_to_other.status_code == 200
    assert visible_to_other.json()["items"] == []


def test_hosted_worker_claims_renews_and_completes_for_owner(engine, session, monkeypatch):
    from types import SimpleNamespace

    from app.db.database import create_session_factory
    from app.ingestion.indexing import DocumentIndexingService
    from app.worker import JobWorker
    from tests.conftest import create_document, create_workspace

    worker = JobWorker(create_session_factory(engine), settings=hosted_settings())
    assert worker.run_once() is False
    owner = create_workspace(session)
    scope = WorkspaceScope(workspace_id=owner.id)
    document = create_document(session, owner.id)
    repository = JobRepository(session, scope)
    job = repository.enqueue_document_index(document.id)
    session.commit()

    def index(service, document_id):
        assert service.workspace_resolver.resolve(service.session) == scope
        assert service.lease_guard()
        return SimpleNamespace(
            document_id=document_id, chunk_count=1, embedding_model="fake", elapsed_ms=1
        )

    monkeypatch.setattr(DocumentIndexingService, "index_document", index)
    assert worker.run_once() is True
    session.refresh(job)
    assert job.status == "succeeded"
    assert job.workspace_id == owner.id


@pytest.mark.parametrize("listing", [b"[]", b'[{"name":"doc.extracted.txt"}]', b"{}", b"bad", None])
def test_hosted_delete_checks_optional_objects_and_restores_on_error(listing):
    moves = []
    searches = []

    def opener(request, timeout):
        body = json.loads(request.data)
        if "/object/list/" in request.full_url:
            assert body["prefix"] == "workspace"
            searches.append(body["search"])
            if listing is None:
                raise HTTPError(request.full_url, 403, "denied", {}, BytesIO())
            return _Response(listing)
        source = body["sourceKey"]
        moves.append(source)
        if source.endswith((".txt", ".json")):
            raise HTTPError(request.full_url, 400, "rejected", {}, BytesIO())
        return _Response(b"{}")

    storage = SupabaseDocumentStorage(hosted_settings(), opener=opener)
    if listing == b"[]":
        deletion = storage.stage_delete("workspace/doc.pdf")
        assert [key for key, _ in deletion.moved_files] == ["workspace/doc.pdf"]
        assert searches == ["doc.extracted.txt", "doc.sources.json"]
    else:
        with pytest.raises(DocumentStorageError):
            storage.stage_delete("workspace/doc.pdf")
        assert moves[-1].startswith("__staged_delete__/")
        assert moves[-1].endswith("/workspace/doc.pdf")


def test_hosted_delete_never_ignores_rejected_original_move():
    def opener(request, timeout):
        assert request.full_url.endswith("/object/move")
        raise HTTPError(request.full_url, 400, "rejected", {}, BytesIO())

    storage = SupabaseDocumentStorage(hosted_settings(), opener=opener)
    with pytest.raises(DocumentStorageError):
        storage.stage_delete("workspace/doc.pdf")


@pytest.mark.parametrize("status", [403, 500, None])
def test_optional_move_failure_restores_in_reverse_order_without_listing(status):
    moves = []

    def opener(request, timeout):
        assert request.full_url.endswith("/object/move")
        body = json.loads(request.data)
        moves.append((body["sourceKey"], body["destinationKey"]))
        if len(moves) == 3:
            if status is None:
                raise TimeoutError()
            raise HTTPError(request.full_url, status, "failed", {}, BytesIO())
        return _Response(b"{}")

    storage = SupabaseDocumentStorage(hosted_settings(), opener=opener)
    with pytest.raises(DocumentStorageError):
        storage.stage_delete("workspace/doc.pdf")
    assert moves[3:] == [(dest, src) for src, dest in reversed(moves[:2])]
