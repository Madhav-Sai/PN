"""Assign each request a correlation ID for logs, errors and audit events."""

import re
from uuid import UUID, uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from packages.database.audit import correlation

HEADER = b"x-correlation-id"
CANONICAL_UUID = re.compile(
    rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)


class CorrelationMiddleware:
    """Accept a well-formed client ID or create one, and echo it on the response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        supplied = [value for name, value in scope["headers"] if name == HEADER]
        value = (
            UUID(supplied[0].decode("ascii"))
            if len(supplied) == 1 and CANONICAL_UUID.fullmatch(supplied[0])
            else uuid4()
        )
        token = correlation.set(value)

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (name, data)
                    for name, data in message.get("headers", [])
                    if name != HEADER
                ]
                headers.append((HEADER, str(value).encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            correlation.reset(token)
