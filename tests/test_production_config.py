"""Production configuration validation (M7-03)."""

import ssl

import pytest

from apps.api.config import check_production, require_valid

STRONG = "Zr4" + "q9" * 14


def good(tmp_path):
    files = {
        "DATABASE_URL": f"postgresql+psycopg://sentinel_runtime:{STRONG}@db/pn",
        "AUTH_DATABASE_URL": f"postgresql+psycopg://sentinel_auth:{STRONG}x@db/pn",
        "OIDC_CLIENT_SECRET": STRONG + "y",
    }
    env = {
        "PN_ENV": "production",
        "OIDC_ISSUER": "https://id.acme-security.in",
        "OIDC_AUTHORIZATION_ENDPOINT": "https://id.acme-security.in/authorize",
        "OIDC_TOKEN_ENDPOINT": "https://id.acme-security.in/token",
        "OIDC_JWKS_URI": "https://id.acme-security.in/keys",
        "OIDC_CLIENT_ID": "pn-sentinel-prod",
        "PUBLIC_BASE_URL": "https://sentinel.acme-security.in",
        "ARTIFACT_ROOT": "/var/lib/pn/artifacts",
        "PARSER_SPOOL": "/spool",
    }
    for name, value in files.items():
        path = tmp_path / name
        path.write_text(value)
        env[f"{name}_FILE"] = str(path)
    return env


def test_a_complete_production_configuration_passes(tmp_path):
    env = good(tmp_path)
    assert check_production(env) == []
    require_valid(env)


@pytest.mark.parametrize(
    "change, problem",
    [
        (
            {"OIDC_CLIENT_ID": "synthetic-client"},
            "OIDC_CLIENT_ID is a development value",
        ),
        (
            {"PUBLIC_BASE_URL": "http://sentinel.acme-security.in"},
            "PUBLIC_BASE_URL must be https",
        ),
        ({"PUBLIC_BASE_URL": "https://localhost"}, "local or reserved test host"),
        ({"OIDC_ISSUER": "https://id.example.test"}, "local or reserved test host"),
        ({"LANGSMITH_TRACING": "true"}, "no external tracing"),
        ({"OIDC_CLIENT_SECRET": "x"}, "must be given as OIDC_CLIENT_SECRET_FILE"),
        ({"ARTIFACT_ROOT": ""}, "ARTIFACT_ROOT is required"),
    ],
)
def test_development_values_are_refused(tmp_path, change, problem):
    env = {**good(tmp_path), **change}
    assert any(problem in p for p in check_production(env)), check_production(env)
    with pytest.raises(RuntimeError, match="production configuration refused"):
        require_valid(env)


@pytest.mark.parametrize(
    "name, value, problem",
    [
        (
            "OIDC_CLIENT_SECRET",
            "synthetic-test-only",
            "OIDC_CLIENT_SECRET is a known default",
        ),
        ("OIDC_CLIENT_SECRET", "short-secret", "OIDC_CLIENT_SECRET is a known default"),
        (
            "DATABASE_URL",
            "postgresql+psycopg://pn_dev:x@db/pn",
            "development or default user",
        ),
        (
            "DATABASE_URL",
            "postgresql+psycopg://sentinel_runtime:changeme@db/pn",
            "default one",
        ),
        ("DATABASE_URL", "postgresql+psycopg://sentinel_runtime@db/pn", "no password"),
    ],
)
def test_default_and_weak_secrets_are_refused(tmp_path, name, value, problem):
    env = good(tmp_path)
    (tmp_path / name).write_text(value)
    problems = check_production(env)
    assert any(problem in p for p in problems), problems
    # A refusal names the variable, never the value.
    assert all(value not in p for p in problems)


def test_outside_production_nothing_is_required():
    require_valid({})
    require_valid({"PN_ENV": "development"})
    with pytest.raises(RuntimeError, match="PN_ENV"):
        require_valid({"PN_ENV": "staging"})


@pytest.mark.parametrize(
    "name", ["OIDC_TOKEN_ENDPOINT", "OIDC_JWKS_URI", "OIDC_AUTHORIZATION_ENDPOINT"]
)
@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "127.1",
        "2130706433",
        "localhost.",
        "idp.localhost",
        "[::1]",
        "169.254.169.254",
        "0x7f000001",
    ],
)
def test_every_identity_endpoint_refuses_local_hosts_in_any_spelling(
    tmp_path, name, host
):
    env = {**good(tmp_path), name: f"https://{host}/x"}
    assert f"{name} points at a local or reserved test host" in check_production(env)


@pytest.mark.parametrize(
    "host", ["10.20.0.5", "idp.corp.internal", "idp.corp.local", "sso.lan", "idp"]
)
def test_private_network_identity_providers_are_allowed(tmp_path, host):
    env = {**good(tmp_path), "OIDC_TOKEN_ENDPOINT": f"https://{host}/token"}
    assert check_production(env) == []


def test_the_identity_provider_ca_file_must_hold_certificates(tmp_path):
    bad = tmp_path / "ca.pem"
    bad.write_text("not a certificate")
    env = {**good(tmp_path), "OIDC_CA_FILE": str(bad)}
    assert "OIDC_CA_FILE cannot be read as PEM CA certificates" in check_production(env)
    missing = {**good(tmp_path), "OIDC_CA_FILE": str(tmp_path / "absent.pem")}
    assert check_production(missing)
    bundle = ssl.get_default_verify_paths().cafile
    if bundle:
        assert check_production({**good(tmp_path), "OIDC_CA_FILE": bundle}) == []


def test_langsmith_tracing_v2_is_refused(tmp_path):
    env = {**good(tmp_path), "LANGSMITH_TRACING_V2": "true"}
    assert any("LANGSMITH_TRACING_V2" in p for p in check_production(env))
