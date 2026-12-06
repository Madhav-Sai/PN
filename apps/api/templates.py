"""Reusable finding templates (0079).

A template is wording only: title, category, summary and CWE. It is reused across
clients, so text with a secret (any redactor hit) or an IP address is refused, and
the refusal names the kind of problem, never the matched text. Applying a template
only fills the draft form in the browser; nothing here creates a finding.
"""

import ipaddress
import re
from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import delete, insert, select
from sqlalchemy.engine import Engine

from apps.api.access import organization_access
from apps.api.auth import PRIVATE_HEADERS
from apps.api.engagements import OrgHeader
from packages.auth.store import AuthStore
from packages.database.audit import record_event
from packages.database.models import FindingTemplate
from packages.domain.permissions import Permission
from packages.domain.redaction import redact_text

LIMIT = 500
# Candidate address tokens: checked with ipaddress, so compressed IPv6 (fe80::1) is
# caught and times or ratios (12:30:45, 1:2:3) are not.
ADDRESS_TOKEN = re.compile(r"[0-9A-Fa-f.:]*[.:][0-9A-Fa-f.:]*")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
ACCOUNT = re.compile(r"\b[A-Za-z0-9][A-Za-z0-9_-]{0,30}\\[A-Za-z0-9._$-]{1,64}")
HOST = re.compile(r"\b(?:[A-Za-z0-9-]{1,63}\.)+([A-Za-z]{2,24})\b")
# Public references a finding may cite (any subdomain of these).
REFERENCE_DOMAINS = frozenset(
    {
        "owasp.org",
        "mitre.org",
        "nist.gov",
        "cve.org",
        "cisa.gov",
        "first.org",
        "microsoft.com",
        "portswigger.net",
        "ietf.org",
        "rfc-editor.org",
        "w3.org",
        "mozilla.org",
        "cisecurity.org",
        "sans.org",
    }
)
# A two-label name counts as a host only with a common top-level or internal suffix,
# so file names such as config.php or web.xml are not refused.
HOST_SUFFIXES = frozenset(
    {
        "com",
        "net",
        "org",
        "io",
        "co",
        "uk",
        "in",
        "ae",
        "de",
        "fr",
        "au",
        "ca",
        "us",
        "eu",
        "info",
        "biz",
        "gov",
        "edu",
        "mil",
        "int",
        "local",
        "lan",
        "corp",
        "internal",
        "intranet",
        "home",
        "test",
        "example",
        "invalid",
        "localhost",
        "tech",
        "cloud",
        "app",
        "dev",
        "ai",
    }
)


class TemplateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    category: Annotated[str, StringConstraints(pattern=r"^[a-z_]{3,40}$")]
    summary: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
    ]
    cwe: Annotated[str, StringConstraints(pattern=r"^CWE-[0-9]{1,5}$")] | None = None


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    title: str
    category: str
    summary: str
    cwe: str | None
    created_at: datetime


def _has_address(text: str) -> bool:
    for token in ADDRESS_TOKEN.findall(text):
        candidate = token.rstrip(".:").lstrip(".")
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            # Zero-padded IPv4 (010.000.000.001) is still an address.
            parts = candidate.split(".")
            if len(parts) == 4 and all(p.isdigit() and int(p) < 256 for p in parts):
                return True
            continue
        return True
    return False


def _has_identifier(text: str) -> bool:
    if EMAIL.search(text) or ACCOUNT.search(text):
        return True
    for match in HOST.finditer(text):
        labels = match.group(0).lower().split(".")
        if ".".join(labels[-2:]) in REFERENCE_DOMAINS:
            continue  # A public reference, not a client system.
        if len(labels) >= 3 or labels[-1] in HOST_SUFFIXES:
            return True
    return False


def template_problem(body: TemplateBody) -> str | None:
    """Why this text cannot be a template, or None. Client names cannot be told
    from ordinary words, so the form asks people to leave them out."""
    text = f"{body.title}\n{body.summary}"
    result = redact_text(text)
    if result.text is None or result.hits:
        return "contains_secret"
    if _has_address(text):
        return "contains_address"
    if _has_identifier(text):
        return "contains_identifier"
    return None


def templates_router(store: AuthStore, engine: Engine, origin: str) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/finding-templates")
    def list_templates(
        request: Request, response: Response, org_id: OrgHeader
    ) -> list[TemplateOut]:
        response.headers.update(PRIVATE_HEADERS)
        with organization_access(
            request, store, engine, org_id, Permission.DRAFT_FINDING
        ) as (connection, _, _):
            rows = connection.execute(
                select(FindingTemplate)
                .order_by(FindingTemplate.title, FindingTemplate.id)
                .limit(LIMIT)
            ).all()
        return [TemplateOut.model_validate(row) for row in rows]

    @router.post("/v1/finding-templates", status_code=201)
    def save_template(
        request: Request, response: Response, body: TemplateBody, org_id: OrgHeader
    ) -> TemplateOut:
        response.headers.update(PRIVATE_HEADERS)
        problem = template_problem(body)
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.DRAFT_FINDING,
            csrf_origin=origin,
        ) as (connection, access, principal):
            if problem is not None:
                raise HTTPException(
                    422,
                    {"detail": "template refused", "code": problem},
                    headers=PRIVATE_HEADERS,
                )
            row = connection.execute(
                insert(FindingTemplate)
                .values(
                    id=uuid4(),
                    org_id=access.org_id,
                    title=body.title,
                    category=body.category,
                    summary=body.summary,
                    cwe=body.cwe,
                    created_by=principal.id,
                )
                .returning(FindingTemplate)
            ).one()
            record_event(
                connection,
                org_id=access.org_id,
                actor=principal.id,
                action="template.saved",
                object_type="finding_template",
                object_id=row.id,
            )
        return TemplateOut.model_validate(row)

    @router.delete("/v1/finding-templates/{template_id}", status_code=204)
    def delete_template(
        request: Request, template_id: UUID, org_id: OrgHeader
    ) -> Response:
        with organization_access(
            request,
            store,
            engine,
            org_id,
            Permission.DRAFT_FINDING,
            csrf_origin=origin,
        ) as (connection, access, principal):
            gone = connection.execute(
                delete(FindingTemplate)
                .where(FindingTemplate.id == template_id)
                .returning(FindingTemplate.id)
            ).first()
            if gone is None:
                raise HTTPException(
                    404, "template unavailable", headers=PRIVATE_HEADERS
                )
            record_event(
                connection,
                org_id=access.org_id,
                actor=principal.id,
                action="template.deleted",
                object_type="finding_template",
                object_id=template_id,
            )
        return Response(status_code=204, headers=PRIVATE_HEADERS)

    return router
