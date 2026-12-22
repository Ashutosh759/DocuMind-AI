import logging
import re
from time import perf_counter
from uuid import uuid4

from app.observability import tracer_for
from app.core.request_context import request_id_context
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_UUID_PATH_SEGMENT = re.compile(
    r"/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?=/|$)"
)
_REQUEST_LOGGER = logging.getLogger("documind.http")


class RequestCorrelationMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        supplied = headers.get(b"x-request-id", b"").decode("ascii", errors="ignore")
        request_id = supplied if _REQUEST_ID.fullmatch(supplied) else uuid4().hex
        token = request_id_context.set(request_id)
        started = perf_counter()
        status_code = 500
        method = scope.get("method", "UNKNOWN")
        path = scope.get("path", "/")
        metric_route = _UUID_PATH_SEGMENT.sub("/{id}", path)

        async def correlated_send(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                response_headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"x-request-id"
                ]
                response_headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": response_headers}
            await send(message)

        tracer = tracer_for("documind.http")
        try:
            with tracer.start_as_current_span("http.request") as span:
                span.set_attribute("http.request.method", method)
                span.set_attribute("http.route", metric_route)
                span.set_attribute("request.id", request_id)
                await self.app(scope, receive, correlated_send)
                span.set_attribute("http.response.status_code", status_code)
        finally:
            duration = perf_counter() - started
            app_state = scope.get("app")
            observability = (
                getattr(app_state.state, "observability", None)
                if app_state is not None
                else None
            )
            if observability is not None:
                observability.record_request(
                    method=method,
                    route=metric_route,
                    status_code=status_code,
                    duration=duration,
                )
            _REQUEST_LOGGER.info(
                "http_request",
                extra={
                    "request_id": request_id,
                    "http_method": method,
                    "http_path": path,
                    "http_status_code": status_code,
                    "duration_ms": round(duration * 1000, 3),
                },
            )
            request_id_context.reset(token)


class UploadRequestSizeLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        upload_path: str,
        max_request_bytes: int,
    ) -> None:
        self.app = app
        self.upload_path = upload_path
        self.max_request_bytes = max_request_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"] != self.upload_path
        ):
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        content_length = headers.get(b"content-length")
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                declared_length = 0
            if declared_length > self.max_request_bytes:
                await self._send_too_large(send)
                return

        received_bytes = 0
        request_too_large = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received_bytes, request_too_large
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self.max_request_bytes:
                    request_too_large = True
                    return {"type": "http.request", "body": b"", "more_body": False}
            return message

        async def limited_send(message: Message) -> None:
            nonlocal response_started
            if not request_too_large:
                await send(message)
                return
            if message["type"] == "http.response.start" and not response_started:
                response_started = True
                await send(
                    {
                        "type": "http.response.start",
                        "status": 413,
                        "headers": [(b"content-type", b"application/json")],
                    }
                )
            elif message["type"] == "http.response.body" and response_started:
                await send(
                    {
                        "type": "http.response.body",
                        "body": b'{"detail":"Upload request exceeds the configured size limit"}',
                        "more_body": False,
                    }
                )
                response_started = False

        await self.app(scope, limited_receive, limited_send)

    @staticmethod
    async def _send_too_large(send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": b'{"detail":"Upload request exceeds the configured size limit"}',
            }
        )
