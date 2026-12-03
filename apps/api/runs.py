"""Runs for the analyst UI: state, tasks, controls and the event stream.

`GET /v1/engagements/{id}/runs`, `GET /v1/runs/{id}` and `GET /v1/runs/{id}/tasks`
return server-authoritative state: the stored states and reasons, task counts, and
why new work is blocked right now (global stop, engagement stop, no scope in force,
a scope changed since the run started, the run not open). Task inputs are never
returned here. `POST /v1/runs/{id}/pause`, `/resume` and `/cancel` take a reason
and the run version the user saw; a refused transition answers 409 with its code
and the current run, and is audited as `run.<action>_denied`.

Event stream (Server-Sent Events):

`GET /v1/runs/{run_id}/events` returns the run's lifecycle events after the client's
cursor as `text/event-stream` and then ends the response; the browser's EventSource
reconnects after `retry` milliseconds and sends the last event id it saw as
`Last-Event-ID`, so a reconnect resumes exactly after the last delivered event (no
duplicates, no gaps; see packages/database/events.py). Each request is one short
tenant transaction: no connection is held open between polls. Event payloads carry
identifiers, states and the transition reason only.
"""

import json
from collections import Counter
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.audit import Outcome, record_event
from packages.database.cancellation import halt_run
from packages.database.events import MAX_PAGE, START, BadCursor, Cursor, run_events
from packages.database.models import Engagement, Run, Task
from packages.database.run_control import LIVE, pause_run, resume_run
from packages.database.runs import TransitionRejected
from packages.database.scope_authorization import ScopeDenied, authorized_scope
from packages.domain.identity import EngagementId, EngagementUUID
from packages.domain.permissions import Permission
from packages.domain.runs import RunState

MAX_RUNS = 100
MAX_TASKS = 500
OPEN = (RunState.CREATED.value, RunState.RUNNING.value)


class RunSummary(BaseModel):
    id: UUID
    engagement_id: UUID
    state: RunState
    state_reason: str | None
    purpose: str
    version: int
    scope_revision: int | None
    created_at: datetime
    updated_at: datetime
    tasks: dict[str, int]


class RunDetail(RunSummary):
    blocked: list[str]
    """Why the run cannot do new work now; empty when nothing blocks it."""


class TaskItem(BaseModel):
    id: UUID
    task_type: str
    state: str
    state_reason: str | None
    version: int
    scope_revision: int | None
    created_at: datetime
    updated_at: datetime


class RunControl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]
    expected_version: int


RUN_FIELDS = (
    Run.id,
    Run.engagement_id,
    Run.state,
    Run.state_reason,
    Run.purpose,
    Run.version,
    Run.scope_revision,
    Run.created_at,
    Run.updated_at,
)


def _counts(connection: Connection, run_ids: list[UUID]) -> dict[UUID, Counter[str]]:
    counts: dict[UUID, Counter[str]] = {run: Counter() for run in run_ids}
    if run_ids:
        rows = connection.execute(
            select(Task.run_id, Task.state, func.count())
            .where(Task.run_id.in_(run_ids))
            .group_by(Task.run_id, Task.state)
        )
        for run, state, number in rows:
            counts[run][state] = number
    return counts


def blocked_reasons(connection: Connection, run: RunSummary) -> list[str]:
    """Every reason new work is refused now, in the words the database uses."""
    reasons: list[str] = []
    if run.state.value not in OPEN:
        reasons.append(f"run_{run.state.value}")
    try:
        scope = authorized_scope(connection, EngagementUUID(run.engagement_id))
    except ScopeDenied as denied:
        reasons.append(denied.reason.value)
    else:
        # The same checks resume_run makes: the run and its live tasks must all be
        # bound to the revision in force now.
        if run.scope_revision is None:
            reasons.append("scope_unbound")
        else:
            bound = set(
                connection.execute(
                    select(Task.scope_revision)
                    .where(
                        Task.run_id == run.id,
                        Task.state.in_(LIVE),
                        Task.scope_revision.is_not(None),
                    )
                    .distinct()
                ).scalars()
            )
            if bound | {run.scope_revision} != {scope.revision}:
                reasons.append("scope_changed")
    return reasons


RETRY_MS = 2000


def _line(value: str) -> str:
    # SSE fields end at a newline; reasons are single-line already, but never trust it.
    return " ".join(value.splitlines())


def _load_run(connection: Connection, run_id: UUID) -> RunSummary:
    row = (
        connection.execute(select(*RUN_FIELDS).where(Run.id == run_id))
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "run unavailable", headers=PRIVATE_HEADERS)
    return RunSummary(**row, tasks=dict(_counts(connection, [run_id])[run_id]))


