"""Server-controlled request correlation ID middleware and context accessor."""

from contextvars import ContextVar
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

_correlation_id_ctx: ContextVar[str | None] = ContextVar("correlation_id", default=None)


def get_correlation_id() -> str | None:
    """Return the active server-generated correlation ID, if inside an HTTP request."""
    return _correlation_id_ctx.get()


class CorrelationIdMiddleware:
    """Assign a fresh server-generated UUIDv4 correlation ID to every HTTP request.

    Client-supplied ``X-Request-ID`` headers are intentionally ignored so untrusted callers
    cannot inject control characters or spoof another request's audit correlation ID.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        correlation_id = str(uuid.uuid4())
        token = _correlation_id_ctx.set(correlation_id)

        async def send_with_correlation_header(message: Message) -> None:
            if message.get("type") == "http.response.start":
                raw_headers = list(message.get("headers") or [])
                filtered = [
                    (k, v)
                    for k, v in raw_headers
                    if k.lower() != b"x-request-id"
                ]
                filtered.append((b"x-request-id", correlation_id.encode("ascii")))
                message["headers"] = filtered
            await send(message)

        try:
            await self.app(scope, receive, send_with_correlation_header)
        finally:
            _correlation_id_ctx.reset(token)
