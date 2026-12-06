import logging
import os
from collections.abc import Callable, Mapping
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from apps.api.ai import ai_router
from apps.api.approvals import approvals_router
from apps.api.artifacts import artifacts_router
from apps.api.audit import audit_router
from apps.api.auth import PRIVATE_HEADERS, auth_router
from apps.api.checks import checks_router
from apps.api.config import require_valid
from apps.api.correlation import CorrelationMiddleware
from apps.api.dashboard import dashboard_router
from apps.api.engagements import engagements_router
from apps.api.findings import findings_router
from apps.api.inbox import inbox_router
from apps.api.inventory import inventory_router
from apps.api.organizations import organizations_router
from apps.api.policy import policy_router
from apps.api.reports import reports_router
from apps.api.request_log import RequestLogMiddleware
from apps.api.retention import retention_router
from apps.api.retests import retests_router
from apps.api.runs import engagement_runs_router, runs_router
from apps.api.scopes import scopes_router
from apps.api.search import search_router
from apps.api.templates import templates_router
from packages.ai.contracts import Provider
from packages.ai.ollama import Health, OllamaProvider, OllamaSettings, check_health
from packages.ai.router import ModelRouter
from packages.auth.oidc import OIDCClient, OIDCSettings
from packages.auth.store import AuthStore
from packages.database.connection import database_url
from packages.database.imports import ParseRunner
from packages.database.roles import restricted_engine
from packages.domain.advisories import Advisory, load_advisories
from packages.domain.methodology import load_catalog
from packages.integrations.remote_reports import RemoteReports
from packages.observability.logs import configure_logging
from packages.storage.objects import (
    ObjectStore,
    StorageFull,
    artifact_store_from_environment,
)
from packages.storage.parse_jobs import spool_runner

log = logging.getLogger("pn.api")
RETRYABLE_SQLSTATES = frozenset({"40001", "40P01"})
DEFAULT_MAX_ARTIFACT_BYTES = 50 * 1024 * 1024