def engagement_runs_router(store: AuthStore, engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/v1/engagements")

    @router.get("/{engagement_id}/runs")
    def list_runs(
        request: Request,
        response: Response,
        engagement_id: EngagementId,
        org_id: OrgHeader,
    ) -> list[RunSummary]:
        """Newest first, at most MAX_RUNS."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_RUNS
        ) as (connection, _, _):
            visible = connection.execute(
                select(Engagement.id).where(Engagement.id == engagement_id)
            ).one_or_none()
            if visible is None:
                raise HTTPException(
                    404, "engagement unavailable", headers=PRIVATE_HEADERS
                )
            rows = (
                connection.execute(
                    select(*RUN_FIELDS)
                    .where(Run.engagement_id == engagement_id)
                    .order_by(Run.created_at.desc(), Run.id.desc())
                    .limit(MAX_RUNS)
                )
                .mappings()
                .all()
            )
            counts = _counts(connection, [row["id"] for row in rows])
            return [RunSummary(**row, tasks=dict(counts[row["id"]])) for row in rows]

    return router


def runs_router(store: AuthStore, engine: Engine, origin: str) -> APIRouter:
    router = APIRouter(prefix="/v1/runs")

    @router.get("/{run_id}")
    def get_run(
        request: Request, response: Response, run_id: UUID, org_id: OrgHeader
    ) -> RunDetail:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_RUNS
        ) as (connection, _, _):
            run = _load_run(connection, run_id)
            return RunDetail(
                **run.model_dump(), blocked=blocked_reasons(connection, run)
            )

    @router.get("/{run_id}/tasks")
    def list_tasks(
        request: Request, response: Response, run_id: UUID, org_id: OrgHeader
    ) -> list[TaskItem]:
        """Oldest first, at most MAX_TASKS. Inputs are not included."""
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.READ_RUNS
        ) as (connection, _, _):
            _load_run(connection, run_id)
            rows = (
                connection.execute(
                    select(
                        Task.id,
                        Task.task_type,
                        Task.state,
                        Task.state_reason,
                        Task.version,
                        Task.scope_revision,
                        Task.created_at,
                        Task.updated_at,
                    )
                    .where(Task.run_id == run_id)
                    .order_by(Task.created_at, Task.id)
                    .limit(MAX_TASKS)
                )
                .mappings()
                .all()
            )
            return [TaskItem.model_validate(row) for row in rows]

    def control(
        request: Request, run_id: UUID, org_id: OrgHeader, body: RunControl, action: str
    ) -> Response:
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.CONTROL_ENGAGEMENT,
            csrf_origin=origin,
        ) as (connection, access, principal):
            # Compare under the row lock the lifecycle functions take next (in the
            # same order), so a change committed meanwhile cannot slip past the check.
            locked = connection.execute(
                select(Run.version).where(Run.id == run_id).with_for_update()
            ).scalar_one_or_none()
            if locked is None:
                raise HTTPException(404, "run unavailable", headers=PRIVATE_HEADERS)
            refused: str | None = None
            if locked != body.expected_version:
                refused = "stale_run_version"
            else:
                try:
                    with connection.begin_nested():
                        if action == "pause":
                            pause_run(
                                connection,
                                org_id=access.org_id,
                                actor=principal.id,
                                run_id=run_id,
                                reason=body.reason,
                            )
                        elif action == "resume":
                            resume_run(
                                connection,
                                org_id=access.org_id,
                                actor=principal.id,
                                role=access.role,
                                run_id=run_id,
                                reason=body.reason,
                            )
                        else:
                            halt_run(
                                connection,
                                org_id=access.org_id,
                                actor=principal.id,
                                run_id=run_id,
                                reason=body.reason,
                            )
                except TransitionRejected as rejected:
                    refused = rejected.reason.split(":", 1)[0]
            if refused is not None:
                # The savepoint undid every partial change, and with it any denial
                # the lifecycle wrote; record one here. The response is returned,
                # not raised, so this event commits.
                record_event(
                    connection,
                    org_id=access.org_id,
                    actor=principal.id,
                    action=f"run.{action}_denied",
                    object_type="run",
                    object_id=run_id,
                    outcome=Outcome.DENIED,
                    reason=refused,
                )
            current = _load_run(connection, run_id)
            detail = RunDetail(
                **current.model_dump(), blocked=blocked_reasons(connection, current)
            )
        body_json = detail.model_dump(mode="json")
        if refused is not None:
            return JSONResponse(
                {"detail": refused, "run": body_json},
                status_code=409,
                headers=PRIVATE_HEADERS,
            )
        return JSONResponse(body_json, headers=PRIVATE_HEADERS)

    @router.post("/{run_id}/pause", response_model=RunDetail)
    def pause(
        request: Request, run_id: UUID, org_id: OrgHeader, body: RunControl
    ) -> Response:
        return control(request, run_id, org_id, body, "pause")

    @router.post("/{run_id}/resume", response_model=RunDetail)
    def resume(
        request: Request, run_id: UUID, org_id: OrgHeader, body: RunControl
    ) -> Response:
        return control(request, run_id, org_id, body, "resume")

    @router.post("/{run_id}/cancel", response_model=RunDetail)
    def cancel(
        request: Request, run_id: UUID, org_id: OrgHeader, body: RunControl
    ) -> Response:
        return control(request, run_id, org_id, body, "cancel")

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
