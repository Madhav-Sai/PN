from fastapi import FastAPI
from sqlalchemy import create_engine

from apps.api.auth import auth_router
from apps.api.organizations import organizations_router
from packages.auth.oidc import OIDCClient, OIDCSettings
from packages.auth.store import AuthStore
from packages.database.connection import database_url


def create_app(
    oidc: OIDCClient | None = None, auth_store: AuthStore | None = None
) -> FastAPI:
    app = FastAPI(
        title="PN Sentinel",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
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
        app.include_router(organizations_router(auth_store))
    return app


def configured_app() -> FastAPI:
    settings = OIDCSettings.from_environment()
    if settings is None:
        return create_app()

    engine = create_engine(database_url(), pool_pre_ping=True, hide_parameters=True)
    return create_app(OIDCClient(settings), AuthStore(engine))


app = configured_app()
