"""Deterministic run coordinator on LangGraph with a durable Postgres checkpoint.

The graph is a small state machine: `load` (run open, scope in force, run moved to
running) then `generate` (methodology tasks in bounded batches) until planning is
done or a stop reason is set. Each step opens its own tenant transaction, so a crash
loses at most the step in progress; the checkpoint (thread `<org>:<run>`, references
only) lets the same call resume after the last completed step. Task generation is
idempotent, so a replayed step never duplicates tasks. Every resume re-checks that the
scope revision in force is the one the run started with.
"""

import os
from collections.abc import Callable
from typing import Any
from uuid import UUID

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, StateGraph
from sqlalchemy import select
from sqlalchemy.engine import Engine

from packages.agent.state import MAX_TASK_REFS, GraphState, checked
from packages.database.models import Run
from packages.database.planner import generate_review_tasks, require_open_run
from packages.database.runs import TransitionRejected, move_run
from packages.database.scope_authorization import ScopeDenied, authorized_scope
from packages.database.tenant import tenant_transaction
from packages.domain.identity import (
    EngagementId,
    EngagementUUID,
    OrganizationId,
    OrganizationUUID,
    UserId,
    UserUUID,
)
from packages.domain.methodology import LoadedCatalog, load_catalog
from packages.domain.runs import RunState

MAX_STEPS = 25
BATCH = 50
TRACING = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
)


class TracingEnabled(RuntimeError):
    """External trace export would send tenant references off the host."""


def refuse_external_tracing() -> None:
    for name in TRACING:
        if os.environ.get(name, "").strip().lower() not in ("", "0", "false", "no"):
            raise TracingEnabled(f"{name} must be unset or false")


def thread_id(org_id: UUID, run_id: UUID) -> str:
    return f"{org_id}:{run_id}"


def _ids(state: GraphState) -> tuple[OrganizationId, UserId, EngagementId, UUID]:
    return (
        OrganizationUUID(UUID(state["org_id"])),
        UserUUID(UUID(state["actor_id"])),
        EngagementUUID(UUID(state["engagement_id"])),
        UUID(state["run_id"]),
    )


def build(
    engine: Engine,
    catalog: Callable[[], LoadedCatalog] = load_catalog,
    max_steps: int = MAX_STEPS,
) -> StateGraph[GraphState]:
    def guarded(step: Callable[[GraphState], dict[str, Any]]) -> Callable[..., Any]:
        def run(state: GraphState) -> GraphState:
            state = checked(state)
            if state.get("steps", 0) >= max_steps:
                return checked({**state, "stop_reason": "step_limit"})
            try:
                changes = step(state)
            except (TransitionRejected, ScopeDenied) as error:
                reason = getattr(error, "reason", None) or str(error.args[0])
                changes = {"stop_reason": str(getattr(reason, "value", reason))}
            return checked({**state, **changes, "steps": state.get("steps", 0) + 1})

        return run

    def load(state: GraphState) -> dict[str, Any]:
        org, actor, engagement, run = _ids(state)
        with tenant_transaction(engine, actor, org) as (connection, _):
            require_open_run(connection, engagement, run)
            scope = authorized_scope(connection, engagement, lock=True)
            current = connection.execute(
                select(Run.state, Run.version).where(Run.id == run)
            ).one()
            if current.state == RunState.CREATED:
                move_run(
                    connection,
                    org_id=org,
                    actor=actor,
                    run_id=run,
                    to=RunState.RUNNING,
                    reason="coordinator started",
                    expected_version=current.version,
                )
        return {"scope_revision": scope.revision, "phase": "generate"}

    def generate(state: GraphState) -> dict[str, Any]:
        org, actor, engagement, run = _ids(state)
        loaded = catalog()
        if loaded.sha256 != state["catalog_sha256"]:
            return {"stop_reason": "catalog_changed"}
        with tenant_transaction(engine, actor, org) as (connection, _):
            scope = authorized_scope(connection, engagement, lock=True)
            if scope.revision != state.get("scope_revision"):
                return {"stop_reason": "scope_changed"}
            result = generate_review_tasks(
                connection,
                org_id=org,
                engagement_id=engagement,
                run_id=run,
                actor=actor,
                loaded=loaded,
                limit=BATCH,
            )
        task_ids = [*state.get("task_ids", []), *(str(t) for t in result.created)]
        if len(task_ids) > MAX_TASK_REFS:
            return {"stop_reason": "task_limit"}
        if result.truncated:
            return {"task_ids": task_ids}
        return {"task_ids": task_ids, "phase": "planned", "stop_reason": "planned"}

    def route(state: GraphState) -> str:
        return END if state.get("stop_reason") else "generate"

    graph = StateGraph(GraphState)
    graph.add_node("load", guarded(load))
    graph.add_node("generate", guarded(generate))
    graph.set_entry_point("load")
    graph.add_conditional_edges("load", route, {"generate": "generate", END: END})
    graph.add_conditional_edges("generate", route, {"generate": "generate", END: END})
    return graph


def coordinate(
    engine: Engine,
    *,
    org_id: OrganizationId,
    actor: UserId,
    engagement_id: EngagementId,
    run_id: UUID,
    catalog: Callable[[], LoadedCatalog] = load_catalog,
    max_steps: int = MAX_STEPS,
) -> GraphState:
    """Start the run's graph, or resume it from its last checkpoint."""
    refuse_external_tracing()
    config: Any = {
        "configurable": {"thread_id": thread_id(org_id, run_id)},
        "recursion_limit": max_steps + 5,
    }
    raw = engine.raw_connection()
    try:
        connection = raw.driver_connection
        assert connection is not None
        raw.rollback()
        connection.autocommit = True
        # Session-wide for this dedicated connection, which is discarded afterwards.
        connection.execute(
            "SELECT set_config('sentinel.org_id', %s, false)", (str(org_id),)
        )
        connection.execute("SET search_path TO sentinel_graph")
        saver = PostgresSaver(connection)
        app = build(engine, catalog, max_steps).compile(checkpointer=saver)
        snapshot = app.get_state(config)
        if not snapshot.values:
            start = checked(
                {
                    "org_id": str(org_id),
                    "engagement_id": str(engagement_id),
                    "run_id": str(run_id),
                    "actor_id": str(actor),
                    "catalog_sha256": catalog().sha256,
                }
            )
            result = app.invoke(start, config, durability="sync")
        elif snapshot.next:
            result = app.invoke(None, config, durability="sync")
        else:
            result = snapshot.values
        return checked(result)
    finally:
        raw.invalidate()
