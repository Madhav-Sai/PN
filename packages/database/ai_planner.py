"""Bounded AI planner: one model suggestion per call, gated by deterministic checks.

The server resolves the context (in-scope evidence of this tenant, the scope revision
in force), asks the model through the router (bounded repair, rule-only fallback),
then applies prerequisites, deduplication and a per-run cap before proposing a task.
A proposed task still has to pass policy (M5-08) before it can be queued.

Every model call is recorded against the run. Once a run has used
`MAX_RUN_MODEL_TOKENS`, planning refuses with `token_limit` without calling the model;
when the run already holds the database's task cap, it refuses with `job_limit`.
"""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from packages.ai.contracts import ModelRequest
from packages.ai.planning import (
    EngagementState,
    prerequisite_problems,
    safe_code,
    safe_reason,
    task_input,
)
from packages.ai.router import ModelRouter, Routed
from packages.ai.triage import EvidenceItem, TriageContext, TriageResult, triage
from packages.database.audit import Outcome, record_event
from packages.database.models import Finding, MethodologyCheck, ModelUsage, Task
from packages.database.planner import (
    covered_hashes,
    lock_planning,
    require_open_run,
    require_planner,
)
from packages.database.runs import TransitionRejected, propose_task, task_input_hash
from packages.database.scope_authorization import ScopeDenied, authorized_scope
from packages.database.suggestions import evidence_context
from packages.database.usage import record_usage
from packages.domain.identity import EngagementId, OrganizationId, UserId
from packages.domain.runs import TERMINAL_TASK_STATES

MAX_RUN_MODEL_TOKENS = 50_000
JOB_LIMIT = "run_job_limit"
RUN_NOT_OPEN = "run_not_open"


class PlanOutcome(StrEnum):
    PROPOSED = "proposed"
    DUPLICATE = "duplicate"
    REFUSED = "refused"
    REJECTED = "rejected"
    RULE_ONLY = "rule_only"


@dataclass(frozen=True)
class PlanResult:
    outcome: PlanOutcome
    task_id: UUID | None
    problems: tuple[str, ...]
    triage: TriageResult | None


def run_tokens(connection: Connection, run_id: UUID) -> int:
    return int(
        connection.scalar(
            select(
                func.coalesce(
                    func.sum(ModelUsage.input_tokens + ModelUsage.output_tokens), 0
                )
            ).where(ModelUsage.run_id == run_id)
        )
        or 0
    )


def is_job_limit(error: DBAPIError) -> bool:
    return JOB_LIMIT in str(error.orig)


def _state(
    connection: Connection,
    engagement_id: EngagementId,
    run_id: UUID,
    evidence_assets: dict[UUID, UUID],
) -> EngagementState:
    def count(query: object) -> int:
        return int(connection.scalar(query) or 0)  # type: ignore[call-overload]

    live = Task.state.not_in(TERMINAL_TASK_STATES)
    return EngagementState(
        evidence_assets=evidence_assets,
        open_findings=count(
            select(func.count()).where(
                Finding.engagement_id == engagement_id,
                Finding.status.in_(("candidate", "needs_evidence")),
            )
        ),
        methodology_checks=count(
            select(func.count()).where(MethodologyCheck.engagement_id == engagement_id)
        ),
        live_review_tasks=count(
            select(func.count()).where(
                Task.engagement_id == engagement_id,
                live,
                Task.task_type != "draft_report",
            )
        ),
        completed_tasks=count(
            select(func.count()).where(
                Task.engagement_id == engagement_id, Task.state == "completed"
            )
        ),
        model_tasks_in_run=count(
            select(func.count()).where(
                Task.run_id == run_id, Task.input["origin"].astext == "model"
            )
        ),
    )


