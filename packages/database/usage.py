"""Record every routed model request, including rule-only fallbacks."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import insert
from sqlalchemy.engine import Connection

from packages.ai.contracts import ModelRequest
from packages.ai.router import Routed
from packages.database.models import ModelUsage
from packages.domain.identity import OrganizationId, UserId


def record_usage(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    request: ModelRequest,
    routed: Routed,
    engagement_id: UUID | None = None,
    reservation_id: UUID | None = None,
    run_id: UUID | None = None,
) -> UUID:
    # A discarded answer (cut off, timed out) still spent tokens: record them.
    usage = routed.usage or (routed.response.usage if routed.response else None)
    values: dict[str, object] = {
        "org_id": org_id,
        "engagement_id": engagement_id,
        "task": request.task.value,
        "prompt_version": request.prompt_version,
        "mode": routed.mode.value,
        "outcome": routed.reason[:32],
        "created_by": actor,
        "run_id": run_id,
    }
    if usage is None:
        # Rule-only: nothing ran remotely and nothing was spent.
        values.update(
            provider=routed.provider or "none",
            model="none",
            local=True,
            input_tokens=0,
            output_tokens=0,
            latency_ms=0,
            cost_inr=Decimal(0),
            cost_basis="none",
        )
    else:
        values.update(
            provider=usage.provider,
            model=usage.model,
            local=usage.local,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            latency_ms=usage.latency_ms,
            cost_inr=Decimal(str(usage.cost_inr)),
            cost_basis=usage.cost_basis,
            reservation_id=None if usage.local else reservation_id,
        )
    return UUID(
        str(
            connection.execute(
                insert(ModelUsage).values(**values).returning(ModelUsage.id)
            ).scalar_one()
        )
    )
