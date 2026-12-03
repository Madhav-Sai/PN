"""OIDC authorization-code exchange for explicitly configured HTTPS endpoints."""

import base64
import hashlib
import hmac
import os
import ssl
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus, urlencode, urlsplit

import httpx2
import jwt


class OIDCError(Exception):
    """The identity provider response could not be accepted."""


def https_endpoint(value: str, name: str) -> str:
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError(f"invalid HTTPS URL for {name}") from None
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or "?" in value
        or "#" in value
        or "\\" in value
        or not value.isascii()
        or any(ord(character) <= 32 or ord(character) == 127 for character in value)
        or port == 0
    ):
        raise ValueError(f"invalid HTTPS URL for {name}")
    return value


@dataclass(frozen=True)
class OIDCSettings:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    client_id: str
    client_secret: str = field(repr=False)
    public_origin: str
    # A private CA to trust for the provider (an internal identity provider); the
    # system trust store is used otherwise. Never taken from proxy or TLS env vars.
    ca_file: str | None = None

    def __post_init__(self) -> None:
        for name in (
            "issuer",
            "authorization_endpoint",
            "token_endpoint",
            "jwks_uri",
            "public_origin",
        ):
            https_endpoint(getattr(self, name), name)
        if urlsplit(self.public_origin).path:
            raise ValueError("PUBLIC_BASE_URL must be an HTTPS origin")
        if not self.client_id or not self.client_secret:
            raise ValueError("OIDC client credentials are required")
        if len(self.issuer) > 512:
            raise ValueError("OIDC issuer exceeds the identifier limit")

    @classmethod
    def from_environment(cls) -> "OIDCSettings | None":
        issuer = os.environ.get("OIDC_ISSUER")
        if issuer is None:
            return None

        def required(name: str) -> str:
            value = os.environ.get(name)
            if not value:
                raise RuntimeError(f"set {name} to configure OIDC")
            return value

        secret_path = os.environ.get("OIDC_CLIENT_SECRET_FILE")
        if secret_path is not None:
            if "OIDC_CLIENT_SECRET" in os.environ:
                raise RuntimeError("configure one OIDC client secret source")
            try:
                secret = Path(secret_path).read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError):
                raise RuntimeError("cannot read OIDC_CLIENT_SECRET_FILE") from None
        else:
            secret = required("OIDC_CLIENT_SECRET")

        return cls(
            issuer=issuer,
            authorization_endpoint=required("OIDC_AUTHORIZATION_ENDPOINT"),
            token_endpoint=required("OIDC_TOKEN_ENDPOINT"),
            jwks_uri=required("OIDC_JWKS_URI"),
            client_id=required("OIDC_CLIENT_ID"),
            client_secret=secret,
            public_origin=required("PUBLIC_BASE_URL").removesuffix("/"),
            ca_file=os.environ.get("OIDC_CA_FILE") or None,
        )

    @property
    def redirect_uri(self) -> str:
        return self.public_origin + "/v1/auth/callback"


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


class OIDCClient:
    def __init__(
        self, settings: OIDCSettings, transport: httpx2.BaseTransport | None = None
    ) -> None:
        self.settings = settings
        self.transport = transport

    def authorization_url(self, state: str, nonce: str, verifier: str) -> str:
        settings = self.settings
        return (
            settings.authorization_endpoint
            + "?"
            + urlencode(
                {
                    "client_id": settings.client_id,
                    "redirect_uri": settings.redirect_uri,
                    "response_type": "code",
                    "scope": "openid",
                    "state": state,
                    "nonce": nonce,
                    "code_challenge": pkce_challenge(verifier),
                    "code_challenge_method": "S256",
                }
            )
        )

    def exchange(self, code: str, nonce: str, verifier: str) -> str:
        settings = self.settings
        try:
            with httpx2.Client(
                transport=self.transport,
                timeout=5.0,
                follow_redirects=False,
                trust_env=False,
                verify=ssl.create_default_context(cafile=settings.ca_file)
                if settings.ca_file
                else True,
            ) as client:
                response = client.post(
                    settings.token_endpoint,
                    auth=(
                        quote_plus(settings.client_id),
                        quote_plus(settings.client_secret),
                    ),
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": settings.redirect_uri,
                        "code_verifier": verifier,
                    },
                    headers={"Accept": "application/json"},
                )
                response.raise_for_status()
                token = response.json()["id_token"]
                if not isinstance(token, str) or len(token) > 16384:
                    raise OIDCError("invalid ID token")

                kid = jwt.get_unverified_header(token).get("kid")
                if not isinstance(kid, str) or not kid:
                    raise OIDCError("missing signing key identifier")

                jwks = client.get(
                    settings.jwks_uri, headers={"Accept": "application/json"}
                )
                jwks.raise_for_status()
                candidates = [
                    key
                    for key in jwks.json()["keys"]
                    if key.get("kid") == kid
                    and key.get("kty") == "RSA"
                    and key.get("use", "sig") == "sig"
                    and key.get("alg", "RS256") == "RS256"
                ]
                if len(candidates) != 1:
                    raise OIDCError("ambiguous or unknown signing key")
                key = jwt.PyJWK.from_dict(candidates[0], algorithm="RS256")
                claims = jwt.decode(
                    token,
                    key,
                    algorithms=["RS256"],
                    issuer=settings.issuer,
                    audience=settings.client_id,
                    options={
                        "require": ["iss", "sub", "aud", "exp", "iat", "nonce"],
                        "enforce_minimum_key_length": True,
                    },
                )
        except (
            httpx2.HTTPError,
            jwt.PyJWTError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ):
            raise OIDCError("identity provider response rejected") from None

        actual_nonce = claims["nonce"]
        if not isinstance(actual_nonce, str) or not hmac.compare_digest(
            actual_nonce.encode(), nonce.encode()
        ):
            raise OIDCError("invalid ID token nonce")
        audience = claims["aud"]
        if "azp" in claims or isinstance(audience, list) and len(audience) > 1:
            if claims.get("azp") != settings.client_id:
                raise OIDCError("invalid authorized party")
        subject = claims["sub"]
        if (
            not isinstance(subject, str)
            or not subject.strip()
            or not subject.isascii()
            or not subject.isprintable()
            or len(subject) > 255
        ):
            raise OIDCError("invalid OIDC subject")
        return subject
