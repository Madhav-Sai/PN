"""Transactional login attempts and opaque session storage."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, insert, select
from sqlalchemy.engine import Engine

from packages.database.models import AuthSession, LoginAttempt, User
from packages.domain.identity import UserStatus, UserUUID

LOGIN_LIFETIME = timedelta(minutes=5)
SESSION_LIFETIME = timedelta(hours=8)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class Login:
    token: str
    state: str
    nonce: str
    verifier: str


@dataclass(frozen=True)
class Principal:
    id: UserUUID
    display_name: str
    csrf_hash: str


class AuthStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def begin_login(self) -> Login:
        login = Login(
            token=secrets.token_urlsafe(32),
            state=secrets.token_urlsafe(32),
            nonce=secrets.token_urlsafe(32),
            verifier=secrets.token_urlsafe(32),
        )
        now = datetime.now(UTC)
        with self.engine.begin() as connection:
            connection.execute(
                delete(LoginAttempt).where(LoginAttempt.expires_at <= now)
            )
            connection.execute(
                insert(LoginAttempt).values(
                    token_hash=digest(login.token),
                    state_hash=digest(login.state),
                    nonce=login.nonce,
                    verifier=login.verifier,
                    expires_at=now + LOGIN_LIFETIME,
                )
            )
        return login

    def consume_login(self, token: str, state: str) -> tuple[str, str] | None:
        with self.engine.begin() as connection:
            row = connection.execute(
                delete(LoginAttempt)
                .where(
                    LoginAttempt.token_hash == digest(token),
                    LoginAttempt.state_hash == digest(state),
                    LoginAttempt.expires_at > datetime.now(UTC),
                )
                .returning(LoginAttempt.nonce, LoginAttempt.verifier)
            ).one_or_none()
            return (row.nonce, row.verifier) if row is not None else None

    def create_session(self, issuer: str, subject: str) -> tuple[str, str] | None:
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        with self.engine.begin() as connection:
            user_id = connection.scalar(
                select(User.id).where(
                    User.oidc_issuer == issuer,
                    User.oidc_subject == subject,
                    User.status == UserStatus.ACTIVE,
                )
            )
            if user_id is None:
                return None

            connection.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
            connection.execute(
                insert(AuthSession).values(
                    token_hash=digest(token),
                    csrf_hash=digest(csrf),
                    user_id=user_id,
                    expires_at=now + SESSION_LIFETIME,
                )
            )
        return token, csrf

    def principal(self, token: str) -> Principal | None:
        with self.engine.connect() as connection:
            row = connection.execute(
                select(User.id, User.display_name, AuthSession.csrf_hash)
                .join(AuthSession, AuthSession.user_id == User.id)
                .where(
                    AuthSession.token_hash == digest(token),
                    AuthSession.expires_at > datetime.now(UTC),
                    User.status == UserStatus.ACTIVE,
                )
            ).one_or_none()
            return (
                Principal(row.id, row.display_name, row.csrf_hash)
                if row is not None
                else None
            )

    def end_session(self, token: str) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                delete(AuthSession).where(AuthSession.token_hash == digest(token))
            )
