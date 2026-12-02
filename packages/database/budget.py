"""Atomic model budget reservations. Concurrent callers cannot jointly overspend.

Reservations are made by the definer function `sentinel.reserve_budget` (migration
0052), which takes the per-organization lock and checks the limit in the database;
the API role cannot insert reservation rows itself. A reservation that expired before
it was settled can only be released: its cost no longer counted as reserved, so
committing it could exceed the limit.
"""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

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
                    BudgetReservation.state == "committed",
                    BudgetReservation.created_at >= period,
                ),
                0,
            ).label("committed"),
            func.coalesce(
                func.sum(BudgetReservation.amount_inr).filter(
                    and_(
                        BudgetReservation.state == "reserved",
                        BudgetReservation.expires_at > func.clock_timestamp(),
                    )
                ),
                0,
            ).label("reserved"),
        ).where(BudgetReservation.org_id == org_id)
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
    """Reserve before any paid call. The database serializes and checks the limit."""
    if amount_inr <= 0:
        raise BudgetRefused("invalid_amount")
    try:
        with connection.begin_nested():
            created = connection.execute(
                text("SELECT sentinel.reserve_budget(:amount, :purpose, :eng, :life)"),
                {
                    "amount": amount_inr,
                    "purpose": purpose,
                    "eng": engagement_id,
                    "life": int(lifetime.total_seconds()),
                },
            ).scalar_one()
    except DBAPIError as error:
        for reason in (
            "budget_exhausted",
            "invalid_amount",
            "invalid_lifetime",
            "not_a_member",
        ):
            if reason in str(error.orig):
                raise BudgetRefused(reason) from None
        raise
    return UUID(str(created))


def settle(
    connection: Connection,
    *,
    reservation_id: UUID,
    actual_inr: Decimal | None,
) -> None:
    """Commit the actual cost (never above the reservation) or release it unused."""
    state = "released" if actual_inr is None else "committed"
    try:
        with connection.begin_nested():
            updated = connection.execute(
                update(BudgetReservation)
                .where(
                    BudgetReservation.id == reservation_id,
                    or_(BudgetReservation.state == "reserved"),
                )
                .values(state=state, actual_inr=actual_inr)
            ).rowcount
    except DBAPIError as error:
        if is_expired(error):
            raise BudgetRefused("reservation_expired") from None
        raise
    if updated != 1:
        raise BudgetRefused("reservation_unavailable")


def is_expired(error: DBAPIError) -> bool:
    return "reservation_expired" in str(error.orig)
