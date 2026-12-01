from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.engine import Engine

from apps.api.approvals import approvals_router
from apps.api.audit import audit_router
from apps.api.auth import PRIVATE_HEADERS, auth_router
from apps.api.correlation import CorrelationMiddleware
from apps.api.engagements import engagements_router
from apps.api.organizations import organizations_router
from apps.api.policy import policy_router
from apps.api.scopes import scopes_router
from packages.auth.oidc import OIDCClient, OIDCSettings
from packages.auth.store import AuthStore
from packages.database.connection import database_url
from packages.database.roles import restricted_engine


def create_app(
    oidc: OIDCClient | None = None,
    auth_store: AuthStore | None = None,
    tenant_engine: Engine | None = None,
) -> FastAPI:
    app = FastAPI(
        title="PN Sentinel",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(CorrelationMiddleware)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, __: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            {"detail": "invalid request", "code": "validation_error"},
            status_code=422,
            headers=PRIVATE_HEADERS,
        )

    @app.get("/health/live")
    def liveness() -> dict[str, str]:
        return {"status": "ok"}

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
                policy_router(auth_store, tenant_engine, oidc.settings.public_origin)
            )
            app.include_router(
                approvals_router(auth_store, tenant_engine, oidc.settings.public_origin)
            )
            app.include_router(
                engagements_router(
                    auth_store, tenant_engine, oidc.settings.public_origin
                )
            )
    return app


def configured_app() -> FastAPI:
    settings = OIDCSettings.from_environment()
    if settings is None:
        return create_app()

    auth_engine = restricted_engine(database_url("AUTH_DATABASE_URL"), "sentinel_auth")
    tenant_engine = restricted_engine(database_url(), "sentinel_runtime")
    return create_app(OIDCClient(settings), AuthStore(auth_engine), tenant_engine)


app = configured_app()
