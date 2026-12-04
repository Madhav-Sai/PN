"""Deterministic run coordinator on LangGraph with a durable Postgres checkpoint.

The graph is a small state machine: `load` (run open, scope in force, run moved to
running), `generate` (methodology tasks in bounded batches), `admit` (policy check of
each proposed task, in batches) and, when some tasks need approval, `approval`: a
durable LangGraph interrupt. The run then waits, across process restarts, until the
caller resumes it; each awaiting task is re-checked against the exact approved input
and the scope in force before it is queued. Each step opens its own tenant transaction, so a crash
loses at most the step in progress; the checkpoint (thread `<org>:<run>`, references
only) lets the same call resume after the last completed step. Task generation is
idempotent, so a replayed step never duplicates tasks. Every resume re-checks that the
scope revision in force is the one the run started with.

Limits end the run's graph with an explicit, audited stop reason (`run.limit_reached`):
`step_limit` (counted steps), `time_limit` (wall-clock seconds of the run's own work;
time spent paused for a person's approval does not count), `task_limit` (task
references the checkpoint may hold) and `job_limit` (the database's per-run task cap,
`run_job_limit`). Model token use is capped per run by the model planner
(`token_limit`).
"""

import hashlib
import json
import os
import time
from collections.abc import Callable, Hashable
from typing import Any
from uuid import UUID

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

from packages.agent.state import MAX_TASK_REFS, GraphState, checked
from packages.database.ai_planner import is_job_limit
from packages.database.audit import Outcome, record_event
from packages.database.models import Run, Task
from packages.database.planner import (
    PLANNERS,
    generate_review_tasks,
    require_open_run,
)
from packages.database.runs import TransitionRejected, move_run
from packages.database.scope_authorization import ScopeDenied, authorized_scope
from packages.database.task_policy import check_task_policy, resume_after_approval
from packages.database.tenant import tenant_transaction
from packages.domain.identity import (
    EngagementId,
    EngagementUUID,
    OrganizationId,
    OrganizationUUID,
    UserId,
)
from packages.domain.methodology import LoadedCatalog, load_catalog
from packages.domain.runs import RunState, TaskState

MAX_STEPS = 25
MAX_DURATION = 15 * 60  # seconds of the run's own work
LIMITS = frozenset(
    {"step_limit", "time_limit", "task_limit", "job_limit", "repeated_state"}
)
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


def fingerprint(state: GraphState) -> str:
    """Digest of what a step can change: phase, tasks, approvals and the admission
    backlog. Counters and the deadline are left out: they move on every step."""
    body = json.dumps(
        [
            state.get("phase"),
            sorted(state.get("task_ids", [])),
            sorted(state.get("awaiting", [])),
            state.get("pending", 0),
        ]
    )
    return hashlib.sha256(body.encode()).hexdigest()


def thread_id(org_id: UUID, run_id: UUID) -> str:
    return f"{org_id}:{run_id}"


class CallerRefused(PermissionError):
    """The caller may not drive this run."""


