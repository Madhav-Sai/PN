"""HTTP entry points for OIDC login and opaque session cookies."""

import hmac
import re

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from packages.auth.oidc import OIDCClient, OIDCError
from packages.auth.store import (
    LOGIN_LIFETIME,
    SESSION_LIFETIME,
    AuthStore,
    Principal,
    digest,
)

LOGIN_COOKIE = "__Host-pn-login"
SESSION_COOKIE = "__Host-pn-session"
CSRF_COOKIE = "__Host-pn-csrf"
OPAQUE = re.compile(r"[A-Za-z0-9_-]{43}")
PRIVATE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def cookie(value: str | None) -> str | None:
    return value if value is not None and OPAQUE.fullmatch(value) else None


def current_session(request: Request, store: AuthStore) -> tuple[str, Principal]:
    token = cookie(request.cookies.get(SESSION_COOKIE))
    principal = store.principal(token) if token is not None else None
    if token is None or principal is None:
        raise HTTPException(401, "authentication required", headers=PRIVATE_HEADERS)
    return token, principal


def require_csrf(request: Request, principal: Principal, origin: str) -> None:
    csrf = cookie(request.headers.get("X-CSRF-Token"))
    if (
        request.headers.get("Origin") != origin
        or csrf is None
        or not hmac.compare_digest(digest(csrf), principal.csrf_hash)
    ):
        raise HTTPException(403, "CSRF validation failed", headers=PRIVATE_HEADERS)


def auth_router(oidc: OIDCClient, store: AuthStore) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/auth/login")
    def login() -> RedirectResponse:
        attempt = store.begin_login()
        response = RedirectResponse(
            oidc.authorization_url(attempt.state, attempt.nonce, attempt.verifier),
            headers=PRIVATE_HEADERS,
        )
        response.set_cookie(
            LOGIN_COOKIE,
            attempt.token,
            max_age=int(LOGIN_LIFETIME.total_seconds()),
            secure=True,
            httponly=True,
            samesite="lax",
        )
        return response

    @router.get("/v1/auth/callback")
    def callback(request: Request) -> RedirectResponse:
        token = cookie(request.cookies.get(LOGIN_COOKIE))
        states = request.query_params.getlist("state")
        codes = request.query_params.getlist("code")
        issuers = request.query_params.getlist("iss")
        state = cookie(states[0]) if len(states) == 1 else None
        if (
            token is None
            or state is None
            or len(codes) != 1
            or not 1 <= len(codes[0]) <= 2048
            or issuers not in ([], [oidc.settings.issuer])
            or "error" in request.query_params
        ):
            raise HTTPException(400, "invalid login callback", headers=PRIVATE_HEADERS)

        attempt = store.consume_login(token, state)
        if attempt is None:
            raise HTTPException(
                400, "invalid or expired login", headers=PRIVATE_HEADERS
            )

        try:
            subject = oidc.exchange(codes[0], *attempt)
        except OIDCError:
            raise HTTPException(
                401, "identity provider response rejected", headers=PRIVATE_HEADERS
            ) from None

        session = store.create_session(oidc.settings.issuer, subject)
        if session is None:
            raise HTTPException(403, "account unavailable", headers=PRIVATE_HEADERS)

        # Rotate a previous session belonging to this browser after successful reauthentication.
        previous = cookie(request.cookies.get(SESSION_COOKIE))
        if previous is not None:
            store.end_session(previous)
        session_token, csrf_token = session
        response = RedirectResponse(
            oidc.settings.public_origin + "/", headers=PRIVATE_HEADERS
        )
        response.delete_cookie(LOGIN_COOKIE, secure=True, httponly=True)
        max_age = int(SESSION_LIFETIME.total_seconds())
        response.set_cookie(
            SESSION_COOKIE,
            session_token,
            max_age=max_age,
            secure=True,
            httponly=True,
            samesite="lax",
        )
        response.set_cookie(
            CSRF_COOKIE, csrf_token, max_age=max_age, secure=True, samesite="strict"
        )
        return response

    @router.get("/v1/me")
    def me(request: Request) -> JSONResponse:
        _, principal = current_session(request, store)
        return JSONResponse(
            {"id": str(principal.id), "display_name": principal.display_name},
            headers=PRIVATE_HEADERS,
        )

    @router.post("/v1/auth/logout", status_code=204)
    def logout(request: Request) -> Response:
        token, principal = current_session(request, store)
        require_csrf(request, principal, oidc.settings.public_origin)
        store.end_session(token)
        response = Response(status_code=204, headers=PRIVATE_HEADERS)
        response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True)
        response.delete_cookie(CSRF_COOKIE, secure=True, samesite="strict")
        return response

    return router
