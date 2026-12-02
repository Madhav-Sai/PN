"""Deterministic methodology task generation for a run.

For each methodology check that is still pending, is applicable to the engagement's
current in-scope facts and belongs to the loaded (hash-pinned) catalog, propose one
registered review task. The same inputs always give the same tasks in the same order;
checks already covered by a live task in the engagement are skipped, and the breadth
per call is capped. Nothing here contacts a target: tasks only review stored evidence.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.engine import Connection, Row

from packages.database.audit import record_event
from packages.database.checks import CheckStatus, in_scope_facts
from packages.database.models import (
    Engagement,
    Membership,
    MethodologyCheck,
    Run,
    Task,
)
from packages.database.runs import TransitionRejected, propose_task, task_input_hash
from packages.domain.identity import (
    EngagementId,
    MembershipRole,
    OrganizationId,
    UserId,
)
from packages.domain.methodology import LoadedCatalog, plan, review_task_type
from packages.domain.runs import TERMINAL_TASK_STATES, RunState

MAX_TASKS = 200
OPEN_RUN_STATES = frozenset({RunState.CREATED, RunState.RUNNING})
# A task in these states no longer covers its check, so the check may be planned again.
RETIRED = frozenset(TERMINAL_TASK_STATES - {"completed"})
# Roles that may plan work (the policy's analyst-work roles).
PLANNERS = frozenset({MembershipRole.LEAD, MembershipRole.ANALYST})


def require_planner(
    connection: Connection, org_id: OrganizationId, actor: UserId
) -> MembershipRole:
    """The actor's stored role, which must allow planning. Never trusted from the
    caller; the membership row is visible only for the transaction's own user."""
    stored = connection.execute(
        select(Membership.role).where(
            Membership.org_id == org_id, Membership.user_id == actor
        )
    ).scalar_one_or_none()
    if stored is None or MembershipRole(stored) not in PLANNERS:
        raise TransitionRejected("role_not_permitted")
    return MembershipRole(stored)


def lock_planning(connection: Connection, engagement_id: EngagementId) -> None:
    """Serialize planning per engagement until the transaction ends, so concurrent
    calls cannot both pass the duplicate check or the per-run model cap."""
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"sentinel.plan:{engagement_id}"},
    )


@dataclass(frozen=True)
class Generated:
    created: tuple[UUID, ...]
    skipped_existing: int
    truncated: bool


def _task_input(check: Row[Any]) -> dict[str, object]:
    return {
        "methodology_check": str(check.id),
        "check_id": check.check_id,
        "check_version": check.check_version,
        "catalog_sha256": check.catalog_sha256,
        "asset_id": str(check.asset_id) if check.asset_id else None,
        "service_id": str(check.service_id) if check.service_id else None,
    }


def require_open_run(
    connection: Connection, engagement_id: EngagementId, run_id: UUID
) -> None:
    """The run belongs to this engagement, is open, and the engagement is not stopped."""
    run = connection.execute(
        select(Run.state, Run.engagement_id).where(Run.id == run_id)
    ).one_or_none()
    if run is None or run.engagement_id != engagement_id:
        raise TransitionRejected("run_unavailable")
    if run.state not in OPEN_RUN_STATES:
        raise TransitionRejected(f"run_not_open:{run.state}")
    engagement = connection.execute(
        select(Engagement.status, Engagement.stop_flag).where(
            Engagement.id == engagement_id
        )
    ).one_or_none()
    if engagement is None:
        raise TransitionRejected("engagement_unavailable")
    if engagement.stop_flag or engagement.status in ("stopped", "closed"):
        raise TransitionRejected("engagement_stopped")


def covered_hashes(
    connection: Connection, engagement_id: EngagementId, run_id: UUID
) -> set[str]:
    """Inputs already planned: live tasks anywhere in the engagement, and any task in
    this run (a run holds each input once, whatever state it reached)."""
    return set(
        connection.execute(
            select(Task.input_hash).where(
                Task.engagement_id == engagement_id,
                (Task.state.not_in(RETIRED)) | (Task.run_id == run_id),
            )
        ).scalars()
    )


def generate_review_tasks(
    connection: Connection,
    *,
    org_id: OrganizationId,
    engagement_id: EngagementId,
    run_id: UUID,
    actor: UserId,
    loaded: LoadedCatalog,
    limit: int = MAX_TASKS,
) -> Generated:
    if not 1 <= limit <= MAX_TASKS:
        raise ValueError("limit must be between 1 and MAX_TASKS")
    require_planner(connection, org_id, actor)
    lock_planning(connection, engagement_id)
    require_open_run(connection, engagement_id, run_id)

    # Applicability is recomputed from facts in scope *now*, not trusted from when
    # the check row was created.
    facts, assets, services = in_scope_facts(connection, engagement_id)
    applicable: set[tuple[str, UUID | None, UUID | None]] = set()
    for planned in plan(loaded.catalog, facts):
        asset_id = assets.get(planned.asset) if planned.asset else None
        service_id = (
            services.get((planned.asset, planned.protocol, planned.port))
            if planned.asset and planned.protocol and planned.port is not None
            else None
        )
        applicable.add((planned.check_id, asset_id, service_id))

    checks = connection.execute(
        select(MethodologyCheck)
        .where(
            MethodologyCheck.engagement_id == engagement_id,
            MethodologyCheck.catalog_sha256 == loaded.sha256,
            MethodologyCheck.status == CheckStatus.PENDING,
        )
        .order_by(
            MethodologyCheck.check_id,
            MethodologyCheck.asset_id.nulls_first(),
            MethodologyCheck.service_id.nulls_first(),
            MethodologyCheck.id,
        )
    ).all()
    live = covered_hashes(connection, engagement_id, run_id)
    created: list[UUID] = []
    skipped = 0
    truncated = False
    for check in checks:
        if (check.check_id, check.asset_id, check.service_id) not in applicable:
            continue
        task_type = review_task_type(loaded.catalog.check(check.check_id))
        task_input = _task_input(check)
        digest = task_input_hash(task_type, task_input)
        if digest in live:
            skipped += 1
            continue
        if len(created) == limit:
            truncated = True
            break
        created.append(
            propose_task(
                connection,
                org_id=org_id,
                engagement_id=engagement_id,
                run_id=run_id,
                actor=actor,
                task_type=task_type,
                task_input=task_input,
                reason=f"methodology {check.check_id}",
            )
        )
        live.add(digest)
    record_event(
        connection,
        org_id=org_id,
        actor=actor,
        action="run.tasks_generated",
        object_type="run",
        object_id=run_id,
        reason=(
            f"{loaded.catalog.name} {loaded.catalog.version}: {len(created)} new, "
            f"{skipped} already planned{', truncated' if truncated else ''}"
        ),
    )
    return Generated(tuple(created), skipped, truncated)
