"""Production configuration validation (M7-03).

`check_production(environ)` returns every problem with the configuration at once,
naming variables but never printing their values. With `PN_ENV=production` the API
refuses to start unless it is empty. Operators run `python -m apps.api.config` to
check a host before starting the service.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

# Values used by the development stack and the test suite, and common defaults.
KNOWN_WEAK = frozenset(
    {
        "synthetic-client",
        "synthetic-test-only",
        "pn_dev",
        "pn_test",
        "postgres",
        "password",
        "changeme",
        "change-me",
        "secret",
        "admin",
        "test",
        "example",
    }
)
MIN_SECRET_LENGTH = 24
SECRET_FILES = ("DATABASE_URL", "AUTH_DATABASE_URL", "OIDC_CLIENT_SECRET")
REQUIRED = (
    "OIDC_ISSUER",
    "OIDC_AUTHORIZATION_ENDPOINT",
    "OIDC_TOKEN_ENDPOINT",
    "OIDC_JWKS_URI",
    "OIDC_CLIENT_ID",
    "PUBLIC_BASE_URL",
    "ARTIFACT_ROOT",
    "PARSER_SPOOL",
)
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", "0.0.0.0")
TRACING = ("LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING", "LANGCHAIN_TRACING")


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None


def _weak(value: str) -> bool:
    return value.lower() in KNOWN_WEAK or len(value) < MIN_SECRET_LENGTH


def check_production(environ: Mapping[str, str]) -> list[str]:
    problems: list[str] = []
    for name in REQUIRED:
        if not environ.get(name):
            problems.append(f"{name} is required")
    # Secrets come from files (mounted secrets), never from plain variables.
    secrets: dict[str, str] = {}
    for name in SECRET_FILES:
        if name in environ:
            problems.append(f"{name} must be given as {name}_FILE in production")
        path = environ.get(f"{name}_FILE")
        if not path:
            problems.append(f"{name}_FILE is required")
            continue
        value = _read(path)
        if not value:
            problems.append(f"{name}_FILE cannot be read or is empty")
            continue
        secrets[name] = value
    if "OIDC_CLIENT_SECRET" in secrets and _weak(secrets["OIDC_CLIENT_SECRET"]):
        problems.append("OIDC_CLIENT_SECRET is a known default or too short")
    for name in ("DATABASE_URL", "AUTH_DATABASE_URL"):
        if name not in secrets:
            continue
        try:
            url = make_url(secrets[name])
        except (ArgumentError, ValueError):
            problems.append(f"{name} is not a valid URL")
            continue
        if (url.username or "").lower() in KNOWN_WEAK:
            problems.append(f"{name} uses a development or default user name")
        if not url.password or _weak(url.password):
            problems.append(f"{name} has no password, a default one, or a short one")
    if environ.get("OIDC_CLIENT_ID", "").lower() in KNOWN_WEAK:
        problems.append("OIDC_CLIENT_ID is a development value")
    for name in ("PUBLIC_BASE_URL", "OIDC_ISSUER"):
        value = environ.get(name, "")
        if not value:
            continue
        parts = urlsplit(value)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https":
            problems.append(f"{name} must be https")
        if host in LOCAL_HOSTS or host.endswith(
            (".test", ".example", ".invalid", ".localhost")
        ):
            problems.append(f"{name} points at a local or reserved test host")
    for name in TRACING:
        if environ.get(name, "").strip().lower() not in ("", "0", "false", "no"):
            problems.append(f"{name} must be unset or false (no external tracing)")
    return problems


def require_valid(environ: Mapping[str, str] = os.environ) -> None:
    """Refuse to start in production with any problem; no-op outside production."""
    # The shipped image sets PN_ENV=production, so it fails closed unless a deployment
    # explicitly says development. Unset (a developer's shell, the tests) is development.
    mode = environ.get("PN_ENV", "development")
    if mode not in ("production", "development", "test"):
        raise RuntimeError("set PN_ENV to production, development or test")
    if mode != "production":
        return
    problems = check_production(environ)
    if problems:
        raise RuntimeError("production configuration refused: " + "; ".join(problems))


def main() -> int:
    problems = check_production(os.environ)
    for problem in problems:
        print(f"FAIL: {problem}")
    if not problems:
        print("PASS: production configuration")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
