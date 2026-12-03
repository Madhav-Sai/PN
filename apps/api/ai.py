"""Model and budget status for an organization (M6-08). Read-only.

Cloud providers are disabled in this release: no cloud provider can be configured, so
the status says so as a fact of the deployment, not a setting. The local model is
operator configuration (OLLAMA_BASE_URL, OLLAMA_MODEL, private endpoints only), and
budget limits are operator configuration too; nothing here changes either.

Health is probed outside any database transaction and cached briefly, so a busy page
cannot hold a connection open on a slow model server or hammer it.
"""

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.ai.ollama import Health, OllamaSettings, check_health
from packages.auth.store import AuthStore
from packages.database.budget import budget_state
from packages.database.models import ModelUsage
from packages.domain.permissions import Permission

HEALTH_CACHE_SECONDS = 15.0
CLOUD_REASON = (
    "Cloud model providers are disabled in this release. None is configured, and "
    "enabling one needs owner approval, a data-transfer decision and a code change."
)


class CloudStatus(BaseModel):
    enabled: Literal[False] = False
    reason: str = CLOUD_REASON


class LocalStatus(BaseModel):
    provider: str
    model: str
    endpoint: str
    state: str  # ok, model_missing, unreachable, error
    detail: str
    latency_ms: int
    checked_at: datetime


class BudgetOut(BaseModel):
    month: str  # Calendar month in UTC, as the ledger counts it.
    limit_inr: Decimal
    committed_inr: Decimal
    reserved_inr: Decimal
    available_inr: Decimal


class UsageRow(BaseModel):
    provider: str
    model: str
    local: bool
    mode: str
    outcome: str
    requests: int
    input_tokens: int
    output_tokens: int
    cost_inr: Decimal
    cost_basis: Literal["none", "estimate", "actual"]


class AiStatus(BaseModel):
    # What model-assisted work would do now: use the local model, or run rule-only.
    mode: Literal["model", "rule_only"]
    mode_reason: str
    cloud: CloudStatus = CloudStatus()
    local: LocalStatus | None
    budget: BudgetOut
    usage: list[UsageRow]


class HealthCache:
    """One probe per interval, shared by every request."""

    def __init__(
        self,
        settings: OllamaSettings,
        probe: Callable[[OllamaSettings], Health],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self.probe = probe
        self.clock = clock
        self.lock = threading.Lock()
        self.value: tuple[float, Health, datetime] | None = None

    def get(self) -> tuple[Health, datetime]:
        with self.lock:
            now = self.clock()
            if self.value is None or now - self.value[0] >= HEALTH_CACHE_SECONDS:
                self.value = (now, self.probe(self.settings), datetime.now(UTC))
            return self.value[1], self.value[2]


def ai_router(
    store: AuthStore,
    engine: Engine,
    local: OllamaSettings | None = None,
    probe: Callable[[OllamaSettings], Health] = check_health,
) -> APIRouter:
    router = APIRouter()
    cache = HealthCache(local, probe) if local is not None else None

    @router.get("/v1/ai/status")
    def status(request: Request, response: Response, org_id: OrgHeader) -> AiStatus:
        response.headers.update(PRIVATE_HEADERS)
        # Authorize first, so an unauthorized caller cannot trigger a probe.
        with organization_access(
            request, store, engine, org_id, Permission.READ_AI_STATUS
        ):
            pass
        local_status = None
        if local is not None and cache is not None:
            health, checked = cache.get()
            local_status = LocalStatus(
                provider="ollama",
                model=local.model,
                endpoint=local.base_url,
                state=health.state,
                detail=health.detail,
                latency_ms=health.latency_ms,
                checked_at=checked,
            )
        with organization_access(
            request, store, engine, org_id, Permission.READ_AI_STATUS
        ) as (connection, access, _):
            budget = budget_state(connection, access.org_id)
            # The same period budget_state counts: this month by the database clock.
            period = func.date_trunc("month", func.now())
            month = connection.scalar(select(func.to_char(period, "YYYY-MM")))
            rows = connection.execute(
                select(
                    ModelUsage.provider,
                    ModelUsage.model,
                    ModelUsage.local,
                    ModelUsage.mode,
                    ModelUsage.outcome,
                    ModelUsage.cost_basis,
                    func.count().label("requests"),
                    func.coalesce(func.sum(ModelUsage.input_tokens), 0).label("input"),
                    func.coalesce(func.sum(ModelUsage.output_tokens), 0).label(
                        "output"
                    ),
                    func.coalesce(func.sum(ModelUsage.cost_inr), 0).label("cost"),
                )
                .where(
                    ModelUsage.org_id == access.org_id, ModelUsage.created_at >= period
                )
                .group_by(
                    ModelUsage.provider,
                    ModelUsage.model,
                    ModelUsage.local,
                    ModelUsage.mode,
                    ModelUsage.outcome,
                    ModelUsage.cost_basis,
                )
                .order_by(func.count().desc(), ModelUsage.provider, ModelUsage.model)
            ).all()
        mode: Literal["model", "rule_only"]
        if local_status is None:
            mode, reason = "rule_only", "No local model is configured."
        elif local_status.state != "ok":
            mode, reason = (
                "rule_only",
                f"The local model is not usable: {local_status.detail}.",
            )
        else:
            mode, reason = "model", "Model-assisted work uses the local model."
        return AiStatus(
            mode=mode,
            mode_reason=reason,
            local=local_status,
            budget=BudgetOut(
                month=str(month),
                limit_inr=budget.limit_inr,
                committed_inr=budget.committed_inr,
                reserved_inr=budget.reserved_inr,
                available_inr=budget.available_inr,
            ),
            usage=[
                UsageRow(
                    provider=row.provider,
                    model=row.model,
                    local=row.local,
                    mode=row.mode,
                    outcome=row.outcome,
                    requests=row.requests,
                    input_tokens=row.input,
                    output_tokens=row.output,
                    cost_inr=Decimal(row.cost),
                    cost_basis=row.cost_basis,
                )
                for row in rows
            ],
        )

    return router
