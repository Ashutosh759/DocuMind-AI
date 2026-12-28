from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app.auth.supabase import SupabaseTokenVerifier, TokenVerificationError
from app.core.auth_context import bind_authenticated_user, reset_authenticated_user
from app.core.workspace import AuthenticatedWorkspaceResolver


async def authenticated_workspace_context(
    request: Request,
) -> AsyncIterator[None]:
    settings = request.app.state.settings
    if settings.runtime_mode == "local":
        yield
        return

    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="A valid access token is required")

    verifier: SupabaseTokenVerifier = request.app.state.token_verifier
    try:
        user_id: UUID = await run_in_threadpool(verifier.verify, token.strip())
    except TokenVerificationError:
        raise HTTPException(status_code=401, detail="A valid access token is required") from None

    context_token = bind_authenticated_user(user_id)
    try:
        def provision_workspace() -> None:
            with request.app.state.session_factory() as session:
                AuthenticatedWorkspaceResolver().resolve(session)
                session.commit()

        await run_in_threadpool(provision_workspace)
        yield
    finally:
        reset_authenticated_user(context_token)
