"""Run event stream (Server-Sent Events) for the analyst UI.

`GET /v1/runs/{run_id}/events` returns the run's lifecycle events after the client's
cursor as `text/event-stream` and then ends the response; the browser's EventSource
reconnects after `retry` milliseconds and sends the last event id it saw as
`Last-Event-ID`, so a reconnect resumes exactly after the last delivered event (no
duplicates, no gaps; see packages/database/events.py). Each request is one short
tenant transaction: no connection is held open between polls. Event payloads carry
identifiers, states and the transition reason only.
"""

import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.events import MAX_PAGE, START, BadCursor, Cursor, run_events
from packages.database.runs import TransitionRejected
from packages.domain.permissions import Permission

RETRY_MS = 2000


def _line(value: str) -> str:
    # SSE fields end at a newline; reasons are single-line already, but never trust it.
    return " ".join(value.splitlines())


def runs_router(store: AuthStore, engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/v1/runs")

    @router.get("/{run_id}/events")
    def events(
        request: Request,
        run_id: UUID,
        org_id: OrgHeader,
        last_event_id: Annotated[str | None, Header()] = None,
        after: Annotated[str | None, Query(max_length=48)] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = MAX_PAGE,
    ) -> Response:
        raw = last_event_id if last_event_id is not None else after
        try:
            cursor = START if raw is None or raw == "" else Cursor.parse(raw)
        except BadCursor:
            raise HTTPException(
                400, "invalid event cursor", headers=PRIVATE_HEADERS
            ) from None
        with organization_access(
            request, store, engine, org_id, Permission.READ_RUNS
        ) as (connection, _, _):
            try:
                found = run_events(connection, run_id, cursor, limit)
            except TransitionRejected:
                raise HTTPException(
                    404, "run unavailable", headers=PRIVATE_HEADERS
                ) from None
        chunks = [f"retry: {RETRY_MS}\n\n"]
        for event in found:
            data = json.dumps(
                {
                    "object_type": event.object_type,
                    "object_id": str(event.object_id),
                    "from_state": event.from_state,
                    "to_state": event.to_state,
                    "reason": event.reason,
                    "version": event.version,
                    "at": event.at.isoformat(),
                },
                separators=(",", ":"),
                ensure_ascii=True,
            )
            chunks.append(
                f"id: {event.cursor}\nevent: {event.object_type}\n"
                f"data: {_line(data)}\n\n"
            )
        return Response(
            "".join(chunks),
            media_type="text/event-stream",
            headers={**PRIVATE_HEADERS, "Cache-Control": "no-store"},
        )

    return router
