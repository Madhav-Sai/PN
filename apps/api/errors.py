"""Shared mapping of database refusals to HTTP answers."""

from typing import Any

from fastapi import HTTPException

from apps.api.auth import PRIVATE_HEADERS


def refuse_locator(error: Exception) -> None:
    """Q-06: a cited observation's locator must be its recorded one."""
    if "evidence_locator_mismatch" in str(getattr(error, "orig", error)):
        raise HTTPException(
            422,
            {
                "detail": "the locator is not the observation's",
                "code": "locator_mismatch",
            },
            headers=PRIVATE_HEADERS,
        ) from None


def refuse_revoked(error: Exception) -> None:
    """H-09: a citation of revoked evidence is refused by a database trigger. Say
    so plainly instead of the generic reference error."""
    refuse_locator(error)
    if "evidence_revoked" in str(getattr(error, "orig", error)):
        raise HTTPException(
            409,
            {"detail": "the evidence was revoked", "code": "evidence_revoked"},
            headers=PRIVATE_HEADERS,
        ) from None


def require_in_tenant(connection: Any, kind: str, object_id: object) -> None:
    """Q-04: a list request names a parent of the caller's own organization, or it
    is refused as unavailable (never answered with an empty list)."""
    from sqlalchemy import func, select

    if not connection.scalar(select(func.sentinel.object_in_tenant(kind, object_id))):
        raise HTTPException(404, f"{kind} unavailable", headers=PRIVATE_HEADERS)