def create_app(
    oidc: OIDCClient | None = None,
    auth_store: AuthStore | None = None,
    tenant_engine: Engine | None = None,
    artifact_store: ObjectStore | None = None,
    max_artifact_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
    parse_runner: ParseRunner | None = None,
    advisories: Mapping[str, Advisory] | None = None,
    local_model: OllamaSettings | None = None,
    model_probe: Callable[[OllamaSettings], Health] = check_health,
    model_provider: Provider | None = None,
    export_remote: RemoteReports | None = None,
) -> FastAPI:
    app = FastAPI(
        title="PN Sentinel",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    # Added first, so it runs inside the correlation middleware and logs its ID.
    app.add_middleware(RequestLogMiddleware)
    app.add_middleware(CorrelationMiddleware)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, __: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"detail": "invalid request", "code": "validation_error"},
            status_code=422,
            headers=PRIVATE_HEADERS,
        )

    @app.exception_handler(OperationalError)
    @app.exception_handler(InterfaceError)
    @app.exception_handler(PoolTimeout)
    async def database_unavailable(_: Request, error: Exception) -> JSONResponse:
        """H-01: the database is the source of truth. Without it nothing is decided
        (fail closed); say so plainly instead of a bare 500. A serialization failure
        handled by an endpoint never reaches here."""
        state = getattr(getattr(error, "orig", None), "sqlstate", None)
        if state in RETRYABLE_SQLSTATES:
            # Serialization failure or deadlock: the database is fine, try again.
            log.info("database.conflict", extra={"sqlstate": state})
            return JSONResponse(
                {"detail": "concurrent change; try again", "code": "retry"},
                status_code=409,
                headers={**PRIVATE_HEADERS, "Retry-After": "1"},
            )
        log.warning("database.unavailable", extra={"error_type": type(error).__name__})
        return JSONResponse(
            {"detail": "database unavailable", "code": "database_unavailable"},
            status_code=503,
            headers={**PRIVATE_HEADERS, "Retry-After": "5"},
        )

    @app.exception_handler(StorageFull)
    async def storage_full(_: Request, error: StorageFull) -> JSONResponse:
        """H-07: the disk is at the pause threshold or full. Nothing was stored;
        committed evidence is untouched. Uploads and imports resume once space is
        freed (the monitor's disk alerts fire before this)."""
        log.warning("storage.full", extra={"reason": error.reason})
        return JSONResponse(
            {"detail": "evidence storage is full", "code": "storage_full"},
            status_code=507,
            headers=PRIVATE_HEADERS,
        )

    @app.get("/health/live")
    def liveness() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    def readiness() -> JSONResponse:
        """Ready only when the database answers (no data is read)."""
        engines = [
            e
            for e in (tenant_engine, auth_store.engine if auth_store else None)
            if e is not None
        ]
        try:
            for engine in engines:
                with engine.connect() as connection:
                    connection.execute(text("SELECT 1"))
        except (OperationalError, InterfaceError, PoolTimeout):
            return JSONResponse(
                {"status": "unavailable", "database": "unreachable"}, status_code=503
            )
        return JSONResponse({"status": "ok", "database": "ok" if engines else "none"})

    if (oidc is None) != (auth_store is None):
        raise ValueError(
            "OIDC client and authentication store must be configured together"
        )
    if oidc is not None and auth_store is not None:
        app.include_router(auth_router(oidc, auth_store))
        if tenant_engine is not None:
            app.include_router(organizations_router(auth_store, tenant_engine))
            app.include_router(
                scopes_router(auth_store, tenant_engine, oidc.settings.public_origin)
            )
            app.include_router(audit_router(auth_store, tenant_engine))
            app.include_router(
                runs_router(auth_store, tenant_engine, oidc.settings.public_origin)
            )
            app.include_router(engagement_runs_router(auth_store, tenant_engine))
            app.include_router(
                inventory_router(auth_store, tenant_engine, oidc.settings.public_origin)
            )
            app.include_router(
                findings_router(
                    auth_store, tenant_engine, oidc.settings.public_origin, advisories
                )
            )
            catalog = load_catalog()
            app.include_router(
                checks_router(
                    auth_store, tenant_engine, oidc.settings.public_origin, catalog
                )
            )
            # Local only: the router has no cloud slot. Without a model, rule-only.
            provider = model_provider or (
                OllamaProvider(local_model) if local_model is not None else None
            )
            app.include_router(
                reports_router(
                    auth_store,
                    tenant_engine,
                    oidc.settings.public_origin,
                    catalog,
                    ModelRouter(provider),
                    export_remote=export_remote,
                )
            )
            if artifact_store is not None:
                app.include_router(
                    artifacts_router(
                        auth_store,
                        tenant_engine,
                        oidc.settings.public_origin,
                        artifact_store,
                        max_artifact_bytes,
                        parse_runner,
                    )
                )
            app.include_router(
                policy_router(auth_store, tenant_engine, oidc.settings.public_origin)
            )
            app.include_router(
                approvals_router(auth_store, tenant_engine, oidc.settings.public_origin)
            )
            app.include_router(
                retests_router(auth_store, tenant_engine, oidc.settings.public_origin)
            )
            app.include_router(
                ai_router(auth_store, tenant_engine, local_model, model_probe)
            )
            app.include_router(
                engagements_router(
                    auth_store, tenant_engine, oidc.settings.public_origin
                )
            )
            app.include_router(
                retention_router(auth_store, tenant_engine, oidc.settings.public_origin)
            )
            app.include_router(search_router(auth_store, tenant_engine))
            app.include_router(dashboard_router(auth_store, tenant_engine))
            app.include_router(inbox_router(auth_store, tenant_engine))
            app.include_router(
                templates_router(auth_store, tenant_engine, oidc.settings.public_origin)
            )
    return app


def configured_app() -> FastAPI:
    configure_logging(os.environ.get("LOG_LEVEL", "INFO").upper())
    require_valid()
    settings = OIDCSettings.from_environment()
    if settings is None:
        return create_app()

    auth_engine = restricted_engine(database_url("AUTH_DATABASE_URL"), "sentinel_auth")
    tenant_engine = restricted_engine(database_url(), "sentinel_runtime")
    limit = os.environ.get("MAX_ARTIFACT_BYTES", str(DEFAULT_MAX_ARTIFACT_BYTES))
    if not limit.isdigit() or int(limit) < 1:
        raise RuntimeError("MAX_ARTIFACT_BYTES must be a positive integer")
    return create_app(
        OIDCClient(settings),
        AuthStore(auth_engine),
        tenant_engine,
        artifact_store_from_environment() if os.environ.get("ARTIFACT_ROOT") else None,
        int(limit),
        spool_runner(Path(os.environ["PARSER_SPOOL"]), timeout=120.0)
        if os.environ.get("PARSER_SPOOL")
        else None,
        load_advisories(Path(os.environ["ADVISORY_CATALOG"]))
        if os.environ.get("ADVISORY_CATALOG")
        else None,
        local_model_from_environment(),
    )


def local_model_from_environment() -> OllamaSettings | None:
    """A local model only: OllamaSettings refuses any endpoint that is not private."""
    base_url = os.environ.get("OLLAMA_BASE_URL")
    model = os.environ.get("OLLAMA_MODEL")
    if not base_url and not model:
        return None
    if not base_url or not model:
        raise RuntimeError("OLLAMA_BASE_URL and OLLAMA_MODEL must be set together")
    return OllamaSettings(base_url, model)


app = configured_app()
