"""Atomic model budget reservations. Concurrent callers cannot jointly overspend."""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, func, insert, or_, select, text, update
from sqlalchemy.engine import Connection

from packages.database.models import BudgetReservation, OrgBudget
from packages.domain.identity import OrganizationId, UserId


class BudgetRefused(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class BudgetState:
    limit_inr: Decimal
    committed_inr: Decimal
    reserved_inr: Decimal

    @property
    def available_inr(self) -> Decimal:
        return max(Decimal(0), self.limit_inr - self.committed_inr - self.reserved_inr)


def budget_state(connection: Connection, org_id: OrganizationId) -> BudgetState:
    """Spend this calendar month (UTC): committed actuals plus live reservations."""
    limit = connection.scalar(
        select(OrgBudget.monthly_limit_inr).where(OrgBudget.org_id == org_id)
    )
    period = func.date_trunc("month", func.now())
    row = connection.execute(
        select(
            func.coalesce(
                func.sum(BudgetReservation.actual_inr).filter(
                    BudgetReservation.state == "committed"
                ),
                0,
            ).label("committed"),
            func.coalesce(
                func.sum(BudgetReservation.amount_inr).filter(
                    and_(
                        BudgetReservation.state == "reserved",
                        BudgetReservation.expires_at > func.now(),
                    )
                ),
                0,
            ).label("reserved"),
        ).where(
            BudgetReservation.org_id == org_id, BudgetReservation.created_at >= period
        )
    ).one()
    return BudgetState(
        Decimal(limit or 0), Decimal(row.committed), Decimal(row.reserved)
    )


def reserve(
    connection: Connection,
    *,
    org_id: OrganizationId,
    actor: UserId,
    amount_inr: Decimal,
    purpose: str,
    engagement_id: UUID | None = None,
    lifetime: timedelta = timedelta(minutes=10),
) -> UUID:
    """Reserve before any paid call. Serialized per organization by an advisory lock."""
    if amount_inr <= 0:
        raise BudgetRefused("invalid_amount")
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"sentinel.budget:{org_id}"},
    )
    state = budget_state(connection, org_id)
    if amount_inr > state.available_inr:
        raise BudgetRefused("budget_exhausted")
    return UUID(
        str(
            connection.execute(
                insert(BudgetReservation)
                .values(
                    org_id=org_id,
                    engagement_id=engagement_id,
                    amount_inr=amount_inr,
                    purpose=purpose,
                    created_by=actor,
                    expires_at=func.now() + lifetime,
                )
                .returning(BudgetReservation.id)
            ).scalar_one()
        )
    )


def settle(
    connection: Connection,
    *,
    reservation_id: UUID,
    actual_inr: Decimal | None,
) -> None:
    """Commit the actual cost (never above the reservation) or release it unused."""
    state = "released" if actual_inr is None else "committed"
    updated = connection.execute(
        update(BudgetReservation)
        .where(
            BudgetReservation.id == reservation_id,
            or_(BudgetReservation.state == "reserved"),
        )
        .values(state=state, actual_inr=actual_inr)
    ).rowcount
    if updated != 1:
        raise BudgetRefused("reservation_unavailable")