def build(
    engine: Engine,
    catalog: Callable[[], LoadedCatalog] = load_catalog,
    max_steps: int = MAX_STEPS,
    *,
    caller: UserId,
    max_duration: int = MAX_DURATION,
    clock: Callable[[], float] = time.time,
) -> StateGraph[GraphState]:
    """Every step runs as `caller`, the user driving the graph now, with that user's
    current role; never as the user who started the run (`actor_id` in the state)."""

    def _ids(state: GraphState) -> tuple[OrganizationId, UserId, EngagementId, UUID]:
        return (
            OrganizationUUID(UUID(state["org_id"])),
            caller,
            EngagementUUID(UUID(state["engagement_id"])),
            UUID(state["run_id"]),
        )

    def guarded(
        step: Callable[[GraphState], dict[str, Any]], *, counted: bool = True
    ) -> Callable[..., Any]:
        """`counted=False` for the approval step: it runs only when a person resumes
        the run, so polling a paused run never spends the run's step budget."""

        def run(state: GraphState) -> GraphState:
            state = checked(state)
            if not state.get("deadline"):
                state = checked({**state, "deadline": int(clock()) + max_duration})
            if counted and state.get("steps", 0) >= max_steps:
                return stop(state, "step_limit")
            if counted and clock() >= state["deadline"]:
                return stop(state, "time_limit")
            try:
                changes = step(state)
            except (TransitionRejected, ScopeDenied) as error:
                reason = getattr(error, "reason", None) or str(error.args[0])
                changes = {"stop_reason": str(getattr(reason, "value", reason))}
            except DBAPIError as error:
                if is_job_limit(error):
                    changes = {"stop_reason": "job_limit"}
                elif "run_not_open" in str(error.orig):
                    changes = {"stop_reason": "run_not_open"}  # halted meanwhile
                else:
                    raise
            steps = state.get("steps", 0) + (1 if counted else 0)
            result = checked({**state, **changes, "steps": steps})
            if result.get("stop_reason") in LIMITS:
                return stop(result, str(result["stop_reason"]))
            if counted and not result.get("stop_reason"):
                # H-04: a step that leaves the run exactly as the previous one did
                # made no progress and would repeat until a limit. Stop it for review.
                mark = fingerprint(result)
                if mark == state.get("fingerprint"):
                    return stop(result, "repeated_state")
                result = checked({**result, "fingerprint": mark})
            return result

        return run

    def stop(state: GraphState, reason: str) -> GraphState:
        org, actor, _, run = _ids(state)
        with tenant_transaction(engine, actor, org) as (connection, _member):
            record_event(
                connection,
                org_id=org,
                actor=actor,
                action="run.limit_reached",
                object_type="run",
                object_id=run,
                outcome=Outcome.DENIED,
                reason=reason,
            )
        return checked({**state, "stop_reason": reason})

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
                    scope_revision=scope.revision,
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
            # From the database, so a replayed step (whose tasks already exist)
            # still reports every task of the run.
            task_ids = [
                str(task)
                for task in connection.execute(
                    select(Task.id)
                    .where(Task.run_id == run)
                    .order_by(Task.created_at, Task.id)
                    .limit(MAX_TASK_REFS + 1)
                ).scalars()
            ]
        if len(task_ids) > MAX_TASK_REFS:
            return {"stop_reason": "task_limit"}
        if result.truncated:
            return {"task_ids": task_ids}
        return {"task_ids": task_ids, "phase": "admit"}

    def awaiting(connection: Connection, run: UUID) -> list[str]:
        return [
            str(task)
            for task in connection.execute(
                select(Task.id)
                .where(Task.run_id == run, Task.state == "awaiting_approval")
                .order_by(Task.created_at, Task.id)
                .limit(MAX_TASK_REFS)
            ).scalars()
        ]

    def admit(state: GraphState) -> dict[str, Any]:
        org, actor, engagement, run = _ids(state)
        with tenant_transaction(engine, actor, org) as (connection, member):
            require_open_run(connection, engagement, run)
            proposed = list(
                connection.execute(
                    select(Task.id)
                    .where(Task.run_id == run, Task.state == "proposed")
                    .order_by(Task.created_at, Task.id)
                    .limit(BATCH + 1)
                ).scalars()
            )
            for task in proposed[:BATCH]:
                check_task_policy(
                    connection, org_id=org, actor=actor, role=member.role, task_id=task
                )
            waiting = awaiting(connection, run)
            pending = connection.scalar(
                select(func.count()).where(Task.run_id == run, Task.state == "proposed")
            )
        if len(proposed) > BATCH:
            return {"awaiting": waiting, "pending": int(pending or 0)}
        if waiting:
            return {"awaiting": waiting, "phase": "awaiting_approval"}
        return {"awaiting": [], "phase": "admitted", "stop_reason": "admitted"}

    def approval(state: GraphState) -> dict[str, Any]:
        # Durable pause. Only task references go into the interrupt payload. Code
        # before this line runs again on resume, so it must stay side-effect free.
        interrupt({"awaiting": list(state.get("awaiting", []))})
        org, actor, engagement, run = _ids(state)
        # Waiting for a person is not the run's own work: the clock restarts here.
        deadline = int(clock()) + max_duration
        blocked = False
        with tenant_transaction(engine, actor, org) as (connection, member):
            require_open_run(connection, engagement, run)
            # The tasks awaiting approval *now*: one cancelled or decided elsewhere
            # meanwhile is simply no longer listed.
            for task in awaiting(connection, run):
                try:
                    with connection.begin_nested():
                        decision = resume_after_approval(
                            connection,
                            org_id=org,
                            actor=actor,
                            role=member.role,
                            task_id=UUID(task),
                        )
                except TransitionRejected:
                    continue  # e.g. another requester's task: it keeps waiting
                blocked = blocked or decision.state is TaskState.BLOCKED
            waiting = awaiting(connection, run)
        if blocked:
            # The scope changed while waiting: those tasks need a new policy check
            # (and approval) under the new revision; this run is bound to the old one.
            return {
                "awaiting": waiting,
                "stop_reason": "scope_changed",
                "deadline": deadline,
            }
        if waiting:
            return {"awaiting": waiting, "deadline": deadline}
        return {
            "awaiting": [],
            "phase": "admitted",
            "stop_reason": "admitted",
            "deadline": deadline,
        }

    def route(state: GraphState) -> str:
        if state.get("stop_reason"):
            return END
        phase = state.get("phase")
        if phase == "awaiting_approval":
            return "approval"
        return "admit" if phase == "admit" else "generate"

    graph = StateGraph(GraphState)
    graph.add_node("load", guarded(load))
    graph.add_node("generate", guarded(generate))
    graph.add_node("admit", guarded(admit))
    graph.add_node("approval", guarded(approval, counted=False))
    graph.set_entry_point("load")
    targets: dict[Hashable, str] = {
        "generate": "generate",
        "admit": "admit",
        "approval": "approval",
        END: END,
    }
    for node in ("load", "generate", "admit", "approval"):
        graph.add_conditional_edges(node, route, targets)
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
    resume_approvals: bool = False,
    max_duration: int = MAX_DURATION,
    clock: Callable[[], float] = time.time,
) -> GraphState:
    """Start the run's graph, or continue it from its last checkpoint.

    The caller must be a current member allowed to plan in this organization, and the
    run must belong to the engagement named; the checkpoint is read only after that.
    Every step then runs as the caller. A run paused for approvals stays paused (its
    state is returned with phase `awaiting_approval`) until called with
    `resume_approvals=True`."""
    refuse_external_tracing()
    with tenant_transaction(engine, actor, org_id) as (tenant, member):
        if member.role not in PLANNERS:
            raise CallerRefused("role_not_permitted")
        require_open_run(tenant, engagement_id, run_id)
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
        # Only LangGraph's own and plain types are decoded from stored checkpoints.
        saver = PostgresSaver(
            connection, serde=JsonPlusSerializer(allowed_msgpack_modules=None)
        )
        app = build(
            engine,
            catalog,
            max_steps,
            caller=actor,
            max_duration=max_duration,
            clock=clock,
        ).compile(checkpointer=saver)
        snapshot = app.get_state(config)
        if snapshot.values and (
            snapshot.values.get("engagement_id") != str(engagement_id)
            or snapshot.values.get("org_id") != str(org_id)
        ):
            raise CallerRefused("run_mismatch")
        # A crash right after the input checkpoint leaves values that exist only as
        # pending input writes (the channels are still empty): that thread has not
        # started, so it is started again from the same references.
        unstarted = (snapshot.metadata or {}).get("source") == "input"
        if not snapshot.values or unstarted:
            start = checked(
                {
                    "org_id": str(org_id),
                    "engagement_id": str(engagement_id),
                    "run_id": str(run_id),
                    "actor_id": str(actor),
                    "catalog_sha256": catalog().sha256,
                    # A restart keeps the run's recorded starter and catalog.
                    **{
                        key: snapshot.values[key]
                        for key in ("actor_id", "catalog_sha256")
                        if unstarted and snapshot.values.get(key)
                    },
                }
            )
            result = app.invoke(start, config, durability="sync")
        elif any(task.interrupts for task in snapshot.tasks):
            if not resume_approvals:
                return checked(snapshot.values)
            result = app.invoke(Command(resume=True), config, durability="sync")
        elif snapshot.next:
            result = app.invoke(None, config, durability="sync")
        elif not snapshot.values.get("stop_reason"):
            # A crash between a step's commit and its checkpoint can leave a thread
            # whose last step's writes are saved but whose routing is not: no next
            # node and no stop reason. Re-apply the visible state (which includes those
            # writes) as a step output and route from it again; `route` depends only on
            # the state, and every step is idempotent.
            if snapshot.values.get("phase", "load") == "load":
                # `load` itself left nothing visible: run it (it is idempotent).
                result = app.invoke(Command(goto="load"), config, durability="sync")
            else:
                app.update_state(config, dict(snapshot.values), as_node="load")
                result = app.invoke(None, config, durability="sync")
        else:
            result = snapshot.values
        result = {k: v for k, v in result.items() if k != "__interrupt__"}
        return checked(result)
    finally:
        raw.invalidate()
