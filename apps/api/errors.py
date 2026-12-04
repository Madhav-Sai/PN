"""Shared mapping of database refusals to HTTP answers."""

from fastapi import HTTPException

from apps.api.auth import PRIVATE_HEADERS


def refuse_revoked(error: Exception) -> None:
    """H-09: a citation of revoked evidence is refused by a database trigger. Say
    so plainly instead of the generic reference error."""
    if "evidence_revoked" in str(getattr(error, "orig", error)):
        raise HTTPException(
            409,
            {"detail": "the evidence was revoked", "code": "evidence_revoked"},
            headers=PRIVATE_HEADERS,
        ) from None