def plan_with_model(
    connection: Connection,
    router: ModelRouter,
    *,
    org_id: OrganizationId,
    engagement_id: EngagementId,
    run_id: UUID,
    actor: UserId,
    observation_ids: list[UUID],
    max_tokens: int = MAX_RUN_MODEL_TOKENS,
) -> PlanResult:
    require_planner(connection, org_id, actor)
    require_open_run(connection, engagement_id, run_id)
    # One model planner per run at a time, so the budget check below cannot be passed
    # by two callers at once (overshoot is at most one call's repairs).
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"sentinel.run-tokens:{run_id}"},
    )
    if run_tokens(connection, run_id) >= max_tokens:
        for action in ("run.model_proposal", "run.limit_reached"):
            record_event(
                connection,
                org_id=org_id,
                actor=actor,
                action=action,
                object_type="run",
                object_id=run_id,
                outcome=Outcome.DENIED,
                reason="refused: token_limit"
                if action == "run.model_proposal"
                else "token_limit",
            )
        return PlanResult(PlanOutcome.REFUSED, None, ("token_limit",), None)
    # Unlocked here: holding the stop and scope locks across the model call would make
    # an emergency stop wait for the model. They are taken after it, and the scope is
    # re-checked then.
    scope = authorized_scope(connection, engagement_id)
    offered = evidence_context(connection, engagement_id, observation_ids)
    context = TriageContext(
        engagement_id=engagement_id,
        scope_revision=scope.revision,
        asset_ids=frozenset(item.asset_id for item in offered.evidence),
        evidence=tuple(
            EvidenceItem(item.id, item.label, item.excerpt) for item in offered.evidence
        ),
    )

    def account(request: ModelRequest, routed: Routed) -> None:
        record_usage(
            connection,
            org_id=org_id,
            actor=actor,
            request=request,
            routed=routed,
            engagement_id=engagement_id,
            run_id=run_id,
        )

    result = triage(router, context, on_call=account)

    def finish(
        outcome: PlanOutcome, problems: list[str], task: UUID | None = None
    ) -> PlanResult:
        record_event(
            connection,
            org_id=org_id,
            actor=actor,
            action="run.model_proposal",
            object_type="run",
            object_id=run_id,
            outcome=Outcome.SUCCESS
            if outcome in (PlanOutcome.PROPOSED, PlanOutcome.DUPLICATE)
            else Outcome.DENIED,
            # Problems can quote model-chosen field names: only code characters.
            reason=safe_code(
                f"{outcome.value}: {', '.join(problems) or result.reason}", 500
            ),
        )
        return PlanResult(outcome, task, tuple(problems), result)

    if result.proposal is None:
        outcome = (
            PlanOutcome.RULE_ONLY
            if result.outcome.value == "rule_only"
            else PlanOutcome.REJECTED
        )
        return finish(outcome, list(result.problems))
    proposal = result.proposal
    # Taken after the model call so a slow model does not hold other planners; the
    # cap and duplicate checks below then see every committed proposal.
    # Same lock order as the coordinator: stop and scope locks, then the planning lock.
    try:
        current = authorized_scope(connection, engagement_id, lock=True)
        lock_planning(connection, engagement_id)
        require_open_run(connection, engagement_id, run_id)
    except ScopeDenied as denied:
        return finish(PlanOutcome.REFUSED, [f"scope_denied:{denied.reason.value}"])
    except TransitionRejected as rejected:
        # The bare code (run_not_open, ...), as the database's own refusal reports it.
        return finish(PlanOutcome.REFUSED, [rejected.reason.split(":", 1)[0]])
    if current.revision != scope.revision:
        return finish(PlanOutcome.REFUSED, ["scope_changed"])
    state = _state(
        connection,
        engagement_id,
        run_id,
        {item.id: item.asset_id for item in offered.evidence},
    )
    if problems := prerequisite_problems(proposal, state):
        return finish(PlanOutcome.REFUSED, problems)
    task_type = proposal.task_type.value
    inputs = task_input(proposal)
    if task_input_hash(task_type, inputs) in covered_hashes(
        connection, engagement_id, run_id
    ):
        return finish(PlanOutcome.DUPLICATE, ["already_planned"])
    try:
        with connection.begin_nested():
            task = propose_task(
                connection,
                org_id=org_id,
                engagement_id=engagement_id,
                run_id=run_id,
                actor=actor,
                task_type=task_type,
                task_input=inputs,
                reason=safe_reason(proposal),
            )
    except DBAPIError as error:
        # Refused, not failed: the transaction commits, keeping the usage rows of the
        # model calls already made.
        if is_job_limit(error):
            return finish(PlanOutcome.REFUSED, ["job_limit"])
        if RUN_NOT_OPEN in str(error.orig):
            return finish(PlanOutcome.REFUSED, ["run_not_open"])
        raise
    return finish(PlanOutcome.PROPOSED, [], task)
