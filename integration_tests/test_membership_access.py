import hashlib
import io
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import create_engine, delete, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import (
    DBAPIError,
    IntegrityError,
    OperationalError,
    ProgrammingError,
)

import packages.agent.coordinator as coordinator_module
from apps.api.auth import SESSION_COOKIE
from apps.api.main import create_app
from apps.parser.sandbox import Limits, run_parser
from packages.agent.coordinator import CallerRefused, TracingEnabled, coordinate
from packages.ai.contracts import (
    FinishReason,
    Message,
    ModelRequest,
    ModelResponse,
    ModelTask,
    Role,
    Usage,
)
from packages.ai.mock import MockProvider
from packages.ai.router import Mode, ModelRouter, Routed
from packages.ai.suggestions import Outcome as SuggestionOutcome
from packages.ai.suggestions import suggest
from packages.auth.oidc import OIDCClient, OIDCSettings
from packages.auth.store import AuthStore
from packages.database import leases
from packages.database.ai_planner import PlanOutcome, plan_with_model
from packages.database.approvals import (
    ApprovalConflict,
    ApprovalRejected,
    ApprovalRejection,
    consume_approval,
    decide_approval,
    get_approval,
    request_approval,
)
from packages.database.artifacts import (
    ArtifactUnavailable,
    EngagementNotWritable,
    find_orphans,
    read_artifact,
    store_artifact,
)
from packages.database.audit import record_event, verify_chain
from packages.database.budget import BudgetRefused, budget_state, reserve, settle
from packages.database.connection import database_url
from packages.database.controls import global_stop_active, set_global_stop
from packages.database.controls import main as controls_main
from packages.database.downloads import create_grant
from packages.database.embeddings import (
    MigrationRefused,
    activate,
    active_version,
    backfill,
    maintain_coverage,
    register,
)
from packages.database.findings import link_advisory
from packages.database.inventory import (
    acknowledge_quarantine,
    effective_scope_status,
    service_labels,
)
from packages.database.knowledge import ingest_curated
from packages.database.models import (
    AdvisoryMatch,
    Approval,
    Artifact,
    ArtifactDerivative,
    Asset,
    AssetAlias,
    AuditEvent,
    BudgetReservation,
    DeletionRequest,
    DownloadGrant,
    EmbeddingVersion,
    Engagement,
    EvidenceLink,
    Finding,
    FindingBusinessContext,
    FindingInstance,
    FindingRevision,
    FindingValidation,
    GlobalControl,
    GlobalControlEvent,
    ImportAttempt,
    JobOutbox,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeEmbedding,
    LifecycleEvent,
    Membership,
    MethodologyCheck,
    ModelUsage,
    Organization,
    OrgBudget,
    Relationship,
    ReportNarrative,
    ReportRelease,
    ReportSnapshot,
    Retest,
    RetestEvidence,
    Run,
    RunTransitionRule,
    ScopeRevision,
    Service,
    Task,
    TaskLease,
    TaskPolicyDecision,
    TaskResult,
    TaskTransitionRule,
    User,
    Worker,
)
from packages.database.models import Observation as ObservationRow
from packages.database.outbox import claim_jobs
from packages.database.planner import generate_review_tasks
from packages.database.report_snapshots import canonical
from packages.database.retries import MAX_ATTEMPTS, retry_failed
from packages.database.retrieval import (
    MOCK_MODEL_VERSION,
    mock_embedding,
    retrieve,
    store_embedding,
)
from packages.database.roles import restricted_engine
from packages.database.runs import (
    TransitionRejected,
    create_run,
    move_run,
    move_task,
    propose_task,
)
from packages.database.scope_authorization import ScopeDenied, authorized_scope
from packages.database.suggestions import evidence_context, record_suggestion
from packages.database.task_policy import (
    check_task_policy,
    requeue_task,
    resume_after_approval,
)
from packages.database.tenant import OrganizationUnavailable, tenant_transaction
from packages.database.usage import record_usage
from packages.domain.advisories import Basis, load_advisories
from packages.domain.coverage import Coverage
from packages.domain.cvss import CALCULATOR
from packages.domain.identity import (
    ApprovalStatus,
    ArtifactSource,
    ArtifactState,
    MembershipRole,
    OrganizationStatus,
)
from packages.domain.knowledge import ManifestError, load_manifest
from packages.domain.methodology import load_catalog, review_task_type
from packages.domain.policy import (
    Action,
    PolicyRequest,
    Reason,
    ScopeContext,
    evaluate,
)
from packages.domain.report_export import (
    coverage_csv,
    remediation_csv,
    render_markdown,
)
from packages.domain.runs import (
    RUN_TRANSITIONS,
    TASK_TRANSITIONS,
    RunState,
    TaskState,
)
from packages.domain.scope import Classification
from packages.storage.objects import IntegrityFailure, LocalObjectStore, ObjectTooLarge
from packages.storage.parse_jobs import ParseJobError
from packages.worker import runner as worker_runner
from packages.worker.runner import Processed

ORIGIN = "https://sentinel.example.test"
ISSUER = "https://identity.example.test"


def role_engine(admin, group, username):
    password = secrets.token_urlsafe(32)
    with (
        admin.begin() as connection,
        connection.connection.driver_connection.cursor() as cursor,
    ):
        cursor.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} IN ROLE {}").format(
                sql.Identifier(username), sql.Literal(password), sql.Identifier(group)
            )
        )
    return restricted_engine(admin.url.set(username=username, password=password), group)


@pytest.fixture(scope="module")
def organizations():
    url = database_url()
    assert url.database == "pn_test"
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    admin = create_engine(url, hide_parameters=True)
    runtime = role_engine(admin, "sentinel_runtime", "pn_test_api")
    auth = role_engine(admin, "sentinel_auth", "pn_test_identity")
    try:
        with admin.begin() as connection:
            org, unrelated = [
                connection.scalar(
                    insert(Organization).values(name=name).returning(Organization.id)
                )
                for name in ["Synthetic organization", "Unrelated organization"]
            ]
            people = {}
            for role in MembershipRole:
                member = connection.scalar(
                    insert(User)
                    .values(
                        oidc_issuer=ISSUER,
                        oidc_subject=role.value,
                        display_name=f"{role.value} user",
                    )
                    .returning(User.id)
                )
                people[role.value] = member
                connection.execute(
                    insert(Membership).values(org_id=org, user_id=member, role=role)
                )
            foreign = connection.scalar(
                insert(User)
                .values(
                    oidc_issuer=ISSUER,
                    oidc_subject="foreign-owner",
                    display_name="Foreign owner",
                )
                .returning(User.id)
            )
            connection.execute(
                insert(Membership).values(
                    org_id=unrelated, user_id=foreign, role=MembershipRole.OWNER
                )
            )
        yield SimpleNamespace(
            admin=admin,
            runtime=runtime,
            auth=auth,
            store=AuthStore(auth),
            org=org,
            unrelated=unrelated,
            people=people,
            foreign=foreign,
        )
    finally:
        auth.dispose()
        runtime.dispose()
        admin.dispose()
        command.downgrade(config, "base")


@pytest.fixture
def client(organizations):
    settings = OIDCSettings(
        issuer=ISSUER,
        authorization_endpoint=ISSUER + "/authorize",
        token_endpoint=ISSUER + "/token",
        jwks_uri=ISSUER + "/keys",
        client_id="synthetic-client",
        client_secret="synthetic-test-only",
        public_origin=ORIGIN,
    )
    app = create_app(OIDCClient(settings), organizations.store, organizations.runtime)
    with TestClient(app, base_url=ORIGIN) as client:
        yield client


@pytest.mark.parametrize(
    ("role", "details", "roster"),
    [
        ("owner", 200, 200),
        ("lead", 200, 403),
        ("analyst", 200, 403),
        ("reviewer", 200, 403),
        ("client", 403, 403),
    ],
)
def test_role_limits_on_real_routes(client, organizations, role, details, roster):
    token, _ = organizations.store.create_session(ISSUER, role)
    client.cookies.set(SESSION_COOKIE, token, domain="sentinel.example.test", path="/")

    path = f"/v1/organizations/{organizations.org}"
    details_response = client.get(path)
    roster_response = client.get(path + "/members")
    assert details_response.status_code == details
    assert roster_response.status_code == roster
    if details == 200:
        assert details_response.json()["role"] == role
    if roster == 200:
        assert {member["role"] for member in roster_response.json()} == set(
            MembershipRole
        )
        first = client.get(path + "/members", params={"limit": 1}).json()[0]
        rest = client.get(path + "/members", params={"after": first["id"]}).json()
        assert len(rest) == 4
        assert first["id"] not in {member["id"] for member in rest}

    outside = f"/v1/organizations/{organizations.unrelated}"
    assert client.get(outside).status_code == 404
    assert client.get(outside + "/members").status_code == 404


def test_anonymous_unknown_and_disabled_organizations(client, organizations):
    path = f"/v1/organizations/{organizations.org}"
    assert client.get(path).status_code == 401

    token, _ = organizations.store.create_session(ISSUER, "owner")
    client.cookies.set(SESSION_COOKIE, token, domain="sentinel.example.test", path="/")
    assert client.get(f"/v1/organizations/{uuid4()}").status_code == 404
    assert client.get("/v1/organizations/not-a-uuid").status_code == 422

    with organizations.admin.begin() as connection:
        disabled = connection.scalar(
            insert(Organization)
            .values(name="Disabled organization", status=OrganizationStatus.DISABLED)
            .returning(Organization.id)
        )
        connection.execute(
            insert(Membership).values(
                org_id=disabled,
                user_id=organizations.people["owner"],
                role=MembershipRole.OWNER,
            )
        )
    assert client.get(f"/v1/organizations/{disabled}").status_code == 404


def test_my_organizations_lists_active_memberships_with_permissions(
    client, organizations
):
    assert client.get("/v1/organizations").status_code == 401
    with organizations.admin.begin() as connection:
        second, disabled = (
            connection.scalar(
                insert(Organization)
                .values(name=name, status=status)
                .returning(Organization.id)
            )
            for name, status in (
                ("Second shell org", OrganizationStatus.ACTIVE),
                ("Disabled shell org", OrganizationStatus.DISABLED),
            )
        )
        for org in (second, disabled):
            connection.execute(
                insert(Membership).values(
                    org_id=org,
                    user_id=organizations.people["lead"],
                    role=MembershipRole.ANALYST,
                )
            )
    token, _ = organizations.store.create_session(ISSUER, "lead")
    client.cookies.set(SESSION_COOKIE, token, domain="sentinel.example.test", path="/")
    response = client.get("/v1/organizations")
    assert response.status_code == 200
    assert "no-store" in response.headers["cache-control"]
    listed = {row["id"]: row for row in response.json()}
    assert set(listed) == {str(organizations.org), str(second)}
    assert listed[str(second)]["role"] == "analyst"
    assert listed[str(second)]["permissions"] == ["read_organization"]
    lead = listed[str(organizations.org)]
    assert lead["role"] == "lead" and "read_runs" in lead["permissions"]
    assert lead["permissions"] == sorted(lead["permissions"])
    # Listing confers nothing: each organization is still authorized per request.
    assert client.get(f"/v1/organizations/{second}/members").status_code == 403
    # Row security itself, not only the query's own filter: with just the user set,
    # an unfiltered read returns the caller's memberships and no one else's, though
    # other people belong to the same organization.
    with organizations.runtime.begin() as connection:
        connection.execute(
            text("SELECT set_config('sentinel.user_id', :actor, true)"),
            {"actor": str(organizations.people["lead"])},
        )
        users = set(connection.scalars(select(Membership.user_id)))
        orgs = set(connection.scalars(select(Membership.org_id)))
    assert users == {organizations.people["lead"]}
    assert orgs == {organizations.org, second, disabled}
    with organizations.admin.begin() as connection:
        others = connection.scalar(
            select(func.count())
            .select_from(Membership)
            .where(
                Membership.org_id == organizations.org,
                Membership.user_id != organizations.people["lead"],
            )
        )
    assert others > 0


def test_runtime_isolates_both_tenants_and_clears_pooled_context(organizations):
    runtime = organizations.runtime
    actor = organizations.people["owner"]
    with pytest.raises(OrganizationUnavailable):
        with tenant_transaction(runtime, actor, organizations.unrelated):
            pytest.fail("cross-tenant transaction accepted")

    with tenant_transaction(runtime, actor, organizations.org) as (connection, _):
        assert connection.scalar(text("SELECT current_user")) == "pn_test_api"
        assert connection.scalars(select(Organization.id)).all() == [organizations.org]
        assert set(connection.scalars(select(User.id))) == set(
            organizations.people.values()
        )
        assert set(connection.scalars(select(Membership.org_id))) == {organizations.org}
        with pytest.raises(ProgrammingError) as denied, connection.begin_nested():
            connection.execute(
                update(Organization)
                .where(Organization.id == organizations.unrelated)
                .values(name="Unauthorized")
            )
        assert denied.value.orig.sqlstate == "42501"
        connection.execute(
            text("SELECT set_config('sentinel.org_id', :org, true)"),
            {"org": str(organizations.unrelated)},
        )
        assert connection.scalars(select(Organization.id)).all() == []
        assert connection.scalars(select(Membership.org_id)).all() == []

    with runtime.connect() as connection:
        assert connection.scalars(select(Organization.id)).all() == []
        assert connection.scalars(select(User.id)).all() == []

    with tenant_transaction(
        runtime, organizations.foreign, organizations.unrelated
    ) as (connection, _):
        assert connection.scalars(select(Organization.id)).all() == [
            organizations.unrelated
        ]
        assert connection.scalars(select(User.id)).all() == [organizations.foreign]


def test_engagement_list_distinguishes_scope_drafts_from_scope_in_force(
    client, organizations
):
    headers = draft_session(client, organizations, "lead")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    made = {}
    for key in ("none", "draft", "active", "redraft", "stopped"):
        made[key], revise = engagement_with_scope(
            client, headers, f"list-{key}", SCOPE_TARGETS
        )
        if key == "none":
            continue
        first = revise(1)
        if key == "draft":
            continue
        assert decide(client, headers, first, "approval").status_code == 200
        if key == "redraft":
            revise(2)
        if key == "stopped":
            stopped = client.post(
                f"/v1/engagements/{made[key]}/stop",
                json={"reason": "Client asked to pause"},
                headers=headers,
            )
            assert stopped.status_code == 200, stopped.text
    listed = client.get("/v1/engagements", params={"limit": 100}, headers=plain)
    assert listed.status_code == 200, listed.text
    assert "no-store" in listed.headers["cache-control"]
    rows = {row["id"]: row for row in listed.json()}
    scope = {key: rows[str(made[key])]["scope"] for key in made}
    assert scope["none"] == {
        "latest_revision": None,
        "latest_status": None,
        "in_force_revision": None,
        "in_force_until": None,
    }
    assert (scope["draft"]["latest_status"], scope["draft"]["in_force_revision"]) == (
        "draft",
        None,
    )
    assert scope["active"]["in_force_revision"] == 1
    assert scope["active"]["in_force_until"] is not None
    # A newer draft does not replace the approval in force.
    assert (scope["redraft"]["latest_revision"], scope["redraft"]["latest_status"]) == (
        2,
        "draft",
    )
    assert scope["redraft"]["in_force_revision"] == 1
    assert scope["stopped"]["in_force_revision"] is None

    # The detail carries the server's own verdict (authorized_scope), so a page never
    # shows an approved-but-stopped, expired or future revision as in force.
    def verdict(engagement):
        body = client.get(f"/v1/engagements/{engagement}", headers=plain).json()
        return (body["in_force"] or {}).get("revision"), body["not_in_force_reason"]

    assert verdict(made["active"]) == (1, None)
    assert verdict(made["draft"]) == (None, "scope_unapproved")
    assert verdict(made["stopped"]) == (None, "engagement_stopped")
    stopped_history = client.get(
        f"/v1/engagements/{made['stopped']}/scope-revisions", headers=plain
    ).json()
    assert stopped_history[0]["status"] == "approved"  # Still approved, not in force.
    future_route, future_revise = scoped_engagement(
        client,
        headers,
        "list-future",
        starts=datetime.now(UTC) + timedelta(days=2),
        expires=datetime.now(UTC) + timedelta(days=3),
    )
    future = future_route.rsplit("/", 1)[1]
    assert (
        decide(client, headers, future_revise(1).json(), "approval").status_code == 200
    )
    assert verdict(future) == (None, "scope_not_yet_valid")
    try:
        with organizations.admin.begin() as connection:
            set_global_stop(
                connection, stopped=True, operator="synthetic-operator", reason="Drill"
            )
        assert verdict(made["active"]) == (None, "global_stop")
        during = client.get("/v1/engagements", params={"limit": 100}, headers=plain)
        row = {r["id"]: r for r in during.json()}[str(made["active"])]
        assert row["scope"]["in_force_revision"] is None
    finally:
        with organizations.admin.begin() as connection:
            set_global_stop(
                connection, stopped=False, operator="synthetic-operator", reason="Done"
            )
    assert verdict(made["active"]) == (1, None)
    order = [row["id"] for row in listed.json()]
    assert order.index(str(made["stopped"])) < order.index(str(made["none"]))
    # Paging: everything strictly older than the given creation time.
    cutoff = rows[str(made["draft"])]["created_at"]
    older = client.get(
        "/v1/engagements", params={"before": cutoff, "limit": 100}, headers=plain
    ).json()
    assert str(made["none"]) in {row["id"] for row in older}
    assert str(made["draft"]) not in {row["id"] for row in older}

    history = client.get(
        f"/v1/engagements/{made['redraft']}/scope-revisions", headers=plain
    )
    assert [(r["revision"], r["status"]) for r in history.json()] == [
        (2, "draft"),
        (1, "approved"),
    ]

    with other_session(client, organizations, "reviewer") as reviewer:
        assert client.get("/v1/engagements", headers=reviewer).status_code == 403
    foreign_lead(organizations)
    token, _ = organizations.store.create_session(ISSUER, "foreign-lead")
    previous = client.cookies.get(SESSION_COOKIE)
    client.cookies.set(SESSION_COOKIE, token, domain="sentinel.example.test", path="/")
    try:
        foreign = {"X-Organization-ID": str(organizations.unrelated)}
        theirs = client.get("/v1/engagements", headers=foreign).json()
        assert not {str(v) for v in made.values()} & {row["id"] for row in theirs}
        assert (
            client.get(
                f"/v1/engagements/{made['active']}/scope-revisions", headers=foreign
            ).status_code
            == 404
        )
    finally:
        client.cookies.set(
            SESSION_COOKIE, previous, domain="sentinel.example.test", path="/"
        )


def test_role_pools_reject_privileged_and_wrong_logins(organizations):
    unsafe = restricted_engine(organizations.admin.url, "sentinel_runtime")
    wrong = restricted_engine(organizations.auth.url, "sentinel_runtime")
    try:
        for engine in (unsafe, wrong):
            with pytest.raises(RuntimeError, match="unsafe PostgreSQL connection role"):
                with engine.connect():
                    pytest.fail("unsafe database role accepted")
    finally:
        unsafe.dispose()
        wrong.dispose()

    with (
        organizations.auth.connect() as connection,
        pytest.raises(ProgrammingError) as denied,
    ):
        connection.execute(select(Organization.id))
    assert denied.value.orig.sqlstate == "42501"


def draft_session(client, organizations, role):
    token, csrf = organizations.store.create_session(ISSUER, role)
    client.cookies.set(SESSION_COOKIE, token, domain="sentinel.example.test", path="/")
    return {
        "X-Organization-ID": str(organizations.org),
        "Idempotency-Key": "synthetic-draft",
        "Origin": ORIGIN,
        "X-CSRF-Token": csrf,
    }


def test_draft_is_inert_and_create_is_idempotent(client, organizations):
    headers = draft_session(client, organizations, "lead")
    draft_input = {"name": "Synthetic network review"}
    created = client.post("/v1/engagements", json=draft_input, headers=headers)
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["status"] == "draft"
    assert draft["version"] == 1
    assert draft["assessment_type"] == "network"
    route = created.headers["location"]
    detail = client.get(route, headers=headers).json()
    assert detail == {
        **draft,
        "in_force": None,
        "not_in_force_reason": "scope_unapproved",
    }

    repeated = client.post("/v1/engagements", json=draft_input, headers=headers)
    assert repeated.status_code == 201
    assert repeated.json() == draft
    conflict = client.post(
        "/v1/engagements", json={"name": "Different draft"}, headers=headers
    )
    assert conflict.status_code == 409
    # No endpoint starts a run (the runs route is read-only: 405, not created).
    assert client.post(route + "/runs", headers=headers).status_code == 405

    with tenant_transaction(
        organizations.runtime, organizations.people["lead"], organizations.org
    ) as (connection, _):
        assert (
            len(
                connection.scalars(
                    select(Engagement.id).where(
                        Engagement.idempotency_key == "synthetic-draft"
                    )
                ).all()
            )
            == 1
        )
        # Status changes only through the guarded stop/resume transitions.
        with pytest.raises(IntegrityError) as denied, connection.begin_nested():
            connection.execute(update(Engagement).values(status="active"))
        assert denied.value.orig.sqlstate == "23514"
        with pytest.raises(IntegrityError) as skipped, connection.begin_nested():
            connection.execute(
                update(Engagement).values(
                    status="active", version=Engagement.version + 1
                )
            )
        assert skipped.value.orig.sqlstate == "23514"


def test_draft_rejects_role_csrf_tenant_and_status_input(client, organizations):
    draft_input = {"name": "Synthetic restricted draft"}
    analyst_headers = draft_session(client, organizations, "analyst")
    assert (
        client.post(
            "/v1/engagements", json=draft_input, headers=analyst_headers
        ).status_code
        == 403
    )

    lead_headers = draft_session(client, organizations, "lead")
    no_csrf = {
        name: value for name, value in lead_headers.items() if name != "X-CSRF-Token"
    }
    assert (
        client.post("/v1/engagements", json=draft_input, headers=no_csrf).status_code
        == 403
    )

    other_org = {**lead_headers, "X-Organization-ID": str(organizations.unrelated)}
    assert (
        client.post("/v1/engagements", json=draft_input, headers=other_org).status_code
        == 404
    )
    assert (
        client.post(
            "/v1/engagements",
            json={**draft_input, "status": "active"},
            headers=lead_headers,
        ).status_code
        == 422
    )


def test_scope_revisions_pin_rules_exclusions_expiry_and_approval_immutability(
    client, organizations
):
    headers = draft_session(client, organizations, "lead")
    created = client.post(
        "/v1/engagements",
        json={"name": "Synthetic scope parent"},
        headers={**headers, "Idempotency-Key": "scope-parent"},
    )
    assert created.status_code == 201
    route = created.headers["location"] + "/scope-revisions"
    scope_headers = {**headers, "Idempotency-Key": "synthetic-revision"}
    rules = {
        "authorization_reference": "SYNTHETIC-FIXTURE-ONLY",
        "emergency_contact": "Synthetic lead",
        "client_authorizer": "Synthetic client CISO",
        "authorization_signed_at": "2026-11-01T00:00:00Z",
        "starts_at": "2099-01-01T01:00:00+01:00",
        "expires_at": "2099-01-02T00:00:00Z",
        "targets": ["192.0.2.0/24", "Review.Example.Test."],
        "exclusions": ["192.0.2.10"],
        "allowed_activities": ["fixture_import", "local_analysis"],
        "retention_days": 14,
    }
    initial = client.post(route, json=rules, headers=scope_headers)
    assert initial.status_code == 201, initial.text
    first = initial.json()
    assert first["status"] == "draft"
    assert first["revision"] == 1
    assert first["rules"]["targets"] == ["192.0.2.0/24", "review.example.test"]
    assert first["rules"]["exclusions"] == ["192.0.2.10"]
    assert first["rules"]["starts_at"] == "2099-01-01T00:00:00Z"
    assert first["rules"]["expires_at"] == rules["expires_at"]
    assert client.get(initial.headers["location"], headers=headers).json() == first

    equivalent = {**rules, "targets": list(reversed(rules["targets"]))}
    assert client.post(route, json=equivalent, headers=scope_headers).json() == first
    updated = {**rules, "exclusions": ["192.0.2.11"]}
    assert client.post(route, json=updated, headers=scope_headers).status_code == 409
    wrong_org = {**scope_headers, "X-Organization-ID": str(organizations.unrelated)}
    assert client.post(route, json=rules, headers=wrong_org).status_code == 404

    def next_revision(index):
        return client.post(
            route,
            json=updated,
            headers={**scope_headers, "Idempotency-Key": f"parallel-{index}"},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        revisions = list(pool.map(next_revision, (1, 2)))
    assert [response.status_code for response in revisions] == [201, 201]
    assert {response.json()["revision"] for response in revisions} == {2, 3}
    assert {response.json()["rules_hash"] for response in revisions} != {
        first["rules_hash"]
    }

    invalid = {
        **rules,
        "targets": ["https://user:synthetic-private-value@review.example.test/"],
    }
    error = client.post(route, json=invalid, headers=scope_headers)
    assert error.status_code == 422
    assert "synthetic-private-value" not in error.text

    scope_id = UUID(first["id"])
    with organizations.admin.begin() as connection:
        # Seed an approved state to verify the database guard before the approval API exists.
        connection.execute(
            update(ScopeRevision)
            .where(ScopeRevision.id == scope_id)
            .values(
                status="approved",
                approved_by=organizations.people["lead"],
                approved_at=datetime.now(UTC),
            )
        )
        with pytest.raises(IntegrityError) as edit, connection.begin_nested():
            connection.execute(
                update(ScopeRevision)
                .where(ScopeRevision.id == scope_id)
                .values(rules={**first["rules"], "exclusions": []})
            )
        assert edit.value.orig.sqlstate == "23514"
        with pytest.raises(IntegrityError) as removal, connection.begin_nested():
            connection.execute(
                delete(ScopeRevision).where(ScopeRevision.id == scope_id)
            )
        assert removal.value.orig.sqlstate == "23514"


def iso(moment):
    return moment.isoformat().replace("+00:00", "Z")


def scoped_engagement(client, headers, key, *, starts=None, expires=None):
    now = datetime.now(UTC)
    engagement = client.post(
        "/v1/engagements",
        json={"name": f"Synthetic {key}"},
        headers={**headers, "Idempotency-Key": f"engagement-{key}"},
    )
    assert engagement.status_code == 201, engagement.text
    route = engagement.headers["location"]
    return route, lambda index, **window: client.post(
        route + "/scope-revisions",
        json={
            "authorization_reference": "SYNTHETIC-FIXTURE-ONLY",
            "emergency_contact": "Synthetic lead",
            "client_authorizer": "Synthetic client CISO",
            "authorization_signed_at": "2026-11-01T00:00:00Z",
            "starts_at": iso(window.get("starts", starts or now - timedelta(hours=1))),
            "expires_at": iso(
                window.get("expires", expires or now + timedelta(days=1))
            ),
            "targets": [f"192.0.2.{index}"],
            "allowed_activities": ["fixture_import"],
            "retention_days": 14,
        },
        headers={**headers, "Idempotency-Key": f"{key}-revision-{index}"},
    )


def decide(client, headers, revision, action):
    return client.post(
        f"/v1/scope-revisions/{revision['id']}/{action}", headers=headers
    )


def denial(client, headers, route):
    response = client.get(route + "/authorization", headers=headers)
    assert response.status_code == 403, response.text
    return response.json()["detail"]["code"]


def test_lead_approval_supersession_and_revocation_deny_without_fallback(
    client, organizations
):
    headers = draft_session(client, organizations, "lead")
    route, revise = scoped_engagement(client, headers, "lifecycle")
    first = revise(1).json()
    assert denial(client, headers, route) == "scope_unapproved"

    approved = decide(client, headers, first, "approval")
    assert approved.status_code == 200, approved.text
    approved = approved.json()
    assert approved["status"] == "approved"
    assert approved["approved_by"] == str(organizations.people["lead"])
    assert decide(client, headers, first, "approval").json() == approved
    authorized = client.get(route + "/authorization", headers=headers)
    assert authorized.status_code == 200
    assert authorized.json()["scope_revision_id"] == first["id"]
    assert authorized.json()["rules_hash"] == first["rules_hash"]

    # A new draft does not displace the approved scope until it is approved itself.
    second = revise(2).json()
    assert (
        client.get(route + "/authorization", headers=headers).json()[
            "scope_revision_id"
        ]
        == first["id"]
    )
    assert decide(client, headers, second, "approval").json()["status"] == "approved"
    superseded = client.get(f"/v1/scope-revisions/{first['id']}", headers=headers)
    assert superseded.json()["status"] == "revoked"
    assert superseded.json()["revoked_by"] == str(organizations.people["lead"])
    assert decide(client, headers, first, "approval").status_code == 409
    assert (
        client.get(route + "/authorization", headers=headers).json()[
            "scope_revision_id"
        ]
        == second["id"]
    )

    revoked = decide(client, headers, second, "revocation")
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"
    assert decide(client, headers, second, "revocation").json() == revoked.json()
    assert denial(client, headers, route) == "scope_revoked"

    third = revise(3).json()
    assert decide(client, headers, third, "revocation").status_code == 409
    assert denial(client, headers, route) == "scope_revoked"


def test_stale_future_expired_and_stopped_scopes_are_denied(client, organizations):
    headers = draft_session(client, organizations, "lead")
    now = datetime.now(UTC)

    route, revise = scoped_engagement(client, headers, "stale")
    older, newer = revise(1).json(), revise(2).json()
    assert decide(client, headers, older, "approval").status_code == 409
    assert denial(client, headers, route) == "scope_unapproved"
    assert decide(client, headers, newer, "approval").status_code == 200

    route, revise = scoped_engagement(client, headers, "future")
    future = revise(1, starts=now + timedelta(days=1), expires=now + timedelta(days=2))
    assert decide(client, headers, future.json(), "approval").status_code == 200
    assert denial(client, headers, route) == "scope_not_yet_valid"

    route, revise = scoped_engagement(client, headers, "past")
    past = revise(1, starts=now - timedelta(days=2), expires=now - timedelta(days=1))
    assert decide(client, headers, past.json(), "approval").status_code == 409
    assert denial(client, headers, route) == "scope_unapproved"

    route, revise = scoped_engagement(client, headers, "expiring")
    expiring = revise(1, expires=datetime.now(UTC) + timedelta(seconds=2))
    assert decide(client, headers, expiring.json(), "approval").status_code == 200
    assert client.get(route + "/authorization", headers=headers).status_code == 200
    time.sleep(2.5)
    assert denial(client, headers, route) == "scope_expired"

    route, revise = scoped_engagement(client, headers, "stopped")
    active = revise(1).json()
    assert decide(client, headers, active, "approval").status_code == 200
    pending = revise(2).json()
    stopped = client.post(
        route + "/stop", json={"reason": "Synthetic stop"}, headers=headers
    )
    assert stopped.status_code == 200, stopped.text
    assert denial(client, headers, route) == "engagement_stopped"
    assert decide(client, headers, pending, "approval").status_code == 409


def test_scope_decisions_reject_role_csrf_tenant_and_other_leads(client, organizations):
    headers = draft_session(client, organizations, "lead")
    route, revise = scoped_engagement(client, headers, "guarded")
    revision = revise(1).json()

    analyst = draft_session(client, organizations, "analyst")
    assert decide(client, analyst, revision, "approval").status_code == 403
    assert client.get(route + "/authorization", headers=analyst).status_code == 403

    headers = draft_session(client, organizations, "lead")
    no_csrf = {k: v for k, v in headers.items() if k != "X-CSRF-Token"}
    assert decide(client, no_csrf, revision, "approval").status_code == 403
    wrong_origin = {**headers, "Origin": "https://attacker.example.test"}
    assert decide(client, wrong_origin, revision, "approval").status_code == 403
    other_org = {**headers, "X-Organization-ID": str(organizations.unrelated)}
    assert decide(client, other_org, revision, "approval").status_code == 404

    with organizations.admin.begin() as connection:
        second_lead = connection.scalar(
            insert(User)
            .values(
                oidc_issuer=ISSUER,
                oidc_subject="second-lead",
                display_name="Second lead",
            )
            .returning(User.id)
        )
        connection.execute(
            insert(Membership).values(
                org_id=organizations.org, user_id=second_lead, role=MembershipRole.LEAD
            )
        )
    stranger = draft_session(client, organizations, "second-lead")
    assert decide(client, stranger, revision, "approval").status_code == 404
    assert client.get(route + "/authorization", headers=stranger).status_code == 404

    headers = draft_session(client, organizations, "lead")
    assert denial(client, headers, route) == "scope_unapproved"


def test_runtime_role_cannot_forge_backdate_or_revive_scope_decisions(
    client, organizations
):
    headers = draft_session(client, organizations, "lead")
    _, revise = scoped_engagement(client, headers, "forgery")
    revision = revise(1).json()
    scope_id = UUID(revision["id"])
    lead = organizations.people["lead"]

    with tenant_transaction(organizations.runtime, lead, organizations.org) as (
        connection,
        _,
    ):
        with pytest.raises(ProgrammingError) as forged, connection.begin_nested():
            connection.execute(
                update(ScopeRevision)
                .where(ScopeRevision.id == scope_id)
                .values(
                    status="approved",
                    approved_by=organizations.people["owner"],
                    approved_at=datetime.now(UTC),
                )
            )
        assert forged.value.orig.sqlstate == "42501"
        with pytest.raises(ProgrammingError) as edited, connection.begin_nested():
            connection.execute(
                update(ScopeRevision)
                .where(ScopeRevision.id == scope_id)
                .values(rules={})
            )
        assert edited.value.orig.sqlstate == "42501"

        backdated = datetime(2000, 1, 1, tzinfo=UTC)
        connection.execute(
            update(ScopeRevision)
            .where(ScopeRevision.id == scope_id)
            .values(status="approved", approved_by=lead, approved_at=backdated)
        )
        approved_at = connection.scalar(
            select(ScopeRevision.approved_at).where(ScopeRevision.id == scope_id)
        )
        assert approved_at > backdated
        with pytest.raises(IntegrityError) as moved, connection.begin_nested():
            connection.execute(
                update(ScopeRevision)
                .where(ScopeRevision.id == scope_id)
                .values(approved_at=backdated)
            )
        assert moved.value.orig.sqlstate == "23514"

        connection.execute(
            update(ScopeRevision)
            .where(ScopeRevision.id == scope_id)
            .values(status="revoked", revoked_by=lead, revoked_at=backdated)
        )
        with pytest.raises(IntegrityError) as revived, connection.begin_nested():
            connection.execute(
                update(ScopeRevision)
                .where(ScopeRevision.id == scope_id)
                .values(status="approved", revoked_by=None, revoked_at=None)
            )
        assert revived.value.orig.sqlstate == "23514"
        with pytest.raises(ProgrammingError) as removed, connection.begin_nested():
            connection.execute(
                delete(ScopeRevision).where(ScopeRevision.id == scope_id)
            )
        assert removed.value.orig.sqlstate == "42501"


def approved_scope(client, organizations, key):
    headers = draft_session(client, organizations, "lead")
    route, revise = scoped_engagement(client, headers, key)
    revision = revise(1).json()
    assert decide(client, headers, revision, "approval").status_code == 200
    return UUID(route.rsplit("/", 1)[1]), revise, headers


def as_member(organizations, role):
    return tenant_transaction(
        organizations.runtime, organizations.people[role], organizations.org
    )


EXPORT = {"report_snapshot": "synthetic-snapshot-1", "destination": "sysreptor"}


def request_export(organizations, engagement, key, lifetime=timedelta(hours=1)):
    with as_member(organizations, "lead") as (connection, _):
        return request_approval(
            connection,
            org_id=organizations.org,
            requester=organizations.people["lead"],
            scope=authorized_scope(connection, engagement),
            action=Action.EXPORT_REPORT,
            inputs=EXPORT,
            summary="Export synthetic report snapshot 1",
            lifetime=lifetime,
            idempotency_key=key,
        )


def consume_export(organizations, engagement, approval_id, inputs=EXPORT, **kwargs):
    role = kwargs.pop("role", "lead")
    action = kwargs.pop("action", Action.EXPORT_REPORT)
    with as_member(organizations, "lead") as (connection, _):
        scope = authorized_scope(connection, engagement)
    with as_member(organizations, role) as (connection, _):
        return consume_approval(
            connection,
            approval_id=approval_id,
            actor=organizations.people[role],
            action=action,
            inputs=inputs,
            scope=scope,
        )


def rejection(organizations, engagement, approval_id, **kwargs):
    with pytest.raises(ApprovalRejected) as rejected:
        consume_export(organizations, engagement, approval_id, **kwargs)
    return rejected.value.reason.value


def decide_approval_route(client, organizations, role, approval_id, decision="grant"):
    previous = client.cookies.get(SESSION_COOKIE)
    headers = draft_session(client, organizations, role)
    try:
        return client.post(
            f"/v1/approvals/{approval_id}/decision",
            json={"decision": decision, "reason": "Synthetic review reason"},
            headers=headers,
        )
    finally:
        if previous is not None:
            client.cookies.set(
                SESSION_COOKIE, previous, domain="sentinel.example.test", path="/"
            )


def test_approval_is_bound_one_time_and_rejects_changed_input(client, organizations):
    engagement, _, _ = approved_scope(client, organizations, "approval-bound")
    pending = request_export(organizations, engagement, "export-1")
    assert pending.status is ApprovalStatus.PENDING
    assert request_export(organizations, engagement, "export-1") == pending
    assert len(pending.input_hash) == 64

    assert rejection(organizations, engagement, pending.id) == "approval_not_granted"
    own = decide_approval_route(client, organizations, "lead", pending.id)
    assert own.status_code == 403
    analyst = decide_approval_route(client, organizations, "analyst", pending.id)
    assert analyst.status_code == 403

    granted = decide_approval_route(client, organizations, "reviewer", pending.id)
    assert granted.status_code == 200, granted.text
    assert granted.json()["status"] == "granted"
    assert granted.json()["decided_by"] == str(organizations.people["reviewer"])
    assert granted.json()["reason"] == "Synthetic review reason"
    again = decide_approval_route(client, organizations, "reviewer", pending.id)
    assert again.status_code == 409

    changed = {**EXPORT, "destination": "attacker-controlled"}
    assert (
        rejection(organizations, engagement, pending.id, inputs=changed)
        == "approval_input_changed"
    )
    assert (
        rejection(organizations, engagement, pending.id, action=Action.DRAFT_REPORT)
        == "approval_action_changed"
    )
    assert (
        rejection(organizations, engagement, pending.id, role="reviewer")
        == "approval_wrong_requester"
    )
    reordered = dict(reversed(list(EXPORT.items())))
    used = consume_export(organizations, engagement, pending.id, inputs=reordered)
    assert used.status is ApprovalStatus.CONSUMED
    assert used.consumed_at is not None
    assert rejection(organizations, engagement, pending.id) == "approval_already_used"
    assert rejection(organizations, engagement, uuid4()) == "approval_unavailable"


def test_rejected_stale_and_expired_approvals_cannot_be_used(client, organizations):
    engagement, revise, headers = approved_scope(
        client, organizations, "approval-stale"
    )

    rejected = request_export(organizations, engagement, "rejected")
    response = decide_approval_route(
        client, organizations, "reviewer", rejected.id, "reject"
    )
    assert response.json()["status"] == "rejected"
    assert rejection(organizations, engagement, rejected.id) == "approval_not_granted"

    stale = request_export(organizations, engagement, "stale")
    assert (
        decide_approval_route(client, organizations, "reviewer", stale.id).status_code
        == 200
    )
    newer = revise(2).json()
    assert decide(client, headers, newer, "approval").status_code == 200
    assert rejection(organizations, engagement, stale.id) == "approval_stale_scope"

    short = request_export(organizations, engagement, "short", timedelta(seconds=2))
    assert (
        decide_approval_route(client, organizations, "reviewer", short.id).status_code
        == 200
    )
    unanswered = request_export(
        organizations, engagement, "unanswered", timedelta(seconds=2)
    )
    time.sleep(2.5)
    assert rejection(organizations, engagement, short.id) == "approval_expired"
    late = decide_approval_route(client, organizations, "reviewer", unanswered.id)
    assert late.status_code == 409
    assert late.json()["detail"] == "approval has expired"

    with pytest.raises(ApprovalConflict):
        with as_member(organizations, "lead") as (connection, _):
            request_approval(
                connection,
                org_id=organizations.org,
                requester=organizations.people["lead"],
                scope=authorized_scope(connection, engagement),
                action=Action.EXPORT_REPORT,
                inputs={**EXPORT, "report_snapshot": "different"},
                summary="Export synthetic report snapshot 1",
                lifetime=timedelta(hours=1),
                idempotency_key="short",
            )


def test_concurrent_use_succeeds_once(client, organizations):
    engagement, _, _ = approved_scope(client, organizations, "approval-race")
    pending = request_export(organizations, engagement, "race")
    decide_approval_route(client, organizations, "reviewer", pending.id)

    def attempt(_):
        try:
            return consume_export(organizations, engagement, pending.id).status
        except ApprovalRejected as rejected:
            return rejected.reason

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))
    assert results.count(ApprovalStatus.CONSUMED) == 1
    assert results.count(ApprovalRejection.REPLAYED) == 3


def test_database_rejects_forged_or_unbound_approvals(client, organizations):
    engagement, revise, _ = approved_scope(client, organizations, "approval-forgery")
    pending = request_export(organizations, engagement, "forgery")
    draft = revise(2).json()

    with as_member(organizations, "lead") as (connection, _):
        self_grant = connection.execute(
            update(Approval)
            .where(Approval.id == pending.id)
            .values(
                status="granted",
                decided_by=organizations.people["reviewer"],
                decided_at=datetime.now(UTC),
                reason="self",
            )
        )
        assert self_grant.rowcount == 0
        with pytest.raises(ProgrammingError) as unbound, connection.begin_nested():
            connection.execute(
                insert(Approval).values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    scope_revision_id=UUID(draft["id"]),
                    action="export_report",
                    input_hash="0" * 64,
                    input_summary="Unapproved scope",
                    requested_by=organizations.people["lead"],
                    expires_at=datetime.now(UTC) + timedelta(hours=1),
                    idempotency_key="unbound",
                )
            )
        assert unbound.value.orig.sqlstate == "42501"

    with as_member(organizations, "reviewer") as (connection, _):
        with pytest.raises(ProgrammingError) as edited, connection.begin_nested():
            connection.execute(
                update(Approval)
                .where(Approval.id == pending.id)
                .values(input_hash="f" * 64)
            )
        assert edited.value.orig.sqlstate == "42501"
        # Naming another member as decider fails row security.
        with pytest.raises(ProgrammingError) as forged, connection.begin_nested():
            connection.execute(
                update(Approval)
                .where(Approval.id == pending.id)
                .values(
                    status="granted",
                    decided_by=organizations.people["analyst"],
                    decided_at=datetime.now(UTC),
                    reason="forged",
                )
            )
        assert forged.value.orig.sqlstate == "42501"
        # Naming the requester as decider fails the separation guard.
        with pytest.raises(IntegrityError) as own, connection.begin_nested():
            connection.execute(
                update(Approval)
                .where(Approval.id == pending.id)
                .values(
                    status="granted",
                    decided_by=organizations.people["lead"],
                    decided_at=datetime.now(UTC),
                    reason="forged",
                )
            )
        assert own.value.orig.sqlstate == "23514"
        with pytest.raises(ProgrammingError) as removed, connection.begin_nested():
            connection.execute(delete(Approval).where(Approval.id == pending.id))
        assert removed.value.orig.sqlstate == "42501"

    with as_member(organizations, "analyst") as (connection, _):
        assert get_approval(connection, pending.id) is None

    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError) as consumed, connection.begin_nested():
            connection.execute(
                update(Approval)
                .where(Approval.id == pending.id)
                .values(status="consumed", consumed_at=datetime.now(UTC))
            )
        assert consumed.value.orig.sqlstate == "23514"


def audit_page(client, organizations, after=0):
    previous = client.cookies.get(SESSION_COOKIE)
    headers = draft_session(client, organizations, "owner")
    try:
        events = []
        while True:
            response = client.get(
                "/v1/audit-events",
                params={"after": after, "limit": 100},
                headers=headers,
            )
            assert response.status_code == 200, response.text
            page = response.json()
            events.extend(page["events"])
            if page["next_after"] is None:
                return events
            after = page["next_after"]
    finally:
        if previous is not None:
            client.cookies.set(
                SESSION_COOKIE, previous, domain="sentinel.example.test", path="/"
            )


def test_audit_records_changes_and_denials_with_correlation(client, organizations):
    start = audit_page(client, organizations)
    after = start[-1]["sequence"] if start else 0
    correlation = "6f1c2a8e-3b4d-4c5e-9f60-718293a4b5c6"

    headers = {
        **draft_session(client, organizations, "lead"),
        "X-Correlation-ID": correlation,
        "Idempotency-Key": "audited-engagement",
    }
    created = client.post(
        "/v1/engagements", json={"name": "Synthetic audited"}, headers=headers
    )
    assert created.status_code == 201
    assert created.headers["x-correlation-id"] == correlation
    replay = client.post(
        "/v1/engagements", json={"name": "Synthetic audited"}, headers=headers
    )
    assert replay.status_code == 201
    engagement_id = created.json()["id"]

    invalid = {**headers, "X-Correlation-ID": "not-a-uuid"}
    generated = client.get(created.headers["location"], headers=invalid)
    assert generated.headers["x-correlation-id"] != "not-a-uuid"
    UUID(generated.headers["x-correlation-id"])

    analyst = draft_session(client, organizations, "analyst")
    assert (
        client.post(
            "/v1/engagements", json={"name": "Denied"}, headers=analyst
        ).status_code
        == 403
    )

    events = audit_page(client, organizations, after)
    assert [event["sequence"] for event in events] == list(
        range(after + 1, after + 1 + len(events))
    )
    created_events = [e for e in events if e["action"] == "engagement.created"]
    assert len(created_events) == 1
    assert created_events[0]["object_id"] == engagement_id
    assert created_events[0]["correlation_id"] == correlation
    assert created_events[0]["actor_id"] == str(organizations.people["lead"])
    assert created_events[0]["outcome"] == "success"
    denial = [e for e in events if e["action"] == "access.denied"][-1]
    assert denial["actor_id"] == str(organizations.people["analyst"])
    assert denial["outcome"] == "denied"
    assert denial["object_id"] == "create_engagement_draft"

    lead = draft_session(client, organizations, "lead")
    assert client.get("/v1/audit-events", headers=lead).status_code == 403
    foreign = {**lead, "X-Organization-ID": str(organizations.unrelated)}
    assert client.get("/v1/audit-events", headers=foreign).status_code == 404

    owner = draft_session(client, organizations, "owner")
    check = client.get("/v1/audit-events/verification", headers=owner).json()
    assert check["intact"] is True
    assert check["first_invalid_sequence"] is None
    assert check["events"] >= len(events)


def test_scope_and_approval_lifecycle_is_audited(client, organizations):
    before = audit_page(client, organizations)
    after = before[-1]["sequence"] if before else 0
    engagement, revise, headers = approved_scope(client, organizations, "audited-scope")
    second = revise(2).json()
    assert decide(client, headers, second, "approval").status_code == 200
    pending = request_export(organizations, engagement, "audited-export")
    decide_approval_route(client, organizations, "reviewer", pending.id)
    consume_export(organizations, engagement, pending.id)
    assert decide(client, headers, second, "revocation").status_code == 200

    actions = [event["action"] for event in audit_page(client, organizations, after)]
    for expected in (
        "engagement.created",
        "scope.revision_created",
        "scope.approved",
        "scope.superseded",
        "approval.requested",
        "approval.granted",
        "approval.consumed",
        "scope.revoked",
    ):
        assert expected in actions, expected
    assert actions.index("scope.superseded") < actions.index("approval.requested")


def test_audit_is_append_only_unforgeable_and_tamper_evident(client, organizations):
    owner = organizations.people["owner"]
    with as_member(organizations, "owner") as (connection, _):
        record_event(
            connection,
            org_id=organizations.org,
            actor=owner,
            action="test.marker",
            object_type="test",
            object_id="marker",
        )
    with as_member(organizations, "owner") as (connection, _):
        marker = connection.execute(
            select(AuditEvent.id, AuditEvent.sequence)
            .where(AuditEvent.action == "test.marker")
            .order_by(AuditEvent.sequence.desc())
        ).first()
        for statement in (
            update(AuditEvent).where(AuditEvent.id == marker.id).values(reason="x"),
            delete(AuditEvent).where(AuditEvent.id == marker.id),
            insert(AuditEvent).values(
                org_id=organizations.org,
                actor_id=owner,
                action="test.forged",
                object_type="test",
                object_id="forged",
                outcome="success",
                correlation_id=uuid4(),
                event_hash="0" * 64,
            ),
            insert(AuditEvent).values(
                org_id=organizations.org,
                actor_id=organizations.people["lead"],
                action="test.impersonated",
                object_type="test",
                object_id="forged",
                outcome="success",
                correlation_id=uuid4(),
            ),
        ):
            with pytest.raises(ProgrammingError) as denied, connection.begin_nested():
                connection.execute(statement)
            assert denied.value.orig.sqlstate == "42501"

    with as_member(organizations, "analyst") as (connection, _):
        assert connection.execute(select(AuditEvent.id)).first() is None

    with organizations.admin.connect() as connection:
        with pytest.raises(IntegrityError), connection.begin():
            connection.execute(
                update(AuditEvent).where(AuditEvent.id == marker.id).values(reason="x")
            )
        with pytest.raises(IntegrityError), connection.begin():
            connection.execute(text("TRUNCATE sentinel.audit_events"))

        # An administrator who bypasses the trigger still breaks the hash chain.
        with connection.begin() as transaction:
            assert verify_chain(connection, organizations.org).intact
            connection.execute(
                text(
                    "ALTER TABLE sentinel.audit_events DISABLE TRIGGER audit_event_append_only"
                )
            )
            connection.execute(
                update(AuditEvent)
                .where(AuditEvent.id == marker.id)
                .values(reason="rewritten")
            )
            check = verify_chain(connection, organizations.org)
            assert check.first_invalid_sequence == marker.sequence
            transaction.rollback()

        with connection.begin() as transaction:
            connection.execute(
                text(
                    "ALTER TABLE sentinel.audit_events DISABLE TRIGGER audit_event_append_only"
                )
            )
            connection.execute(
                delete(AuditEvent).where(
                    AuditEvent.org_id == organizations.org, AuditEvent.sequence == 1
                )
            )
            assert (
                verify_chain(connection, organizations.org).first_invalid_sequence == 2
            )
            transaction.rollback()


def test_concurrent_audit_writes_form_one_gap_free_chain(organizations):
    def write(index):
        with as_member(organizations, "owner") as (connection, _):
            record_event(
                connection,
                org_id=organizations.org,
                actor=organizations.people["owner"],
                action="test.concurrent",
                object_type="test",
                object_id=str(index),
            )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(40)))
    with as_member(organizations, "owner") as (connection, _):
        sequences = connection.scalars(
            select(AuditEvent.sequence).order_by(AuditEvent.sequence)
        ).all()
        assert sequences == list(range(1, len(sequences) + 1))
        assert verify_chain(connection, organizations.org).intact


@contextmanager
def other_session(client, organizations, role):
    previous = client.cookies.get(SESSION_COOKIE)
    try:
        yield draft_session(client, organizations, role)
    finally:
        client.cookies.set(
            SESSION_COOKIE, previous, domain="sentinel.example.test", path="/"
        )


def restarted_client(organizations, admin_url_user):
    """A fresh application and database pool, as after a process restart."""
    settings = OIDCSettings(
        issuer=ISSUER,
        authorization_endpoint=ISSUER + "/authorize",
        token_endpoint=ISSUER + "/token",
        jwks_uri=ISSUER + "/keys",
        client_id="synthetic-client",
        client_secret="synthetic-test-only",
        public_origin=ORIGIN,
    )
    runtime = role_engine(organizations.admin, "sentinel_runtime", admin_url_user)
    app = create_app(OIDCClient(settings), organizations.store, runtime)
    return TestClient(app, base_url=ORIGIN), runtime


def test_engagement_stop_persists_blocks_work_and_resume_requires_reauthorization(
    client, organizations
):
    engagement, revise, headers = approved_scope(client, organizations, "stoppable")
    route = f"/v1/engagements/{engagement}"
    pending = request_export(organizations, engagement, "before-stop")
    decide_approval_route(client, organizations, "reviewer", pending.id)
    with as_member(organizations, "lead") as (connection, _):
        before = authorized_scope(connection, engagement)

    with other_session(client, organizations, "analyst") as analyst:
        assert (
            client.post(
                route + "/stop", json={"reason": "x"}, headers=analyst
            ).status_code
            == 403
        )
    no_csrf = {k: v for k, v in headers.items() if k != "X-CSRF-Token"}
    assert (
        client.post(route + "/stop", json={"reason": "x"}, headers=no_csrf).status_code
        == 403
    )
    assert (
        client.post(route + "/stop", json={"reason": " "}, headers=headers).status_code
        == 422
    )
    assert (
        client.post(
            route + "/resume", json={"reason": "x"}, headers=headers
        ).status_code
        == 409
    )

    stopped = client.post(
        route + "/stop", json={"reason": "Client request"}, headers=headers
    )
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["status"] == "stopped"
    assert stopped.json()["stop_reason"] == "Client request"
    again = client.post(route + "/stop", json={"reason": "Other"}, headers=headers)
    assert again.json() == stopped.json()

    restarted, runtime = restarted_client(organizations, "pn_test_api_restart_one")
    try:
        with restarted:
            token, csrf = organizations.store.create_session(ISSUER, "lead")
            restarted.cookies.set(
                SESSION_COOKIE, token, domain="sentinel.example.test", path="/"
            )
            fresh = {**headers, "X-CSRF-Token": csrf}
            assert denial(restarted, fresh, route) == "engagement_stopped"
            assert restarted.get(route, headers=fresh).json()["status"] == "stopped"
    finally:
        runtime.dispose()

    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(ApprovalRejected) as used:
            consume_approval(
                connection,
                approval_id=pending.id,
                actor=organizations.people["lead"],
                action=Action.EXPORT_REPORT,
                inputs=EXPORT,
                scope=before,
            )
        assert used.value.reason is ApprovalRejection.STOPPED
    with pytest.raises(ScopeDenied):
        with as_member(organizations, "lead") as (connection, _):
            request_approval(
                connection,
                org_id=organizations.org,
                requester=organizations.people["lead"],
                scope=before,
                action=Action.EXPORT_REPORT,
                inputs=EXPORT,
                summary="During stop",
                lifetime=timedelta(hours=1),
                idempotency_key="during-stop",
            )
    draft = revise(2).json()
    assert decide(client, headers, draft, "approval").status_code == 409

    resumed = client.post(
        route + "/resume", json={"reason": "Cleared"}, headers=headers
    )
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["status"] == "draft"
    assert resumed.json()["stop_reason"] is None
    assert resumed.json()["version"] == stopped.json()["version"] + 1
    assert denial(client, headers, route) == "scope_revoked"
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(ApprovalRejected) as stale:
            consume_approval(
                connection,
                approval_id=pending.id,
                actor=organizations.people["lead"],
                action=Action.EXPORT_REPORT,
                inputs=EXPORT,
                scope=before,
            )
        assert stale.value.reason is ApprovalRejection.STALE_SCOPE

    fresh_revision = revise(3).json()
    assert decide(client, headers, fresh_revision, "approval").status_code == 200
    assert client.get(route + "/authorization", headers=headers).status_code == 200

    actions = [event["action"] for event in audit_page(client, organizations)]
    assert "engagement.stopped" in actions and "engagement.resumed" in actions


def test_global_stop_is_operator_only_durable_and_fails_closed(client, organizations):
    engagement, revise, headers = approved_scope(client, organizations, "global")
    route = f"/v1/engagements/{engagement}"
    with as_member(organizations, "lead") as (connection, _):
        assert not global_stop_active(connection)
        with pytest.raises(ProgrammingError) as denied, connection.begin_nested():
            connection.execute(update(GlobalControl).values(stopped=True))
        assert denied.value.orig.sqlstate == "42501"
        assert connection.execute(select(GlobalControl.stopped)).scalar_one() is False

    try:
        with organizations.admin.begin() as connection:
            set_global_stop(
                connection, stopped=True, operator="synthetic-operator", reason="Drill"
            )
        assert denial(client, headers, route) == "global_stop"
        draft = revise(2).json()
        assert decide(client, headers, draft, "approval").status_code == 409
        stopped = client.post(
            route + "/stop", json={"reason": "local"}, headers=headers
        )
        assert stopped.status_code == 200
        blocked = client.post(route + "/resume", json={"reason": "x"}, headers=headers)
        assert blocked.status_code == 409
        assert blocked.json()["detail"] == "global stop is active"

        restarted, runtime = restarted_client(organizations, "pn_test_api_restart_two")
        try:
            with restarted:
                token, csrf = organizations.store.create_session(ISSUER, "lead")
                restarted.cookies.set(
                    SESSION_COOKIE, token, domain="sentinel.example.test", path="/"
                )
                assert (
                    denial(restarted, {**headers, "X-CSRF-Token": csrf}, route)
                    == "global_stop"
                )
        finally:
            runtime.dispose()
    finally:
        with organizations.admin.begin() as connection:
            set_global_stop(
                connection, stopped=False, operator="synthetic-operator", reason="Done"
            )

    with organizations.admin.connect() as connection:
        history = connection.execute(
            select(GlobalControlEvent.stopped, GlobalControlEvent.changed_by).order_by(
                GlobalControlEvent.id
            )
        ).all()
        assert [tuple(row) for row in history[-2:]] == [
            (True, "synthetic-operator"),
            (False, "synthetic-operator"),
        ]
        connection.rollback()
        for statement in (
            update(GlobalControlEvent).values(changed_by="erased"),
            delete(GlobalControlEvent),
            delete(GlobalControl),
        ):
            with pytest.raises(IntegrityError), connection.begin():
                connection.execute(statement)
        with pytest.raises(ValueError):
            set_global_stop(connection, stopped=True, operator="op", reason=" ")
        with pytest.raises(IntegrityError), connection.begin():
            connection.execute(update(GlobalControl).values(stopped=True, reason=" "))
        with pytest.raises(ValueError):
            set_global_stop(connection, stopped=True, operator=" ", reason="x")

        with connection.begin() as transaction:
            connection.execute(
                text("ALTER TABLE sentinel.global_controls DISABLE TRIGGER USER")
            )
            connection.execute(delete(GlobalControl))
            assert global_stop_active(connection) is True
            transaction.rollback()


def test_operator_command_reports_and_changes_global_stop(organizations, capsys):
    # Uses the administrative DATABASE_URL_FILE that scripts/check-db.sh provides.
    assert controls_main(["status"]) == 0
    assert capsys.readouterr().out.strip() == "global stop: inactive"
    try:
        assert controls_main(["stop", "--operator", "op", "--reason", "drill"]) == 0
        assert capsys.readouterr().out.strip() == "global stop: ACTIVE"
    finally:
        assert controls_main(["resume", "--operator", "op", "--reason", "done"]) == 0
    assert capsys.readouterr().out.strip() == "global stop: inactive"


# --- G1 security gate -------------------------------------------------------


def foreign_lead(organizations):
    with organizations.admin.begin() as connection:
        existing = connection.scalar(
            select(User.id).where(User.oidc_subject == "foreign-lead")
        )
        if existing is not None:
            return existing
        lead = connection.scalar(
            insert(User)
            .values(
                oidc_issuer=ISSUER,
                oidc_subject="foreign-lead",
                display_name="Foreign lead",
            )
            .returning(User.id)
        )
        connection.execute(
            insert(Membership).values(
                org_id=organizations.unrelated, user_id=lead, role=MembershipRole.LEAD
            )
        )
        return lead


def victim_state(organizations, engagement, scope_id, approval_id):
    with organizations.admin.connect() as connection:
        return (
            connection.execute(
                select(Engagement.status, Engagement.version).where(
                    Engagement.id == engagement
                )
            ).one(),
            connection.execute(
                select(ScopeRevision.status).where(ScopeRevision.id == scope_id)
            ).scalar_one(),
            connection.execute(
                select(Approval.status, Approval.decided_by).where(
                    Approval.id == approval_id
                )
            ).one(),
        )


def test_g1_tenant_b_cannot_read_or_write_any_tenant_a_object(client, organizations):
    engagement, _, _ = approved_scope(client, organizations, "g1-victim")
    with as_member(organizations, "lead") as (connection, _):
        scope = authorized_scope(connection, engagement)
    pending = request_export(organizations, engagement, "g1-victim")
    before = victim_state(
        organizations, engagement, scope.scope_revision_id, pending.id
    )
    foreign_lead(organizations)

    e, s, a, org = engagement, scope.scope_revision_id, pending.id, organizations.org
    rules = {
        "authorization_reference": "SYNTHETIC",
        "emergency_contact": "Attacker",
        "client_authorizer": "Synthetic client CISO",
        "authorization_signed_at": "2026-11-01T00:00:00Z",
        "starts_at": "2099-01-01T00:00:00Z",
        "expires_at": "2099-01-02T00:00:00Z",
        "targets": ["198.51.100.0/24"],
        "allowed_activities": ["evidence_import"],
        "retention_days": 1,
    }
    requests = [
        ("GET", f"/v1/organizations/{org}", None),
        ("GET", f"/v1/organizations/{org}/members", None),
        ("GET", f"/v1/engagements/{e}", None),
        ("POST", f"/v1/engagements/{e}/scope-revisions", rules),
        ("GET", f"/v1/scope-revisions/{s}", None),
        ("POST", f"/v1/scope-revisions/{s}/approval", None),
        ("POST", f"/v1/scope-revisions/{s}/revocation", None),
        ("GET", f"/v1/engagements/{e}/authorization", None),
        ("POST", f"/v1/engagements/{e}/policy-decisions", {"action": "parse_fixture"}),
        ("POST", f"/v1/engagements/{e}/stop", {"reason": "attack"}),
        ("POST", f"/v1/engagements/{e}/resume", {"reason": "attack"}),
        ("POST", f"/v1/approvals/{a}/decision", {"decision": "grant", "reason": "x"}),
    ]
    secrets_to_hide = {str(e), str(s), str(a), "Synthetic g1-victim", "192.0.2.1"}

    for attacker in ("foreign-owner", "foreign-lead"):
        with other_session(client, organizations, attacker) as headers:
            for org_header in (organizations.org, organizations.unrelated):
                attack = {
                    **headers,
                    "X-Organization-ID": str(org_header),
                    "Idempotency-Key": f"g1-{attacker}",
                }
                for method, path, body in requests:
                    response = client.request(method, path, json=body, headers=attack)
                    label = (attacker, str(org_header) == str(org), method, path)
                    # Hidden (404) or refused (403), and never a success.
                    assert response.status_code in {403, 404}, label
                    if org_header == organizations.org:
                        assert response.status_code == 404, label
                    for value in secrets_to_hide:
                        assert value not in response.text, label

            own = {**headers, "X-Organization-ID": str(organizations.unrelated)}
            if attacker == "foreign-owner":
                events = client.get(
                    "/v1/audit-events", params={"limit": 100}, headers=own
                )
                assert events.status_code == 200
                for value in secrets_to_hide:
                    assert value not in events.text

    assert victim_state(organizations, engagement, s, a) == before

    # The database itself, not only the API, hides tenant A from tenant B.
    attacker = foreign_lead(organizations)
    with tenant_transaction(
        organizations.runtime, attacker, organizations.unrelated
    ) as (connection, _):
        for model in (Engagement, ScopeRevision, Approval, AuditEvent):
            rows = connection.execute(
                select(model.id).where(model.org_id == organizations.org)
            ).all()
            assert rows == [], model.__tablename__
        assert (
            connection.execute(
                select(Membership.user_id).where(Membership.org_id == organizations.org)
            ).all()
            == []
        )
        with pytest.raises(ProgrammingError) as write, connection.begin_nested():
            connection.execute(
                insert(Engagement).values(
                    org_id=organizations.org,
                    lead_id=attacker,
                    name="Injected",
                    assessment_type="network",
                    idempotency_key="g1-injected",
                    request_digest="0" * 64,
                )
            )
        assert write.value.orig.sqlstate == "42501"
        changed = connection.execute(
            update(Engagement)
            .where(Engagement.id == engagement)
            .values(status="stopped", version=Engagement.version + 1)
        )
        assert changed.rowcount == 0
    with pytest.raises(OrganizationUnavailable):
        with tenant_transaction(organizations.runtime, attacker, organizations.org):
            pass


def policy_check(client, headers, engagement, **proposal):
    response = client.post(
        f"/v1/engagements/{engagement}/policy-decisions",
        json={"action": "parse_fixture", "targets": ["192.0.2.1"], **proposal},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_g1_denied_target_expired_and_revoked_scope_are_audited(client, organizations):
    start = audit_page(client, organizations)
    after = start[-1]["sequence"] if start else 0
    engagement, revise, headers = approved_scope(client, organizations, "g1-audit")

    allowed = policy_check(client, headers, engagement)
    assert allowed["outcome"] == "allow"
    assert allowed["scope_revision"] == 1
    denied_target = policy_check(
        client, headers, engagement, targets=["198.51.100.7", "192.0.2.1"]
    )
    assert denied_target["outcome"] == "deny"
    assert denied_target["reasons"] == ["target_out_of_scope"]

    for action in ("cloud_processing", "external_reference_retrieval"):
        cloud = policy_check(
            client, headers, engagement, action=action, destination="external"
        )
        assert cloud["outcome"] == "deny"
        assert cloud["reasons"] == ["action_not_enabled"]
    for action in ("active_scan", "exploit_execution", "shell_command"):
        assert (
            policy_check(client, headers, engagement, action=action)["outcome"]
            == "deny"
        )
    unknown = policy_check(client, headers, engagement, action="run_nmap")
    assert unknown["reasons"] == ["unknown_action"]

    route, revise_expiring = scoped_engagement(client, headers, "g1-expired")
    short = revise_expiring(1, expires=datetime.now(UTC) + timedelta(seconds=2))
    assert decide(client, headers, short.json(), "approval").status_code == 200
    expired_engagement = UUID(route.rsplit("/", 1)[1])
    time.sleep(2.5)
    expired = policy_check(client, headers, expired_engagement)
    assert expired["outcome"] == "deny"
    assert expired["reasons"] == ["no_authorized_scope", "scope_expired"]
    assert denial(client, headers, route) == "scope_expired"

    revoked_scope = client.get(
        f"/v1/engagements/{engagement}/authorization", headers=headers
    ).json()["scope_revision_id"]
    assert (
        client.post(
            f"/v1/scope-revisions/{revoked_scope}/revocation", headers=headers
        ).status_code
        == 200
    )
    revoked = policy_check(client, headers, engagement)
    assert revoked["reasons"] == ["no_authorized_scope", "scope_revoked"]
    assert denial(client, headers, f"/v1/engagements/{engagement}") == "scope_revoked"

    events = audit_page(client, organizations, after)
    denials = [
        (event["action"], event["outcome"], event["reason"])
        for event in events
        if event["outcome"] == "denied"
    ]
    assert ("policy.deny", "denied", "parse_fixture: target_out_of_scope") in denials
    assert (
        "policy.deny",
        "denied",
        "parse_fixture: no_authorized_scope, scope_expired",
    ) in denials
    assert (
        "policy.deny",
        "denied",
        "parse_fixture: no_authorized_scope, scope_revoked",
    ) in denials
    assert ("scope.denied", "denied", "scope_expired") in denials
    assert ("scope.denied", "denied", "scope_revoked") in denials
    assert ("policy.deny", "denied", "cloud_processing: action_not_enabled") in denials
    assert all("198.51.100.7" not in (event["reason"] or "") for event in events)


# --- M2 artifacts -----------------------------------------------------------


@pytest.fixture
def artifact_store(tmp_path):
    return LocalObjectStore(tmp_path / "artifacts")


def store_as_lead(organizations, store, engagement, data, **overrides):
    with as_member(organizations, "lead") as (connection, _):
        arguments = {
            "org_id": organizations.org,
            "engagement_id": engagement,
            "actor": organizations.people["lead"],
            "source": io.BytesIO(data),
            "media_type": "application/xml",
            "origin": ArtifactSource.UPLOAD,
            "classification": Classification.CONFIDENTIAL,
            "display_name": "scan.xml",
            "max_bytes": 1024,
            **overrides,
        }
        return store_artifact(connection, store, **arguments)


def test_artifacts_are_private_tenant_authorized_and_hash_verified(
    client, organizations, artifact_store
):
    engagement, _, _ = approved_scope(client, organizations, "artifact-basic")
    data = b"<nmaprun>synthetic</nmaprun>"
    record = store_as_lead(
        organizations,
        artifact_store,
        engagement,
        data,
        display_name="..\\../etc/passwd\x00‮.xml",
    )
    assert record.state is ArtifactState.QUARANTINED
    assert record.sha256 == hashlib.sha256(data).hexdigest()
    assert record.size_bytes == len(data)
    assert record.display_name == "passwd.xml"
    assert record.object_key.startswith(f"{organizations.org}/")
    assert "passwd" not in record.object_key

    with as_member(organizations, "lead") as (connection, _):
        fetched, content = read_artifact(connection, artifact_store, record.id)
        assert content == data and fetched == record

    for role in ("analyst", "owner"):
        with as_member(organizations, role) as (connection, _):
            with pytest.raises(ArtifactUnavailable):
                read_artifact(connection, artifact_store, record.id)
    # Reviewers may inspect cited sources (third review); downloads stay lead-only.
    with as_member(organizations, "reviewer") as (connection, _):
        assert read_artifact(connection, artifact_store, record.id)[1] == data
    attacker = foreign_lead(organizations)
    with tenant_transaction(
        organizations.runtime, attacker, organizations.unrelated
    ) as (connection, _):
        with pytest.raises(ArtifactUnavailable):
            read_artifact(connection, artifact_store, record.id)
        assert connection.execute(select(Artifact.object_key)).all() == []

    (artifact_store.root / record.object_key).write_bytes(b"<nmaprun>forged!</nmaprun>")
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(IntegrityFailure):
            read_artifact(connection, artifact_store, record.id)

    events = audit_page(client, organizations)
    stored = [e for e in events if e["action"] == "artifact.stored"]
    assert stored[-1]["object_id"] == str(record.id)
    assert record.sha256 in stored[-1]["reason"]


def test_artifact_writes_fail_closed_and_leave_no_orphans(
    client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(client, organizations, "artifact-failures")

    with pytest.raises(ObjectTooLarge):
        store_as_lead(organizations, artifact_store, engagement, b"x" * 1025)
    with pytest.raises(ValueError):
        store_as_lead(
            organizations, artifact_store, engagement, b"x", media_type="Text/../x"
        )
    # Metadata rejected by row security: the already written object is removed.
    with pytest.raises(ProgrammingError):
        store_as_lead(
            organizations,
            artifact_store,
            engagement,
            b"x",
            org_id=organizations.unrelated,
        )
    assert list(artifact_store.keys()) == []

    with as_member(organizations, "analyst") as (connection, _):
        with pytest.raises(EngagementNotWritable):
            store_artifact(
                connection,
                artifact_store,
                org_id=organizations.org,
                engagement_id=engagement,
                actor=organizations.people["analyst"],
                source=io.BytesIO(b"x"),
                media_type="text/plain",
                origin=ArtifactSource.MANUAL,
                classification=Classification.CONFIDENTIAL,
                display_name=None,
                max_bytes=10,
            )
    stopped = client.post(
        f"/v1/engagements/{engagement}/stop", json={"reason": "hold"}, headers=headers
    )
    assert stopped.status_code == 200
    with pytest.raises(EngagementNotWritable):
        store_as_lead(organizations, artifact_store, engagement, b"x")
    assert list(artifact_store.keys()) == []

    orphan = artifact_store.put(organizations.org, io.BytesIO(b"lost"), max_bytes=10)
    with organizations.admin.connect() as connection:
        referenced = connection.scalars(select(Artifact.object_key)).all()
    assert find_orphans(artifact_store, referenced) == [orphan.key]


def test_artifact_metadata_is_immutable_and_state_moves_once(
    client, organizations, artifact_store
):
    engagement, _, _ = approved_scope(client, organizations, "artifact-immutable")
    record = store_as_lead(organizations, artifact_store, engagement, b"evidence")
    with as_member(organizations, "lead") as (connection, _):
        for values in ({"sha256": "0" * 64}, {"object_key": record.object_key}):
            with pytest.raises(ProgrammingError) as denied, connection.begin_nested():
                connection.execute(
                    update(Artifact).where(Artifact.id == record.id).values(**values)
                )
            assert denied.value.orig.sqlstate == "42501"
        with pytest.raises(ProgrammingError) as removed, connection.begin_nested():
            connection.execute(delete(Artifact).where(Artifact.id == record.id))
        assert removed.value.orig.sqlstate == "42501"
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(Artifact)
                .where(Artifact.id == record.id)
                .values(state="rejected")
            )
        connection.execute(
            update(Artifact).where(Artifact.id == record.id).values(state="accepted")
        )
        with pytest.raises(IntegrityError) as moved, connection.begin_nested():
            connection.execute(
                update(Artifact)
                .where(Artifact.id == record.id)
                .values(state="rejected", state_reason="late")
            )
        assert moved.value.orig.sqlstate == "23514"

    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError) as edit, connection.begin_nested():
            connection.execute(
                update(Artifact).where(Artifact.id == record.id).values(sha256="f" * 64)
            )
        assert edit.value.orig.sqlstate == "23514"
        with pytest.raises(IntegrityError) as foreign_key, connection.begin_nested():
            connection.execute(
                insert(Artifact).values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    sha256="0" * 64,
                    size_bytes=0,
                    media_type="text/plain",
                    object_key=f"{organizations.unrelated}/{'a' * 64}",
                    classification="internal",
                    source="manual",
                    created_by=organizations.people["lead"],
                )
            )
        assert foreign_key.value.orig.sqlstate == "23514"


@pytest.fixture
def upload_client(organizations, artifact_store):
    with make_client(organizations, artifact_store, sandbox_runner, 4096) as client:
        yield client


def sandbox_runner(parser, data):
    return asdict(run_parser(parser, data, Limits(seconds=10)))


@contextmanager
def make_client(
    organizations,
    artifact_store,
    runner,
    max_bytes=1024 * 1024,
    model_provider=None,
    export_remote=None,
):
    advisories = load_advisories(
        Path(__file__).resolve().parents[1] / "fixtures/advisories/v1/advisories.json"
    )
    settings = OIDCSettings(
        issuer=ISSUER,
        authorization_endpoint=ISSUER + "/authorize",
        token_endpoint=ISSUER + "/token",
        jwks_uri=ISSUER + "/keys",
        client_id="synthetic-client",
        client_secret="synthetic-test-only",
        public_origin=ORIGIN,
    )
    app = create_app(
        OIDCClient(settings),
        organizations.store,
        organizations.runtime,
        artifact_store,
        max_artifact_bytes=max_bytes,
        parse_runner=runner,
        advisories=advisories,
        model_provider=model_provider,
        export_remote=export_remote,
    )
    with TestClient(app, base_url=ORIGIN) as client:
        yield client


NMAP = (
    b'<?xml version="1.0"?><nmaprun><host><address addr="192.0.2.1"/></host></nmaprun>'
)


def upload(client, headers, engagement, data, content_type="application/xml", **extra):
    return client.post(
        f"/v1/engagements/{engagement}/artifacts",
        content=data,
        headers={
            **{k: v for k, v in headers.items() if k != "Idempotency-Key"},
            "Content-Type": content_type,
            **extra,
        },
    )


def test_upload_quarantines_valid_evidence_without_exposing_storage(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(upload_client, organizations, "upload-ok")
    response = upload(
        upload_client,
        headers,
        engagement,
        NMAP,
        "application/xml; charset=utf-8",
        **{"X-Artifact-Name": "C:\\scans\\..\\nmap\x07.xml"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "quarantined"
    assert body["sha256"] == hashlib.sha256(NMAP).hexdigest()
    assert body["size_bytes"] == len(NMAP)
    assert body["media_type"] == "application/xml"
    assert body["display_name"] == "nmap.xml"
    assert body["classification"] == "confidential"
    assert "object_key" not in body
    for key in artifact_store.keys():
        assert key not in response.text
    assert (
        upload_client.get(response.headers["location"], headers=headers).json() == body
    )

    png = upload(
        upload_client,
        headers,
        engagement,
        b"\x89PNG\r\n\x1a\nsynthetic",
        "image/png",
        **{"X-Artifact-Classification": "restricted"},
    )
    assert png.status_code == 201
    assert png.json()["classification"] == "restricted"
    assert len(list(artifact_store.keys())) == 2


@pytest.mark.parametrize(
    ("data", "content_type", "extra", "status", "code"),
    [
        (b"MZ\x90\x00", "application/x-msdownload", {}, 415, "unsupported_media_type"),
        (b"<html/>", "text/html", {}, 415, "unsupported_media_type"),
        (NMAP, None, {}, 415, "unsupported_media_type"),
        (
            NMAP,
            "application/xml",
            {"Content-Encoding": "gzip"},
            415,
            "content_encoding_not_allowed",
        ),
        (b"x" * 4097, "text/plain", {}, 413, "payload_too_large"),
        (b"GIF89a", "image/png", {}, 422, "content_does_not_match_type"),
        (
            b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>',
            "application/xml",
            {},
            422,
            "xml_entity_declaration",
        ),
        (b"", "text/plain", {}, 422, "empty_payload"),
        (b"\xff\xfe\x00\x00", "text/plain", {}, 422, "invalid_utf8_text"),
        (b"{broken", "application/json", {}, 422, "invalid_json"),
    ],
)
def test_upload_rejections_are_audited_and_never_stored(
    upload_client,
    organizations,
    artifact_store,
    data,
    content_type,
    extra,
    status,
    code,
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, f"upload-reject-{code}-{status}-{len(data)}"
    )
    request_headers = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    if content_type is not None:
        request_headers["Content-Type"] = content_type
    response = upload_client.post(
        f"/v1/engagements/{engagement}/artifacts",
        content=data,
        headers={**request_headers, **extra},
    )
    assert response.status_code == status, response.text
    assert response.json()["detail"]["code"] == code
    assert list(artifact_store.keys()) == []
    if data:
        assert data.decode("latin-1")[:20] not in response.text
    rejected = [
        event
        for event in audit_page(upload_client, organizations)
        if event["action"] == "artifact.rejected"
        and event["object_id"] == str(engagement)
    ]
    assert len(rejected) == 1
    assert rejected[0]["outcome"] == "denied"
    assert rejected[0]["reason"].startswith(code)


def test_streamed_oversize_upload_is_cut_off(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, "upload-stream"
    )

    def chunks():
        for _ in range(10):
            yield b"y" * 1024

    response = upload_client.post(
        f"/v1/engagements/{engagement}/artifacts",
        content=chunks(),
        headers={
            **{k: v for k, v in headers.items() if k != "Idempotency-Key"},
            "Content-Type": "text/plain",
        },
    )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "payload_too_large"
    assert list(artifact_store.keys()) == []


def test_upload_requires_identity_role_tenant_and_running_engagement(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, "upload-guard"
    )
    route = f"/v1/engagements/{engagement}/artifacts"
    plain = {"Content-Type": "application/xml", "Origin": ORIGIN}

    upload_client.cookies.clear()
    anonymous = upload_client.post(
        route,
        content=NMAP,
        headers={**plain, "X-Organization-ID": str(organizations.org)},
    )
    assert anonymous.status_code == 401

    headers = draft_session(upload_client, organizations, "lead")
    no_csrf = {k: v for k, v in headers.items() if k != "X-CSRF-Token"}
    assert upload(upload_client, no_csrf, engagement, NMAP).status_code == 403
    with other_session(upload_client, organizations, "analyst") as analyst:
        assert upload(upload_client, analyst, engagement, NMAP).status_code == 403
    foreign_lead(organizations)
    with other_session(upload_client, organizations, "foreign-lead") as foreign:
        own = {**foreign, "X-Organization-ID": str(organizations.unrelated)}
        assert upload(upload_client, own, engagement, NMAP).status_code == 404
        assert upload(upload_client, foreign, engagement, NMAP).status_code == 404
    bad_label = upload(
        upload_client,
        headers,
        engagement,
        NMAP,
        **{"X-Artifact-Classification": "secret"},
    )
    assert bad_label.status_code == 422
    assert list(artifact_store.keys()) == []

    stopped = upload_client.post(
        f"/v1/engagements/{engagement}/stop", json={"reason": "hold"}, headers=headers
    )
    assert stopped.status_code == 200
    assert upload(upload_client, headers, engagement, NMAP).status_code == 409
    assert list(artifact_store.keys()) == []


def stored_bytes(organizations, store, artifact_id):
    with as_member(organizations, "lead") as (connection, _):
        return read_artifact(connection, store, UUID(artifact_id))


# A minimal valid JPEG header with an EXIF segment, and a PNG with a text chunk:
# metadata an image pipeline might strip. Both must survive unchanged.
JPEG_WITH_EXIF = (
    b"\xff\xd8\xff\xe1\x00\x16Exif\x00\x00MM\x00*\x00\x00\x00\x08\x00\x00"
    b"\x00\x00\xff\xd9"
)
PNG_WITH_TEXT = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x00"
    b"\x00\x00\x00:~\x9bU\x00\x00\x00\x10tEXtComment\x00synthetic\x00\x00\x00\x00"
)


@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        (b"line one\r\nline two\n\ttabbed  \n", "text/plain"),
        ("﻿Unicode: é中न \U0001f512\n".encode(), "text/plain"),
        (b"host,port\r\n192.0.2.10,443\r\n", "text/csv"),
        (JPEG_WITH_EXIF, "image/jpeg"),
        (PNG_WITH_TEXT, "image/png"),
    ],
)
def test_manual_evidence_is_stored_byte_for_byte(
    upload_client, organizations, artifact_store, data, content_type
):
    engagement, _, headers = approved_scope(
        upload_client,
        organizations,
        f"manual-{content_type.replace('/', '-')}-{len(data)}",
    )
    response = upload(
        upload_client,
        headers,
        engagement,
        data,
        content_type,
        **{"X-Artifact-Source": "manual", "X-Artifact-Name": "screenshot"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["source"] == "manual"
    record, content = stored_bytes(organizations, artifact_store, response.json()["id"])
    assert content == data
    assert record.sha256 == hashlib.sha256(data).hexdigest()
    assert record.size_bytes == len(data)


def test_analyst_notes_keep_exact_text_and_reject_unsafe_input(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, "manual-notes"
    )
    text = "  Observed: TLS 1.0 enabled on 192.0.2.10:443\r\n\tNote — verify\n\n"
    created = upload_client.post(
        f"/v1/engagements/{engagement}/notes",
        json={"title": "Analyst note", "text": text, "classification": "internal"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["source"] == "manual"
    assert body["media_type"] == "text/plain"
    assert body["display_name"] == "Analyst note"
    assert body["classification"] == "internal"
    assert body["state"] == "quarantined"
    _, content = stored_bytes(organizations, artifact_store, body["id"])
    assert content == text.encode("utf-8")

    for payload, status in (
        ({"text": ""}, 422),
        ({"text": "binary\u0000payload"}, 422),
        ({"text": "x", "source": "fixture"}, 422),
        ({"text": "x" * 4097}, 413),
    ):
        response = upload_client.post(
            f"/v1/engagements/{engagement}/notes", json=payload, headers=headers
        )
        assert response.status_code == status, payload
    for forged in ("fixture", "derived", "other"):
        response = upload(
            upload_client,
            headers,
            engagement,
            b"x",
            "text/plain",
            **{"X-Artifact-Source": forged},
        )
        assert response.status_code == 422, forged

    with other_session(upload_client, organizations, "analyst") as analyst:
        denied = upload_client.post(
            f"/v1/engagements/{engagement}/notes", json={"text": "x"}, headers=analyst
        )
        assert denied.status_code == 403
    no_csrf = {k: v for k, v in headers.items() if k != "X-CSRF-Token"}
    assert (
        upload_client.post(
            f"/v1/engagements/{engagement}/notes", json={"text": "x"}, headers=no_csrf
        ).status_code
        == 403
    )
    assert len(list(artifact_store.keys())) == 1


# --- M2-09 inventory import ------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parents[1]
NMAP_FIXTURE = (ROOT_DIR / "fixtures/nmap/v1/imports/nmap-scan.xml").read_bytes()
SYNTHETIC_FIXTURE = (
    ROOT_DIR / "fixtures/network/v1/imports/network-summary.json"
).read_bytes()
SCANRUNNER_FIXTURE = (
    ROOT_DIR / "fixtures/scanrunner/1.7.3/scanrunner-results.zip"
).read_bytes()
INVALID_PORT_FIXTURE = (
    ROOT_DIR / "fixtures/network/v1/imports/invalid-port.json"
).read_bytes()


def uploaded(client, headers, engagement, data, content_type):
    response = upload(client, headers, engagement, data, content_type)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def run_import(client, headers, artifact_id, adapter):
    return client.post(
        f"/v1/artifacts/{artifact_id}/imports",
        json={"adapter": adapter},
        headers={k: v for k, v in headers.items() if k != "Idempotency-Key"},
    )


def inventory(organizations, engagement):
    with as_member(organizations, "lead") as (connection, _):
        assets = {
            row.canonical_identifier: row
            for row in connection.execute(
                select(Asset).where(Asset.engagement_id == engagement)
            ).all()
        }
        observations = connection.execute(
            select(ObservationRow).where(ObservationRow.engagement_id == engagement)
        ).all()
        aliases = connection.execute(
            select(AssetAlias).where(AssetAlias.engagement_id == engagement)
        ).all()
    return assets, observations, aliases


def test_nmap_import_creates_stable_assets_with_full_provenance(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(upload_client, organizations, "import-nmap")
    first = uploaded(
        upload_client, headers, engagement, NMAP_FIXTURE, "application/xml"
    )
    response = run_import(upload_client, headers, first, "nmap_xml")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "artifact_id": first,
        "state": "accepted",
        "adapter": "nmap_xml",
        "assets": 4,
        "observations": 5,
        "aliases": 3,
        "reason": None,
        "complete": True,
    }
    assets, observations, aliases = inventory(organizations, engagement)
    assert set(assets) == {"192.0.2.10", "192.0.2.11", "198.51.100.20", "2001:db8::20"}
    https = next(
        o for o in observations if o.source_observation_id == "192.0.2.10-tcp-443"
    )
    assert https.artifact_id == UUID(first)
    assert https.asset_id == assets["192.0.2.10"].id
    assert https.parser == "nmap_xml" and https.parser_version == "1"
    assert https.locator == "/nmaprun/host[1]/ports/port[2]"
    assert https.service["product"] == "Example Gateway"
    assert {(a.alias_type, a.alias, a.confidence) for a in aliases} == {
        ("hostname", "gateway.example.test", "medium"),
        ("hostname", "gw.example.test", "medium"),
        ("mac", "00:00:5e:00:53:01", "high"),
    }
    assert all(a.artifact_id == UUID(first) for a in aliases)
    assert assets["192.0.2.11"].first_seen is not None

    again = run_import(upload_client, headers, first, "nmap_xml")
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "artifact_accepted"

    # The same evidence uploaded again reuses every asset and keeps both provenances.
    second = uploaded(
        upload_client, headers, engagement, NMAP_FIXTURE, "application/xml"
    )
    assert run_import(upload_client, headers, second, "nmap_xml").status_code == 200
    assets_after, observations_after, aliases_after = inventory(
        organizations, engagement
    )
    assert {k: v.id for k, v in assets_after.items()} == {
        k: v.id for k, v in assets.items()
    }
    assert len(observations_after) == 10
    assert {o.artifact_id for o in observations_after} == {UUID(first), UUID(second)}
    assert len(aliases_after) == 6
    assert assets_after["192.0.2.10"].first_seen == assets["192.0.2.10"].first_seen

    events = [e["action"] for e in audit_page(upload_client, organizations)]
    assert events.count("artifact.imported") >= 2


def test_synthetic_import_keeps_duplicate_observations_and_rejects_bad_ports(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, "import-synth"
    )
    good = uploaded(
        upload_client, headers, engagement, SYNTHETIC_FIXTURE, "application/json"
    )
    response = run_import(upload_client, headers, good, "synthetic_network_v1")
    assert response.status_code == 200, response.text
    assets, observations, _ = inventory(organizations, engagement)
    on_443 = [
        o.source_observation_id
        for o in observations
        if o.asset_id == assets["192.0.2.10"].id and o.port == 443
    ]
    assert sorted(on_443) == ["tls-configuration", "tls-service-banner"]
    assert len(assets) == 3

    bad = uploaded(
        upload_client, headers, engagement, INVALID_PORT_FIXTURE, "application/json"
    )
    failed = run_import(upload_client, headers, bad, "synthetic_network_v1")
    assert failed.status_code == 200
    assert failed.json()["state"] == "rejected"
    assert (
        failed.json()["reason"] == "invalid_input: port_out_of_range at observations[0]"
    )
    assert upload_client.get(f"/v1/artifacts/{bad}", headers=headers).json()[
        "state"
    ] == ("rejected")
    assert len(inventory(organizations, engagement)[1]) == len(observations)
    actions = [e["action"] for e in audit_page(upload_client, organizations)]
    assert "artifact.import_failed" in actions


def test_import_refuses_wrong_adapters_and_keeps_transient_failures_quarantined(
    organizations, artifact_store
):
    def unavailable(parser, data):
        raise ParseJobError("worker down")

    with make_client(organizations, artifact_store, unavailable) as client:
        engagement, _, headers = approved_scope(client, organizations, "import-refused")
        xml = uploaded(client, headers, engagement, NMAP_FIXTURE, "application/xml")
        for adapter, code in (
            ("synthetic_network_v1", "media_type_not_accepted"),
            ("scanrunner", "media_type_not_accepted"),
            ("nessus", "unknown_adapter"),
        ):
            refused = run_import(client, headers, xml, adapter)
            assert refused.status_code == 409
            assert refused.json()["detail"]["code"] == code
        down = run_import(client, headers, xml, "nmap_xml")
        assert down.status_code == 503
        assert client.get(f"/v1/artifacts/{xml}", headers=headers).json()["state"] == (
            "quarantined"
        )

        with as_member(organizations, "lead") as (connection, _):
            key = connection.scalar(
                select(Artifact.object_key).where(Artifact.id == UUID(xml))
            )
        (artifact_store.root / key).write_bytes(NMAP_FIXTURE.replace(b"443", b"444"))
        tampered = run_import(client, headers, xml, "nmap_xml")
        assert tampered.status_code == 409
        assert tampered.json()["detail"]["code"] == "artifact_integrity_failure"

        with other_session(client, organizations, "analyst") as analyst:
            assert run_import(client, analyst, xml, "nmap_xml").status_code == 403
        assert run_import(client, headers, uuid4(), "nmap_xml").status_code == 404
    assert inventory(organizations, engagement) == ({}, [], [])


@pytest.mark.parametrize(
    ("result", "reason"),
    [
        (
            {"status": "completed", "version": "1", "output": {"format": "x"}},
            "output_contract_violation",
        ),
        ("wrong-hash", "input_hash_mismatch"),
        (
            {"status": "invalid_input", "error": "invalid_xml"},
            "invalid_input: invalid_xml",
        ),
        (
            {"status": "unknown_parser", "error": "unknown parser"},
            "unknown_parser: unknown parser",
        ),
    ],
)
def test_untrusted_parser_results_are_validated_before_storage(
    organizations, artifact_store, result, reason
):
    def runner(parser, data):
        if result == "wrong-hash":
            real = sandbox_runner(parser, data)
            real["output"]["input_sha256"] = "0" * 64
            return real
        return result

    with make_client(organizations, artifact_store, runner) as client:
        engagement, _, headers = approved_scope(
            client,
            organizations,
            f"import-contract-{reason[:12].replace(' ', '-').replace(':', '')}",
        )
        xml = uploaded(client, headers, engagement, NMAP_FIXTURE, "application/xml")
        response = run_import(client, headers, xml, "nmap_xml")
        assert response.status_code == 200
        assert response.json()["state"] == "rejected"
        assert response.json()["reason"] == reason
    assert inventory(organizations, engagement) == ({}, [], [])


def test_inventory_is_tenant_isolated_and_immutable(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, "import-locked"
    )
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200

    attacker = foreign_lead(organizations)
    with tenant_transaction(
        organizations.runtime, attacker, organizations.unrelated
    ) as (
        connection,
        _,
    ):
        for model in (Asset, ObservationRow, AssetAlias):
            assert connection.execute(select(model.id)).all() == []
    with as_member(organizations, "analyst") as (connection, _):
        assert connection.execute(select(Asset.id)).all() == []

    with as_member(organizations, "lead") as (connection, _):
        for statement in (
            update(ObservationRow).values(port=1),
            delete(ObservationRow),
            update(Asset).values(canonical_identifier="192.0.2.99"),
            delete(Asset),
            update(AssetAlias).values(alias="evil.example.test"),
        ):
            with pytest.raises(ProgrammingError) as denied, connection.begin_nested():
                connection.execute(statement)
            assert denied.value.orig.sqlstate == "42501"
    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(update(ObservationRow).values(port=1))
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(update(Asset).values(canonical_identifier="192.0.2.99"))


# --- M2-10 services and relationships --------------------------------------


def synthetic(observed_at, observations):
    return json.dumps(
        {
            "schema_version": 1,
            "source": "synthetic-network-summary",
            "observed_at": observed_at,
            "observations": observations,
        }
    ).encode()


def endpoint(
    identifier, service, protocol="tcp", port=443, asset="192.0.2.10", **extra
):
    return {
        "id": identifier,
        "asset": asset,
        "protocol": protocol,
        "port": port,
        "service": service,
        **extra,
    }


def services_of(organizations, engagement):
    with as_member(organizations, "lead") as (connection, _):
        rows = connection.execute(
            select(*Service.__table__.columns, Asset.canonical_identifier)
            .join(Asset, Asset.id == Service.asset_id)
            .where(Service.engagement_id == engagement)
        ).all()
        return {(row.canonical_identifier, row.protocol, row.port): row for row in rows}


def test_services_separate_protocols_and_retain_conflicting_labels(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(upload_client, organizations, "services")
    early = synthetic(
        "2026-01-15T10:00:00Z",
        [
            endpoint("tcp-https", "https", version_label="Example Gateway 1.0"),
            endpoint("udp-quic", "quic", protocol="udp"),
        ],
    )
    late = synthetic("2026-01-16T10:00:00Z", [endpoint("tcp-http", "http")])
    for data in (early, late):
        artifact = uploaded(
            upload_client, headers, engagement, data, "application/json"
        )
        assert (
            run_import(upload_client, headers, artifact, "synthetic_network_v1").json()[
                "state"
            ]
            == "accepted"
        )

    services = services_of(organizations, engagement)
    assert set(services) == {("192.0.2.10", "tcp", 443), ("192.0.2.10", "udp", 443)}
    tcp = services[("192.0.2.10", "tcp", 443)]
    with as_member(organizations, "lead") as (connection, _):
        labels = service_labels(connection, tcp.id)
        current = connection.execute(
            select(
                ObservationRow.source_observation_id, ObservationRow.service_id
            ).where(ObservationRow.id == tcp.current_observation_id)
        ).one()
        udp_observations = connection.scalars(
            select(ObservationRow.source_observation_id).where(
                ObservationRow.service_id == services[("192.0.2.10", "udp", 443)].id
            )
        ).all()
    assert sorted(label.name for label in labels) == ["http", "https"]
    assert all(len(label.observation_ids) == 1 for label in labels)
    assert current.source_observation_id == "tcp-http"
    assert current.service_id == tcp.id
    assert udp_observations == ["udp-quic"]


DUAL_STACK = b"""<?xml version="1.0"?>
<nmaprun scanner="nmap" version="7.95" start="1768471200">
<host><status state="up"/><address addr="192.0.2.30" addrtype="ipv4"/>
<address addr="00:00:5e:00:53:30" addrtype="mac"/>
<hostnames><hostname name="dual.example.test" type="PTR"/></hostnames></host>
<host><status state="up"/><address addr="2001:db8::30" addrtype="ipv6"/>
<hostnames><hostname name="dual.example.test" type="PTR"/></hostnames></host>
</nmaprun>"""
LATER_MAC = b"""<?xml version="1.0"?>
<nmaprun scanner="nmap" version="7.95" start="1768557600">
<host><status state="up"/><address addr="192.0.2.31" addrtype="ipv4"/>
<address addr="00:00:5E:00:53:30" addrtype="mac"/></host>
</nmaprun>"""


def test_shared_aliases_relate_assets_with_evidence_across_imports(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(upload_client, organizations, "relations")
    first = uploaded(upload_client, headers, engagement, DUAL_STACK, "application/xml")
    assert run_import(upload_client, headers, first, "nmap_xml").status_code == 200
    second = uploaded(upload_client, headers, engagement, LATER_MAC, "application/xml")
    assert run_import(upload_client, headers, second, "nmap_xml").status_code == 200

    with as_member(organizations, "lead") as (connection, _):
        assets = {
            row.id: row.canonical_identifier
            for row in connection.execute(
                select(Asset.id, Asset.canonical_identifier).where(
                    Asset.engagement_id == engagement
                )
            )
        }
        relations = {
            (
                frozenset({assets[row.from_asset_id], assets[row.to_asset_id]}),
                row.relationship_type,
                row.evidence,
                row.confidence,
                row.artifact_id,
            )
            for row in connection.execute(
                select(Relationship).where(Relationship.engagement_id == engagement)
            )
        }
    assert relations == {
        (
            frozenset({"192.0.2.30", "2001:db8::30"}),
            "shared_hostname",
            "dual.example.test",
            "medium",
            UUID(first),
        ),
        (
            frozenset({"192.0.2.30", "192.0.2.31"}),
            "shared_mac",
            "00:00:5e:00:53:30",
            "high",
            UUID(second),
        ),
    }


def test_services_and_relationships_are_tamper_resistant(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, "service-lock"
    )
    xml = uploaded(upload_client, headers, engagement, DUAL_STACK, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    with as_member(organizations, "lead") as (connection, _):
        for statement in (
            update(Service).values(port=1),
            delete(Service),
            update(Relationship).values(evidence="forged.example.test"),
            delete(Relationship),
        ):
            with pytest.raises(ProgrammingError) as denied, connection.begin_nested():
                connection.execute(statement)
            assert denied.value.orig.sqlstate == "42501"
    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(Relationship).values(evidence="forged.example.test")
            )
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(update(Service).values(port=1))
    attacker = foreign_lead(organizations)
    with tenant_transaction(
        organizations.runtime, attacker, organizations.unrelated
    ) as (
        connection,
        _,
    ):
        assert connection.execute(select(Service.id)).all() == []
        assert connection.execute(select(Relationship.id)).all() == []


# --- M2-11 scope quarantine --------------------------------------------------


def engagement_with_scope(
    client,
    headers,
    key,
    targets,
    exclusions=(),
    reference="SYNTHETIC-FIXTURE-ONLY",
    ai_processing="local_only",
):
    created = client.post(
        "/v1/engagements",
        json={"name": f"Synthetic {key}"},
        headers={**headers, "Idempotency-Key": f"engagement-{key}"},
    )
    assert created.status_code == 201, created.text
    route = created.headers["location"]

    def revise(index, targets=targets, exclusions=exclusions):
        now = datetime.now(UTC)
        revision = client.post(
            route + "/scope-revisions",
            json={
                "authorization_reference": reference,
                "emergency_contact": "Synthetic lead",
                "client_authorizer": "Synthetic client CISO",
                "authorization_signed_at": "2026-11-01T00:00:00Z",
                "ai_processing": ai_processing,
                "starts_at": iso(now - timedelta(hours=1)),
                "expires_at": iso(now + timedelta(days=1)),
                "targets": list(targets),
                "exclusions": list(exclusions),
                "allowed_activities": ["evidence_import", "local_analysis"],
                "retention_days": 14,
            },
            headers={**headers, "Idempotency-Key": f"{key}-revision-{index}"},
        )
        assert revision.status_code == 201, revision.text
        return revision.json()

    return UUID(route.rsplit("/", 1)[1]), revise


SCOPE_TARGETS = ("192.0.2.0/28", "2001:db8::20", "https://app.example.test/portal")
SCOPE_EXCLUSIONS = ("192.0.2.11", "https://192.0.2.12/admin")


def statuses(organizations, engagement):
    assets, _, _ = inventory(organizations, engagement)
    return {ip: (row.scope_status, row.scope_review) for ip, row in assets.items()}


def test_out_of_scope_and_excluded_assets_are_quarantined_without_scope_expansion(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "quarantine", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    first = revise(1)
    assert decide(upload_client, headers, first, "approval").status_code == 200

    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    assert statuses(organizations, engagement) == {
        "192.0.2.10": ("in_scope", "not_required"),
        "192.0.2.11": ("excluded", "pending"),
        "198.51.100.20": ("out_of_scope", "pending"),
        "2001:db8::20": ("in_scope", "not_required"),
    }
    # The import changed nothing about the approved scope.
    with as_member(organizations, "lead") as (connection, _):
        revisions = connection.execute(
            select(ScopeRevision.id, ScopeRevision.rules_hash).where(
                ScopeRevision.engagement_id == engagement
            )
        ).all()
    assert [(row.id, row.rules_hash) for row in revisions] == [
        (UUID(first["id"]), first["rules_hash"])
    ]

    assets, _, _ = inventory(organizations, engagement)
    outside = assets["198.51.100.20"].id
    with as_member(organizations, "lead") as (connection, _):
        # A caller cannot choose the outcome: the database recomputes or refuses it.
        connection.execute(
            update(Asset).where(Asset.id == outside).values(scope_status="in_scope")
        )
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(Asset)
                .where(Asset.id == outside)
                .values(scope_status="in_scope", scope_review="not_required")
            )
        assert (
            connection.scalar(select(Asset.scope_status).where(Asset.id == outside))
            == "out_of_scope"
        )
        assert acknowledge_quarantine(connection, outside) is True
        assert acknowledge_quarantine(connection, outside) is False
        assert acknowledge_quarantine(connection, assets["192.0.2.10"].id) is False
        with pytest.raises(IntegrityError) as reopened, connection.begin_nested():
            connection.execute(
                update(Asset).where(Asset.id == outside).values(scope_review="pending")
            )
        assert reopened.value.orig.sqlstate == "23514"
    assert statuses(organizations, engagement)["198.51.100.20"] == (
        "out_of_scope",
        "acknowledged",
    )

    # Only a human-approved scope change moves an asset, and review restarts.
    wider = revise(2, targets=SCOPE_TARGETS + ("198.51.100.20",))
    assert decide(upload_client, headers, wider, "approval").status_code == 200
    assert statuses(organizations, engagement)["198.51.100.20"] == (
        "in_scope",
        "not_required",
    )
    assert decide(upload_client, headers, wider, "revocation").status_code == 200
    assert set(statuses(organizations, engagement).values()) == {
        ("unscoped", "pending")
    }


def test_evidence_imported_before_scope_approval_stays_unscoped(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "pre-scope", SCOPE_TARGETS
    )
    draft = revise(1)
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    assert set(statuses(organizations, engagement).values()) == {
        ("unscoped", "pending")
    }
    assert decide(upload_client, headers, draft, "approval").status_code == 200
    assert statuses(organizations, engagement)["192.0.2.10"] == (
        "in_scope",
        "not_required",
    )


SCANNER_FIXTURES = {
    "nessus_v2": (
        ROOT_DIR / "fixtures/nessus/v1/imports/nessus-scan.nessus"
    ).read_bytes(),
    "greenbone_xml": (
        ROOT_DIR / "fixtures/greenbone/v1/imports/greenbone-report.xml"
    ).read_bytes(),
}


@pytest.mark.parametrize(
    ("adapter", "observations", "aliases", "sample", "locator"),
    [
        (
            "nessus_v2",
            7,
            2,
            "192.0.2.10-tcp-443-900001",
            "/NessusClientData_v2/Report/ReportHost[1]/ReportItem[3]",
        ),
        (
            "greenbone_xml",
            5,
            3,
            "192.0.2.10-tcp-443-1.3.6.1.4.1.25623.1.0.900001",
            "/report/results/result[1]",
        ),
    ],
)
def test_m8_01_scanner_reports_import_with_provenance_and_scope(
    upload_client,
    organizations,
    artifact_store,
    adapter,
    observations,
    aliases,
    sample,
    locator,
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, f"m8-{adapter}", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    revision = revise(1)
    assert decide(upload_client, headers, revision, "approval").status_code == 200
    data = SCANNER_FIXTURES[adapter]
    artifact = uploaded(upload_client, headers, engagement, data, "application/xml")
    response = run_import(upload_client, headers, artifact, adapter)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "artifact_id": artifact,
        "state": "accepted",
        "adapter": adapter,
        "assets": 4,
        "observations": observations,
        "aliases": aliases,
        "reason": None,
        "complete": True,
    }
    # Scope comes from the approved revision; the import changes nothing about it.
    assert statuses(organizations, engagement) == {
        "192.0.2.10": ("in_scope", "not_required"),
        "192.0.2.11": ("excluded", "pending"),
        "198.51.100.20": ("out_of_scope", "pending"),
        "2001:db8::20": ("in_scope", "not_required"),
    }
    with as_member(organizations, "lead") as (connection, _):
        hashes = (
            connection.execute(
                select(ScopeRevision.rules_hash).where(
                    ScopeRevision.engagement_id == engagement
                )
            )
            .scalars()
            .all()
        )
    assert hashes == [revision["rules_hash"]]

    assets, rows, _ = inventory(organizations, engagement)
    row = next(o for o in rows if o.source_observation_id == sample)
    assert row.artifact_id == UUID(artifact)
    assert row.asset_id == assets["192.0.2.10"].id
    assert row.parser == adapter and row.parser_version == "1"
    assert row.locator == locator
    assert row.attributes["scanner_severity"] == "medium"
    assert row.attributes["cves"][0] == "CVE-2026-0001"
    assert all("CANARY" not in json.dumps(o.attributes) for o in rows)
    host_level = [o for o in rows if o.port == 0]
    assert host_level and all(o.protocol == "ip" for o in host_level)

    # The same report again reuses every asset and keeps both provenances.
    again = uploaded(upload_client, headers, engagement, data, "application/xml")
    assert run_import(upload_client, headers, again, adapter).status_code == 200
    assets_after, rows_after, _ = inventory(organizations, engagement)
    assert {k: v.id for k, v in assets_after.items()} == {
        k: v.id for k, v in assets.items()
    }
    assert len(rows_after) == 2 * observations
    assert {o.artifact_id for o in rows_after} == {UUID(artifact), UUID(again)}


def test_m8_01_unfinished_scanner_report_imports_as_incomplete(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(upload_client, organizations, "m8-stop")
    stopped = SCANNER_FIXTURES["greenbone_xml"].replace(
        b"<scan_run_status>Done<", b"<scan_run_status>Stopped<"
    )
    artifact = uploaded(upload_client, headers, engagement, stopped, "application/xml")
    response = run_import(upload_client, headers, artifact, "greenbone_xml")
    assert response.status_code == 200, response.text
    assert response.json()["complete"] is False
    # A Nessus file offered to the Greenbone adapter is refused, never guessed at;
    # it stays quarantined so the right adapter can still import it (P-09).
    wrong = uploaded(
        upload_client,
        headers,
        engagement,
        SCANNER_FIXTURES["nessus_v2"],
        "application/xml",
    )
    refused = run_import(upload_client, headers, wrong, "greenbone_xml")
    assert refused.json()["state"] == "quarantined"
    assert refused.json()["reason"] == "unsupported: not_greenbone_xml"


CROSS_CHECK = [
    "192.0.2.0",
    "192.0.2.1",
    "192.0.2.10",
    "192.0.2.11",
    "192.0.2.12",
    "192.0.2.15",
    "192.0.2.16",
    "192.0.2.255",
    "198.51.100.20",
    "10.0.0.1",
    "2001:db8::20",
    "2001:db8::21",
    "2001:db8::1",
    "::ffff:c000:20a",
    "203.0.113.5",
    "127.0.0.1",
    "::1",
    "0.0.0.0",
]


def test_database_classification_matches_the_policy_engine(client, organizations):
    headers = draft_session(client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        client, headers, "cross-check", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    revision = revise(1)
    assert decide(client, headers, revision, "approval").status_code == 200
    with as_member(organizations, "lead") as (connection, _):
        scope = authorized_scope(connection, engagement)
        context = ScopeContext.from_snapshot(
            organizations.org, engagement, scope.revision, scope.rules
        )
        for address in CROSS_CHECK:
            database = connection.execute(
                text("SELECT status FROM sentinel.asset_scope_status(:e, :a)"),
                {"e": engagement, "a": address},
            ).scalar_one()
            reasons = evaluate(
                PolicyRequest(
                    action="parse_fixture",
                    actor_org_id=organizations.org,
                    actor_role=MembershipRole.LEAD,
                    engagement_org_id=organizations.org,
                    engagement_id=engagement,
                    targets=(address,),
                ),
                context,
                global_stop=False,
            ).reasons
            if Reason.INVALID_TARGET in reasons:
                expected = "out_of_scope"
            elif Reason.TARGET_EXCLUDED in reasons:
                expected = "excluded"
            elif Reason.TARGET_OUT_OF_SCOPE in reasons:
                expected = "out_of_scope"
            else:
                expected = "in_scope"
            assert database == expected, address


# --- M2-12 immutable originals and derived records -------------------------


def test_import_keeps_original_bytes_and_links_normalized_output(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(upload_client, organizations, "derived")
    original_id = uploaded(
        upload_client, headers, engagement, NMAP_FIXTURE, "application/xml"
    )
    assert (
        run_import(upload_client, headers, original_id, "nmap_xml").status_code == 200
    )

    with as_member(organizations, "lead") as (connection, _):
        original, original_bytes = read_artifact(
            connection, artifact_store, UUID(original_id)
        )
        link = connection.execute(
            select(ArtifactDerivative).where(
                ArtifactDerivative.original_artifact_id == UUID(original_id)
            )
        ).one()
        derived, derived_bytes = read_artifact(
            connection, artifact_store, link.derived_artifact_id
        )
    upload_hash = hashlib.sha256(NMAP_FIXTURE).hexdigest()
    assert original_bytes == NMAP_FIXTURE
    assert original.sha256 == upload_hash == link.original_sha256
    assert hashlib.sha256(
        (artifact_store.root / original.object_key).read_bytes()
    ).hexdigest() == (upload_hash)
    assert original.state is ArtifactState.ACCEPTED
    assert (link.tool, link.tool_version, link.reason) == (
        "nmap_xml",
        "1",
        "normalized_output",
    )
    assert derived.source is ArtifactSource.DERIVED
    assert derived.media_type == "application/json"
    assert derived.state is ArtifactState.ACCEPTED
    assert derived.classification == original.classification
    output = json.loads(derived_bytes)
    assert output == sandbox_runner("nmap_xml", NMAP_FIXTURE)["output"]
    assert output["input_sha256"] == upload_hash


def test_derivative_links_cannot_be_forged_or_changed(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, "derived-lock"
    )
    original_id = uploaded(
        upload_client, headers, engagement, NMAP_FIXTURE, "application/xml"
    )
    other_id = uploaded(upload_client, headers, engagement, b"note", "text/plain")
    assert (
        run_import(upload_client, headers, original_id, "nmap_xml").status_code == 200
    )
    lead = organizations.people["lead"]
    with as_member(organizations, "lead") as (connection, _):
        link = connection.execute(select(ArtifactDerivative)).all()[-1]
        base = {
            "org_id": organizations.org,
            "engagement_id": engagement,
            "tool": "forger",
            "tool_version": "1",
            "reason": "redaction",
            "created_by": lead,
        }
        for values in (
            # Wrong original hash.
            {
                "original_artifact_id": UUID(original_id),
                "derived_artifact_id": UUID(other_id),
                "original_sha256": "0" * 64,
            },
            # A non-derived artifact presented as a derivative.
            {
                "original_artifact_id": UUID(original_id),
                "derived_artifact_id": UUID(other_id),
                "original_sha256": hashlib.sha256(NMAP_FIXTURE).hexdigest(),
            },
        ):
            with pytest.raises(ProgrammingError) as forged, connection.begin_nested():
                connection.execute(insert(ArtifactDerivative).values(**base, **values))
            assert forged.value.orig.sqlstate == "42501"
        for statement in (
            update(ArtifactDerivative).values(tool="edited"),
            delete(ArtifactDerivative),
        ):
            with pytest.raises(ProgrammingError), connection.begin_nested():
                connection.execute(statement)
    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(ArtifactDerivative)
                .where(ArtifactDerivative.id == link.id)
                .values(original_sha256="f" * 64)
            )


def test_original_changed_during_parsing_aborts_the_whole_import(
    organizations, artifact_store
):
    holder = {}

    def tampering_runner(parser, data):
        result = sandbox_runner(parser, data)
        path = artifact_store.root / holder["key"]
        path.write_bytes(path.read_bytes() + b"<!-- changed -->")
        return result

    with make_client(organizations, artifact_store, tampering_runner) as client:
        engagement, _, headers = approved_scope(client, organizations, "derived-race")
        artifact = uploaded(
            client, headers, engagement, NMAP_FIXTURE, "application/xml"
        )
        with as_member(organizations, "lead") as (connection, _):
            holder["key"] = connection.scalar(
                select(Artifact.object_key).where(Artifact.id == UUID(artifact))
            )
        response = run_import(client, headers, artifact, "nmap_xml")
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "artifact_integrity_failure"
        assert client.get(f"/v1/artifacts/{artifact}", headers=headers).json()[
            "state"
        ] == ("quarantined")
    assert inventory(organizations, engagement) == ({}, [], [])
    with as_member(organizations, "lead") as (connection, _):
        assert (
            connection.execute(
                select(ArtifactDerivative.id).where(
                    ArtifactDerivative.original_artifact_id == UUID(artifact)
                )
            ).all()
            == []
        )


# --- M2-13 redaction and restricted preview ---------------------------------


def test_redaction_masks_known_secrets_flags_ambiguity_and_keeps_original(
    upload_client, organizations, artifact_store
):
    from tests.test_redaction import AWS, BEARER, GITHUB, KEY_BODY, PEM, RANDOM

    engagement, _, headers = approved_scope(upload_client, organizations, "redaction")
    note = "\n".join(
        [
            "Observed on 192.0.2.10:443",
            f"AWS_ACCESS_KEY_ID={AWS}",
            f"token: {GITHUB}",
            PEM,
            f"Authorization: Bearer {BEARER}",
            "",  # The flagged line's block is hidden in the preview; the rest is shown.
            f"unknown blob {RANDOM}",
        ]
    )
    created = upload_client.post(
        f"/v1/engagements/{engagement}/notes", json={"text": note}, headers=headers
    )
    artifact_id = created.json()["id"]
    route = f"/v1/artifacts/{artifact_id}"
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}

    early = upload_client.get(route + "/preview", headers=plain)
    assert early.status_code == 409, early.text
    assert early.json()["detail"]["code"] == "redaction_required"

    response = upload_client.post(route + "/redactions", headers=plain)
    assert response.status_code == 200, response.text
    body = response.json()
    report = body["report"]
    assert (
        report["masked"] == 4 and report["flagged"] == 1 and report["ambiguous"] is True
    )
    assert {hit["kind"] for hit in report["hits"]} == {
        "aws_access_key_id",
        "github_token",
        "private_key",
        "authorization_header",
        "high_entropy_string",
    }
    for secret in (AWS, GITHUB, KEY_BODY, BEARER, RANDOM):
        assert secret not in response.text
    assert upload_client.post(route + "/redactions", headers=plain).json() == body

    preview = upload_client.get(route + "/preview", headers=plain)
    assert preview.status_code == 200
    content = preview.json()["content"]
    for secret in (AWS, GITHUB, KEY_BODY, BEARER, RANDOM):
        assert secret not in preview.text
    assert "Observed on 192.0.2.10:443" in content
    # The flagged random blob's whole line is hidden in the preview.
    assert "[REDACTED:private_key]" in content
    # Only the random blob is flagged, where it stands: it is replaced in place.
    assert "unknown blob [FLAGGED:review]" in content
    assert preview.json()["withheld"] is False
    assert preview.json()["ambiguous"] is True and preview.json()["truncated"] is False

    with as_member(organizations, "lead") as (connection, _):
        original, original_bytes = read_artifact(
            connection, artifact_store, UUID(artifact_id)
        )
        derived, derived_bytes = read_artifact(
            connection, artifact_store, UUID(body["derived_id"])
        )
        link = connection.execute(
            select(ArtifactDerivative).where(
                ArtifactDerivative.derived_artifact_id == UUID(body["derived_id"])
            )
        ).one()
    assert original_bytes == note.encode()
    assert (
        original.sha256
        == hashlib.sha256(note.encode()).hexdigest()
        == link.original_sha256
    )
    assert (link.reason, link.tool, link.details["ambiguous"]) == (
        "redaction",
        "pn-redactor",
        True,
    )
    # The derived copy keeps the flagged string for the reviewer; only the preview hides it.
    assert RANDOM.encode() in derived_bytes and AWS.encode() not in derived_bytes
    assert derived.source is ArtifactSource.DERIVED

    events = audit_page(upload_client, organizations)
    redacted = [e for e in events if e["action"] == "artifact.redacted"]
    assert len(redacted) == 1
    assert all(
        secret not in json.dumps(events) for secret in (AWS, GITHUB, BEARER, RANDOM)
    )


def test_redaction_refuses_unsupported_derived_and_unauthorized_requests(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, "redaction-guard"
    )
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    image = uploaded(upload_client, headers, engagement, PNG_WITH_TEXT, "image/png")
    result = upload_client.post(f"/v1/artifacts/{image}/redactions", headers=plain)
    assert result.status_code == 200
    assert result.json()["derived_id"] is None
    assert result.json()["report"]["unsupported"] == "binary_media_type"
    assert (
        upload_client.get(f"/v1/artifacts/{image}/preview", headers=plain).status_code
        == 409
    )

    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    with as_member(organizations, "lead") as (connection, _):
        derived = connection.scalar(
            select(ArtifactDerivative.derived_artifact_id).where(
                ArtifactDerivative.original_artifact_id == UUID(xml)
            )
        )
    assert (
        upload_client.post(
            f"/v1/artifacts/{derived}/redactions", headers=plain
        ).status_code
        == 404
    )
    with other_session(upload_client, organizations, "analyst") as analyst:
        plain_analyst = {k: v for k, v in analyst.items() if k != "Idempotency-Key"}
        assert (
            upload_client.post(
                f"/v1/artifacts/{xml}/redactions", headers=plain_analyst
            ).status_code
            == 403
        )
    foreign_lead(organizations)
    with other_session(upload_client, organizations, "foreign-lead") as foreign:
        own = {
            **{k: v for k, v in foreign.items() if k != "Idempotency-Key"},
            "X-Organization-ID": str(organizations.unrelated),
        }
        assert (
            upload_client.post(
                f"/v1/artifacts/{xml}/redactions", headers=own
            ).status_code
            == 404
        )
        assert (
            upload_client.get(f"/v1/artifacts/{xml}/preview", headers=own).status_code
            == 404
        )


# --- M2-14 artifact download -------------------------------------------------


def second_lead(organizations):
    with organizations.admin.begin() as connection:
        existing = connection.scalar(
            select(User.id).where(User.oidc_subject == "second-lead")
        )
        if existing is not None:
            return existing
        user = connection.scalar(
            insert(User)
            .values(
                oidc_issuer=ISSUER,
                oidc_subject="second-lead",
                display_name="Second lead",
            )
            .returning(User.id)
        )
        connection.execute(
            insert(Membership).values(
                org_id=organizations.org, user_id=user, role=MembershipRole.LEAD
            )
        )
        return user


def test_download_is_single_use_user_bound_and_never_rendered(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(upload_client, organizations, "download")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    data = b"<svg onload=alert(1)>synthetic</svg>"
    artifact = uploaded(upload_client, headers, engagement, data, "text/plain")

    granted = upload_client.post(
        f"/v1/artifacts/{artifact}/download-grants", headers=plain
    )
    assert granted.status_code == 201, granted.text
    url = granted.json()["url"]
    assert granted.json()["sha256"] == hashlib.sha256(data).hexdigest()
    response = upload_client.get(url)
    assert response.status_code == 200
    assert response.content == data
    assert response.headers["content-type"] == "application/octet-stream"
    assert (
        response.headers["content-disposition"]
        == f'attachment; filename="artifact-{artifact}"'
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in response.headers["content-security-policy"]
    assert response.headers["x-artifact-sha256"] == hashlib.sha256(data).hexdigest()
    assert response.headers["cache-control"] == "no-store"

    replay = upload_client.get(url)
    assert replay.status_code == 410
    assert replay.json()["detail"]["code"] == "grant_used"
    actions = [e["action"] for e in audit_page(upload_client, organizations)]
    assert actions.count("artifact.downloaded") >= 1


def test_download_denies_expired_other_user_other_tenant_and_forged_tokens(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, "download-deny"
    )
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    artifact = uploaded(upload_client, headers, engagement, b"evidence", "text/plain")

    with as_member(organizations, "lead") as (connection, _):
        token, _ = create_grant(
            connection,
            org_id=organizations.org,
            artifact_id=UUID(artifact),
            user=organizations.people["lead"],
            lifetime=timedelta(seconds=1),
        )
    time.sleep(1.5)
    expired = upload_client.get(f"/v1/artifact-downloads/{token}")
    assert expired.status_code == 410
    assert expired.json()["detail"]["code"] == "grant_expired"

    url = upload_client.post(
        f"/v1/artifacts/{artifact}/download-grants", headers=plain
    ).json()["url"]
    second_lead(organizations)
    with other_session(upload_client, organizations, "second-lead"):
        assert upload_client.get(url).status_code == 404
    foreign_lead(organizations)
    with other_session(upload_client, organizations, "foreign-lead"):
        assert upload_client.get(url).status_code == 404
        swapped = url.replace(str(organizations.org), str(organizations.unrelated))
        assert upload_client.get(swapped).status_code == 404
    for forged in (
        "not-a-token",
        url.rsplit("/", 1)[1][:-1] + ("B" if url.endswith("A") else "A"),
        "../../etc/passwd",
    ):
        assert upload_client.get(f"/v1/artifact-downloads/{forged}").status_code == 404

    # A failed integrity check consumes nothing; the same grant works once fixed.
    with as_member(organizations, "lead") as (connection, _):
        key = connection.scalar(
            select(Artifact.object_key).where(Artifact.id == UUID(artifact))
        )
    path = artifact_store.root / key
    path.write_bytes(b"tampered")
    assert upload_client.get(url).status_code == 409
    path.write_bytes(b"evidence")
    assert upload_client.get(url).content == b"evidence"

    with other_session(upload_client, organizations, "analyst") as analyst:
        plain_analyst = {k: v for k, v in analyst.items() if k != "Idempotency-Key"}
        assert (
            upload_client.post(
                f"/v1/artifacts/{artifact}/download-grants", headers=plain_analyst
            ).status_code
            == 403
        )
    upload_client.cookies.clear()
    assert upload_client.get(url).status_code == 401

    with as_member(organizations, "lead") as (connection, _):
        for statement in (
            update(DownloadGrant).values(used_at=None),
            update(DownloadGrant).values(expires_at=datetime(2099, 1, 1, tzinfo=UTC)),
            delete(DownloadGrant),
        ):
            with (
                pytest.raises((ProgrammingError, IntegrityError)),
                connection.begin_nested(),
            ):
                connection.execute(statement)


# --- Independent review regressions (R1-R7) ----------------------------------


def test_r1_only_reviewers_decide_and_unrelated_leads_cannot_see_approvals(
    client, organizations
):
    engagement, _, _ = approved_scope(client, organizations, "r1")
    pending = request_export(organizations, engagement, "r1")
    second_lead(organizations)
    with tenant_transaction(
        organizations.runtime, second_lead(organizations), organizations.org
    ) as (connection, _):
        assert get_approval(connection, pending.id) is None
        changed = connection.execute(
            update(Approval)
            .where(Approval.id == pending.id)
            .values(status="granted", decided_by=second_lead(organizations), reason="x")
        )
        assert changed.rowcount == 0
    assert (
        decide_approval_route(
            client, organizations, "second-lead", pending.id
        ).status_code
        == 403
    )
    assert (
        decide_approval_route(client, organizations, "reviewer", pending.id).status_code
        == 200
    )


def test_r2_hex_only_hostnames_in_scope_do_not_break_approval_or_import(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client,
        headers,
        "r2",
        ("192.0.2.0/28", "cafe.de", "dead.beef", "https://bad.de/x"),
        ("face.de",),
    )
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    revision = revise(1)
    assert decide(upload_client, headers, revision, "approval").status_code == 200
    assert statuses(organizations, engagement)["192.0.2.10"] == (
        "in_scope",
        "not_required",
    )
    assert statuses(organizations, engagement)["198.51.100.20"][0] == "out_of_scope"
    second = uploaded(upload_client, headers, engagement, DUAL_STACK, "application/xml")
    assert run_import(upload_client, headers, second, "nmap_xml").status_code == 200


def test_r3_scope_status_follows_the_clock_at_read_time(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "r3", ("192.0.2.0/28",)
    )
    now = datetime.now(UTC)
    route = f"/v1/engagements/{engagement}/scope-revisions"
    short = upload_client.post(
        route,
        json={
            "authorization_reference": "SYNTHETIC",
            "emergency_contact": "Synthetic lead",
            "client_authorizer": "Synthetic client CISO",
            "authorization_signed_at": "2026-11-01T00:00:00Z",
            "starts_at": iso(now - timedelta(minutes=1)),
            "expires_at": iso(now + timedelta(seconds=3)),
            "targets": ["192.0.2.0/28"],
            "allowed_activities": ["evidence_import"],
            "retention_days": 1,
        },
        headers={**headers, "Idempotency-Key": "r3-short"},
    ).json()
    assert decide(upload_client, headers, short, "approval").status_code == 200
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200

    def effective(address):
        with as_member(organizations, "lead") as (connection, _):
            row = connection.execute(
                select(
                    Asset.scope_status,
                    Asset.scope_valid_from,
                    Asset.scope_valid_until,
                    func.sentinel.effective_scope_status(
                        Asset.scope_status,
                        Asset.scope_valid_from,
                        Asset.scope_valid_until,
                    ).label("effective"),
                    func.now().label("now"),
                ).where(
                    Asset.engagement_id == engagement,
                    Asset.canonical_identifier == address,
                )
            ).one()
        python = effective_scope_status(
            row.scope_status, row.scope_valid_from, row.scope_valid_until, row.now
        )
        assert python == row.effective
        return row.scope_status, row.effective

    assert effective("192.0.2.10") == ("in_scope", "in_scope")
    time.sleep(3.5)
    assert effective("192.0.2.10") == ("in_scope", "unscoped")
    assert effective("198.51.100.20") == ("out_of_scope", "unscoped")


ZONED = b"""<?xml version="1.0"?>
<nmaprun scanner="nmap" version="7.95" start="1768471200">
<host><status state="up"/><address addr="fe80::1%eth0" addrtype="ipv6"/></host>
</nmaprun>"""


def test_r4_ipv6_zone_ids_are_rejected_everywhere(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(upload_client, organizations, "r4")
    zoned = uploaded(upload_client, headers, engagement, ZONED, "application/xml")
    response = run_import(upload_client, headers, zoned, "nmap_xml")
    assert response.status_code == 200
    assert response.json()["state"] == "rejected"
    assert (
        response.json()["reason"]
        == "invalid_input: invalid_address at /nmaprun/host[1]"
    )
    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError) as constraint, connection.begin_nested():
            connection.execute(
                insert(Asset).values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    asset_type="ip",
                    canonical_identifier="fe80::1%eth0",
                )
            )
        assert constraint.value.orig.sqlstate == "23514"


def test_r5_stop_waits_for_an_in_flight_authorized_write(client, organizations):
    engagement, _, headers = approved_scope(client, organizations, "r5")
    timeline = []
    held = threading.Event()
    release = threading.Event()

    def in_flight():
        with as_member(organizations, "lead") as (connection, _):
            authorized_scope(connection, engagement, lock=True)
            held.set()
            release.wait(5)
            timeline.append("write committed")

    worker = threading.Thread(target=in_flight)
    worker.start()
    assert held.wait(5)

    def stop():
        response = client.post(
            f"/v1/engagements/{engagement}/stop", json={"reason": "r5"}, headers=headers
        )
        timeline.append(f"stop {response.status_code}")

    stopper = threading.Thread(target=stop)
    stopper.start()
    time.sleep(1.0)
    assert timeline == []  # The stop is waiting for the authorized transaction.
    release.set()
    worker.join(5)
    stopper.join(5)
    assert timeline == ["write committed", "stop 200"]


def test_r7_provenance_needs_an_import_in_progress_and_server_timestamps(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(upload_client, organizations, "r7")
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    with as_member(organizations, "lead") as (connection, _):
        asset = (
            connection.execute(
                select(Asset.id).where(Asset.engagement_id == engagement)
            )
            .scalars()
            .first()
        )
        row = {
            "org_id": organizations.org,
            "engagement_id": engagement,
            "artifact_id": UUID(xml),
            "asset_id": asset,
            "source_observation_id": "forged",
            "parser": "nmap_xml",
            "parser_version": "1",
            "protocol": "tcp",
            "port": 1,
            "locator": "/forged",
        }
        with pytest.raises(ProgrammingError) as accepted, connection.begin_nested():
            connection.execute(insert(ObservationRow).values(**row))
        assert accepted.value.orig.sqlstate == "42501"
        with pytest.raises(ProgrammingError) as backdated, connection.begin_nested():
            connection.execute(
                insert(ObservationRow).values(
                    **row, created_at=datetime(2000, 1, 1, tzinfo=UTC)
                )
            )
        assert backdated.value.orig.sqlstate == "42501"


# --- M2-15 parser errors and retries -----------------------------------------

UNFINISHED_SCAN = NMAP_FIXTURE.split(b"<runstats>")[0] + b"</nmaprun>\n"
FAILED_SCAN = NMAP_FIXTURE.replace(b'exit="success"', b'exit="error"')


def attempts(organizations, artifact):
    with as_member(organizations, "lead") as (connection, _):
        return connection.scalars(
            select(ImportAttempt.outcome)
            .where(ImportAttempt.artifact_id == UUID(artifact))
            .order_by(ImportAttempt.created_at)
        ).all()


@pytest.mark.parametrize(
    "data",
    [
        NMAP_FIXTURE[: len(NMAP_FIXTURE) // 2],
        NMAP_FIXTURE[:-30],
        NMAP_FIXTURE.replace(b"</nmaprun>", b""),
    ],
    ids=["half", "tail-cut", "unclosed-root"],
)
def test_truncated_nmap_is_rejected_never_complete(
    upload_client, organizations, artifact_store, data
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, f"truncated-{len(data)}"
    )
    artifact = uploaded(upload_client, headers, engagement, data, "application/xml")
    response = run_import(upload_client, headers, artifact, "nmap_xml")
    assert response.json()["state"] == "rejected"
    assert response.json()["complete"] is False
    assert response.json()["reason"] == "invalid_input: invalid_xml"
    assert attempts(organizations, artifact) == ["invalid_input"]
    assert inventory(organizations, engagement) == ({}, [], [])


def test_truncated_synthetic_json_is_rejected(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, "truncated-json"
    )
    data = SYNTHETIC_FIXTURE[:-40]
    response = upload(upload_client, headers, engagement, data, "application/json")
    assert response.status_code == 422  # Refused at the door: not valid JSON.
    assert response.json()["detail"]["code"] == "invalid_json"


@pytest.mark.parametrize(
    ("data", "detail"),
    [(UNFINISHED_SCAN, "unfinished"), (FAILED_SCAN, "failed-exit")],
)
def test_well_formed_but_unfinished_scans_are_marked_incomplete(
    upload_client, organizations, artifact_store, data, detail
):
    engagement, _, headers = approved_scope(
        upload_client, organizations, f"partial-{detail}"
    )
    artifact = uploaded(upload_client, headers, engagement, data, "application/xml")
    response = run_import(upload_client, headers, artifact, "nmap_xml")
    body = response.json()
    assert body["state"] == "accepted"
    assert body["complete"] is False
    assert body["reason"] == "incomplete_source"
    assert attempts(organizations, artifact) == ["incomplete"]
    imported = [
        e
        for e in audit_page(upload_client, organizations)
        if e["action"] == "artifact.imported" and e["object_id"] == artifact
    ]
    assert "INCOMPLETE source" in imported[0]["reason"]


def test_transient_failures_retry_then_stop_at_the_limit(organizations, artifact_store):
    outcomes = iter(
        [
            {"status": "timeout", "error": "parser exceeded its time limit"},
            {"status": "failed", "error": "parser failed"},
            "unavailable",
            "real",
        ]
    )

    def flaky(parser, data):
        outcome = next(outcomes)
        if outcome == "unavailable":
            raise ParseJobError("worker down")
        if outcome == "real":
            return sandbox_runner(parser, data)
        return outcome

    with make_client(organizations, artifact_store, flaky) as client:
        engagement, _, headers = approved_scope(client, organizations, "retry-ok")
        artifact = uploaded(
            client, headers, engagement, NMAP_FIXTURE, "application/xml"
        )
        first = run_import(client, headers, artifact, "nmap_xml").json()
        assert first["state"] == "quarantined"
        assert first["reason"] == "retryable timeout: parser exceeded its time limit"
        assert first["complete"] is False
        assert (
            run_import(client, headers, artifact, "nmap_xml").json()["state"]
            == "quarantined"
        )
        assert run_import(client, headers, artifact, "nmap_xml").status_code == 503
        final = run_import(client, headers, artifact, "nmap_xml").json()
        assert final["state"] == "accepted" and final["complete"] is True
    assert attempts(organizations, artifact) == [
        "timeout",
        "failed",
        "unavailable",
        "completed",
    ]

    def always_timeout(parser, data):
        return {"status": "timeout", "error": "parser exceeded its time limit"}

    with make_client(organizations, artifact_store, always_timeout) as client:
        engagement, _, headers = approved_scope(client, organizations, "retry-limit")
        artifact = uploaded(
            client, headers, engagement, NMAP_FIXTURE, "application/xml"
        )
        states = [
            run_import(client, headers, artifact, "nmap_xml").json() for _ in range(3)
        ]
        assert [s["state"] for s in states] == [
            "quarantined",
            "quarantined",
            "rejected",
        ]
        assert states[-1]["reason"].startswith("retry_limit_reached after 3 attempts")
        again = run_import(client, headers, artifact, "nmap_xml")
        assert again.status_code == 409
        assert again.json()["detail"]["code"] == "artifact_rejected"
    assert attempts(organizations, artifact) == [
        "timeout",
        "timeout",
        "timeout",
        "retry_limit",
    ]
    assert inventory(organizations, engagement) == ({}, [], [])

    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(update(ImportAttempt).values(outcome="completed"))


# --- M2-16 inventory API -------------------------------------------------------


def test_inventory_list_paginates_filters_and_shows_source_times(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "inventory-api", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    assert decide(upload_client, headers, revise(1), "approval").status_code == 200
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    route = f"/v1/engagements/{engagement}/assets"

    def listing(**params):
        response = upload_client.get(route, params=params, headers=plain)
        assert response.status_code == 200, response.text
        return response.json()

    everything = listing()
    assert {item["canonical_identifier"] for item in everything["items"]} == {
        "192.0.2.10",
        "192.0.2.11",
        "198.51.100.20",
        "2001:db8::20",
    }
    assert everything["next_after"] is None

    pages, after = [], None
    while True:
        page = listing(limit=1, **({"after": after} if after else {}))
        pages.extend(item["id"] for item in page["items"])
        after = page["next_after"]
        if after is None:
            break
    assert pages == sorted(pages) and len(set(pages)) == 4

    def ips(**params):
        return sorted(
            item["canonical_identifier"] for item in listing(**params)["items"]
        )

    assert ips(scope="in_scope") == ["192.0.2.10", "2001:db8::20"]
    assert ips(scope="out_of_scope") == ["198.51.100.20"]
    assert ips(scope="excluded") == ["192.0.2.11"]
    assert ips(review="pending") == ["192.0.2.11", "198.51.100.20"]
    assert ips(port=443) == ["192.0.2.10", "2001:db8::20"]
    assert ips(port=443, protocol="udp") == []
    assert ips(port=161, protocol="udp") == ["192.0.2.10"]
    for bad in (
        {"scope": "everything"},
        {"limit": 500},
        {"port": 70000},
        {"after": "x"},
    ):
        assert upload_client.get(route, params=bad, headers=plain).status_code == 422

    host = next(
        i for i in everything["items"] if i["canonical_identifier"] == "192.0.2.10"
    )
    assert host["service_count"] == 3
    assert host["first_seen"] == host["last_seen"] == "2026-01-15T10:00:01Z"
    detail = upload_client.get(f"/v1/assets/{host['id']}", headers=plain).json()
    assert [(s["protocol"], s["port"]) for s in detail["services"]] == [
        ("tcp", 22),
        ("tcp", 443),
        ("udp", 161),
    ]
    https = detail["services"][1]
    assert https["labels"][0]["product"] == "Example Gateway"
    observation = https["observations"][0]
    assert observation["artifact_id"] == xml
    assert observation["observed_at"] == "2026-01-15T10:00:01Z"
    assert observation["locator"] == "/nmaprun/host[1]/ports/port[2]"
    assert (observation["parser"], observation["parser_version"]) == ("nmap_xml", "1")
    assert https["current_observation_id"] == observation["id"]
    assert {(a["alias_type"], a["alias"]) for a in detail["aliases"]} == {
        ("hostname", "gateway.example.test"),
        ("hostname", "gw.example.test"),
        ("mac", "00:00:5e:00:53:01"),
    }
    assert detail["scope_status"] == "in_scope" and detail["scope_revision_id"]


def test_scope_review_acknowledges_without_bringing_assets_into_scope(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "inventory-review", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    assert decide(upload_client, headers, revise(1), "approval").status_code == 200
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    items = upload_client.get(
        f"/v1/engagements/{engagement}/assets", headers=plain
    ).json()["items"]
    by_ip = {item["canonical_identifier"]: item["id"] for item in items}

    route = f"/v1/assets/{by_ip['198.51.100.20']}/scope-review"
    reviewed = upload_client.post(
        route, json={"decision": "acknowledged"}, headers=plain
    )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["scope_status"] == "out_of_scope"
    assert reviewed.json()["scope_review"] == "acknowledged"
    assert (
        upload_client.post(
            route, json={"decision": "acknowledged"}, headers=plain
        ).status_code
        == 409
    )
    in_scope = f"/v1/assets/{by_ip['192.0.2.10']}/scope-review"
    assert (
        upload_client.post(
            in_scope, json={"decision": "acknowledged"}, headers=plain
        ).status_code
        == 409
    )
    for bad in (
        {"decision": "in_scope"},
        {"decision": "acknowledged", "scope": "in_scope"},
    ):
        assert upload_client.post(route, json=bad, headers=plain).status_code == 422
    no_csrf = {k: v for k, v in plain.items() if k != "X-CSRF-Token"}
    assert (
        upload_client.post(
            route, json={"decision": "acknowledged"}, headers=no_csrf
        ).status_code
        == 403
    )
    actions = [e["action"] for e in audit_page(upload_client, organizations)]
    assert "asset.scope_review_acknowledged" in actions

    with other_session(upload_client, organizations, "analyst") as analyst:
        assert (
            upload_client.get(
                f"/v1/engagements/{engagement}/assets", headers=analyst
            ).status_code
            == 403
        )
    foreign_lead(organizations)
    with other_session(upload_client, organizations, "foreign-lead") as foreign:
        own = {**foreign, "X-Organization-ID": str(organizations.unrelated)}
        assert (
            upload_client.get(
                f"/v1/engagements/{engagement}/assets", headers=own
            ).status_code
            == 404
        )
        assert (
            upload_client.get(
                f"/v1/assets/{by_ip['192.0.2.10']}", headers=own
            ).status_code
            == 404
        )
    assert upload_client.get(f"/v1/assets/{uuid4()}", headers=plain).status_code == 404


# --- M2-17 G2 evidence gate with golden fixtures ------------------------------

NETWORK_DIR = ROOT_DIR / "fixtures/network/v1"
NMAP_DIR = ROOT_DIR / "fixtures/nmap/v1"


def manifest(directory):
    return {
        path: digest
        for digest, path in (
            line.split("  ", 1)
            for line in (directory / "SHA256SUMS").read_text().splitlines()
        )
    }


def test_g2_golden_fixtures_end_to_end(upload_client, organizations, artifact_store):
    headers = draft_session(upload_client, organizations, "lead")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    fixture_scope = json.loads((NETWORK_DIR / "engagement.json").read_text())
    engagement, revise = engagement_with_scope(
        upload_client, headers, "g2-golden", tuple(fixture_scope["scoped_targets"])
    )
    assert decide(upload_client, headers, revise(1), "approval").status_code == 200

    # 1. Synthetic network fixture: counts, duplicate observations, quarantine.
    summary_id = uploaded(
        upload_client, headers, engagement, SYNTHETIC_FIXTURE, "application/json"
    )
    imported = run_import(
        upload_client, headers, summary_id, "synthetic_network_v1"
    ).json()
    assert (imported["state"], imported["complete"]) == ("accepted", True)
    assert (imported["assets"], imported["observations"]) == (3, 4)

    expected = json.loads((NETWORK_DIR / "expected.json").read_text())
    listing = upload_client.get(
        f"/v1/engagements/{engagement}/assets", headers=plain
    ).json()["items"]
    by_ip = {item["canonical_identifier"]: item for item in listing}
    for asset in expected["inventory"]:
        item = by_ip[asset["asset"]]
        assert item["scope_status"] == "in_scope"
        detail = upload_client.get(f"/v1/assets/{item['id']}", headers=plain).json()
        for service in asset["services"]:
            (match,) = [
                s
                for s in detail["services"]
                if (s["protocol"], s["port"]) == (service["protocol"], service["port"])
            ]
            assert sorted(
                o["source_observation_id"] for o in match["observations"]
            ) == sorted(service["observations"])
    (quarantined,) = expected["quarantined"]
    outside = by_ip["198.51.100.20"]
    assert (outside["scope_status"], outside["scope_review"]) == (
        "out_of_scope",
        "pending",
    )
    outside_detail = upload_client.get(
        f"/v1/assets/{outside['id']}", headers=plain
    ).json()
    assert (
        outside_detail["services"][0]["observations"][0]["source_observation_id"]
        == (quarantined["observation_id"])
    )

    # 2. The fixture's rejected artifact is rejected, visibly, with its reason.
    (rejected,) = expected["rejected"]
    bad_id = uploaded(
        upload_client,
        headers,
        engagement,
        (NETWORK_DIR / rejected["artifact"]).read_bytes(),
        "application/json",
    )
    failed = run_import(upload_client, headers, bad_id, "synthetic_network_v1").json()
    assert failed["state"] == "rejected" and rejected["reason"] in failed["reason"]
    metadata = upload_client.get(f"/v1/artifacts/{bad_id}", headers=plain).json()
    assert (
        metadata["state"] == "rejected"
        and rejected["reason"] in metadata["state_reason"]
    )
    assert attempts(organizations, bad_id) == ["invalid_input"]

    # 3. Nmap golden fixture: hosts and services match expected.json.
    nmap_expected = json.loads((NMAP_DIR / "expected.json").read_text())
    nmap_id = uploaded(
        upload_client, headers, engagement, NMAP_FIXTURE, "application/xml"
    )
    nmap = run_import(upload_client, headers, nmap_id, "nmap_xml").json()
    assert (nmap["state"], nmap["complete"], nmap["observations"]) == (
        "accepted",
        True,
        len(nmap_expected["observations"]),
    )
    services = set()
    for item in upload_client.get(
        f"/v1/engagements/{engagement}/assets", params={"limit": 200}, headers=plain
    ).json()["items"]:
        detail = upload_client.get(f"/v1/assets/{item['id']}", headers=plain).json()
        for service in detail["services"]:
            for observation in service["observations"]:
                if observation["artifact_id"] == nmap_id:
                    services.add(observation["source_observation_id"])
    assert services == {o["observation_id"] for o in nmap_expected["observations"]}

    # 4. Malformed input and oversized uploads are blocked; failures are visible.
    xxe = upload(
        upload_client,
        headers,
        engagement,
        b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>',
        "application/xml",
    )
    assert (
        xxe.status_code == 422
        and xxe.json()["detail"]["code"] == "xml_entity_declaration"
    )
    broken = uploaded(
        upload_client, headers, engagement, b"<nmaprun><host>", "application/xml"
    )
    broken_result = run_import(upload_client, headers, broken, "nmap_xml").json()
    assert broken_result["state"] == "rejected"
    assert broken_result["reason"] == "invalid_input: invalid_xml"
    oversized = upload(upload_client, headers, engagement, b"x" * 4097, "text/plain")
    assert oversized.status_code == 413
    actions = [e["action"] for e in audit_page(upload_client, organizations)]
    assert {"artifact.rejected", "artifact.import_failed", "artifact.imported"} <= set(
        actions
    )

    # 5. Original bytes are unchanged and match the pinned fixture manifests.
    pins = {
        summary_id: manifest(NETWORK_DIR)["imports/network-summary.json"],
        bad_id: manifest(NETWORK_DIR)["imports/invalid-port.json"],
        nmap_id: manifest(NMAP_DIR)["imports/nmap-scan.xml"],
    }
    with as_member(organizations, "lead") as (connection, _):
        for artifact_id, digest in pins.items():
            record, data = read_artifact(connection, artifact_store, UUID(artifact_id))
            assert record.sha256 == digest == hashlib.sha256(data).hexdigest()
            assert (
                hashlib.sha256(
                    (artifact_store.root / record.object_key).read_bytes()
                ).hexdigest()
                == digest
            )


# --- M3-03 methodology check status rules ------------------------------------


def checks_engagement(client, organizations, key, **scope):
    headers = draft_session(client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        client, headers, key, SCOPE_TARGETS, SCOPE_EXCLUSIONS, **scope
    )
    assert decide(client, headers, revise(1), "approval").status_code == 200
    xml = uploaded(client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(client, headers, xml, "nmap_xml").status_code == 200
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    return engagement, plain


def list_checks(client, plain, engagement, **params):
    response = client.get(
        f"/v1/engagements/{engagement}/checks", params=params, headers=plain
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_checks_are_planned_for_in_scope_targets_only_and_sync_is_idempotent(
    upload_client, organizations, artifact_store
):
    engagement, plain = checks_engagement(upload_client, organizations, "checks-plan")
    synced = upload_client.post(
        f"/v1/engagements/{engagement}/checks/sync", headers=plain
    )
    assert synced.status_code == 200, synced.text
    assert synced.json()["created"] == 12
    assert synced.json()["catalog"] == "pn-network-review 1.0.0"
    again = upload_client.post(
        f"/v1/engagements/{engagement}/checks/sync", headers=plain
    )
    assert again.json()["created"] == 0

    checks = list_checks(upload_client, plain, engagement)
    assert len(checks) == 12 and {c["status"] for c in checks} == {"pending"}
    assets = {
        item["id"]: item["canonical_identifier"]
        for item in upload_client.get(
            f"/v1/engagements/{engagement}/assets", headers=plain
        ).json()["items"]
    }
    targeted = {assets[c["asset_id"]] for c in checks if c["asset_id"]}
    assert targeted == {"192.0.2.10", "2001:db8::20"}  # Never out of scope or excluded.
    assert [c["check_id"] for c in checks if c["asset_id"] is None] == ["NET-SEG-001"]
    assert all(
        len(c["catalog_version"]) and c["check_version"] == "1.0.0" for c in checks
    )


def cite(client, plain, engagement, check):
    """Attach real evidence from the engagement's inventory to a methodology check."""
    items = client.get(f"/v1/engagements/{engagement}/assets", headers=plain).json()[
        "items"
    ]
    host = next(i for i in items if i["service_count"])
    service = client.get(f"/v1/assets/{host['id']}", headers=plain).json()["services"][
        0
    ]
    observation = service["observations"][0]
    response = client.post(
        f"/v1/checks/{check['id']}/evidence",
        json={
            "artifact_id": observation["artifact_id"],
            "observation_id": observation["id"],
            "locator": observation["locator"],
        },
        headers=plain,
    )
    assert response.status_code == 201, response.text
    return observation


def test_not_applicable_and_blocked_need_rationale_and_versions_prevent_lost_updates(
    upload_client, organizations, artifact_store
):
    engagement, plain = checks_engagement(upload_client, organizations, "checks-rules")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    checks = list_checks(upload_client, plain, engagement)
    first, second = checks[0], checks[1]

    def set_status(check, status, version, rationale=None, headers=plain):
        body = {"status": status, "version": version}
        if rationale is not None:
            body["rationale"] = rationale
        return upload_client.post(
            f"/v1/checks/{check['id']}/status", json=body, headers=headers
        )

    for status in ("not_applicable", "blocked"):
        missing = set_status(first, status, 1)
        assert missing.status_code == 422
        assert missing.json()["detail"]["code"] == "rationale_required"
        assert set_status(first, status, 1, "too short").status_code == 422

    blocked = set_status(first, "blocked", 1, "Host was offline during the window")
    assert blocked.status_code == 200, blocked.text
    assert blocked.json()["status"] == "blocked" and blocked.json()["version"] == 2
    assert blocked.json()["decided_by"] == str(organizations.people["lead"])
    assert blocked.json()["decided_at"] is not None
    uncited = set_status(checks[2], "pass", 1)
    assert uncited.status_code == 422
    assert uncited.json()["detail"]["code"] == "evidence_required"
    cite(upload_client, plain, engagement, first)
    stale = set_status(first, "pass", 1)
    assert (
        stale.status_code == 409 and stale.json()["detail"]["code"] == "stale_version"
    )
    assert set_status(first, "pass", 2).json()["status"] == "pass"
    reopened = set_status(first, "pending", 3).json()
    assert (reopened["decided_by"], reopened["decided_at"]) == (None, None)
    na = set_status(second, "not_applicable", 1, "Service is a lab decoy per client")
    assert na.json()["status"] == "not_applicable"
    assert (
        len(list_checks(upload_client, plain, engagement, status="not_applicable")) == 1
    )
    assert set_status({"id": uuid4()}, "pass", 1).status_code == 404
    assert (
        upload_client.post(
            f"/v1/checks/{first['id']}/status",
            json={"status": "confirmed", "version": 4},
            headers=plain,
        ).status_code
        == 422
    )

    with other_session(upload_client, organizations, "analyst") as analyst:
        assert set_status(first, "pass", 4, headers=analyst).status_code == 403
        assert (
            upload_client.get(
                f"/v1/engagements/{engagement}/checks", headers=analyst
            ).status_code
            == 403
        )
    foreign_lead(organizations)
    with other_session(upload_client, organizations, "foreign-lead") as foreign:
        own = {**foreign, "X-Organization-ID": str(organizations.unrelated)}
        assert set_status(first, "pass", 4, headers=own).status_code == 404
        assert (
            upload_client.get(
                f"/v1/engagements/{engagement}/checks", headers=own
            ).status_code
            == 404
        )

    check_id = UUID(first["id"])
    with as_member(organizations, "lead") as (connection, _):
        version = connection.scalar(
            select(MethodologyCheck.version).where(MethodologyCheck.id == check_id)
        )
        for values, code in (
            (
                {
                    "status": "not_applicable",
                    "decided_by": organizations.people["lead"],
                },
                "23514",
            ),
            ({"status": "pass", "decided_by": organizations.people["owner"]}, "42501"),
            ({"status": "pass", "decided_by": organizations.people["lead"]}, "40001"),
        ):
            with pytest.raises(Exception) as refused, connection.begin_nested():
                connection.execute(
                    update(MethodologyCheck)
                    .where(MethodologyCheck.id == check_id)
                    .values(**values, version=version + (0 if code == "40001" else 1))
                )
            assert refused.value.orig.sqlstate == code
        for statement in (
            update(MethodologyCheck).values(check_id="NET-XXX-999"),
            delete(MethodologyCheck),
        ):
            with pytest.raises(ProgrammingError), connection.begin_nested():
                connection.execute(statement)


def test_f5_global_stop_waits_for_an_in_flight_authorized_write(client, organizations):
    engagement, _, _ = approved_scope(client, organizations, "f5")
    timeline = []
    held = threading.Event()
    release = threading.Event()

    def in_flight():
        with as_member(organizations, "lead") as (connection, _):
            authorized_scope(connection, engagement, lock=True)
            held.set()
            release.wait(5)
            timeline.append("write committed")

    def operator_stop():
        with organizations.admin.begin() as connection:
            set_global_stop(connection, stopped=True, operator="f5", reason="Drill")
        timeline.append("global stop")

    worker = threading.Thread(target=in_flight)
    worker.start()
    assert held.wait(5)
    stopper = threading.Thread(target=operator_stop)
    stopper.start()
    try:
        time.sleep(1.0)
        assert timeline == []
        release.set()
        worker.join(5)
        stopper.join(5)
        assert timeline == ["write committed", "global stop"]
    finally:
        with organizations.admin.begin() as connection:
            set_global_stop(connection, stopped=False, operator="f5", reason="Done")


def test_m3_04_coverage_endpoint_counts_only_assessed_checks(
    upload_client, organizations, artifact_store
):
    engagement, plain = checks_engagement(upload_client, organizations, "coverage")
    route = f"/v1/engagements/{engagement}/coverage"
    empty = upload_client.get(route, headers=plain).json()
    assert empty["checks"]["completion"] == "N/A"
    assert empty["asset_completion"] == "0.0%" and empty["in_scope_assets"] == 2

    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    checks = list_checks(upload_client, plain, engagement)
    by_check = {}
    for check in checks:
        by_check.setdefault(check["check_id"], []).append(check)

    def set_status(check, status, rationale=None):
        if status in ("pass", "fail", "partial"):
            cite(upload_client, plain, engagement, check)
        body = {"status": status, "version": check["version"]}
        if rationale:
            body["rationale"] = rationale
        response = upload_client.post(
            f"/v1/checks/{check['id']}/status", json=body, headers=plain
        )
        assert response.status_code == 200, response.text

    set_status(by_check["NET-SEG-001"][0], "not_applicable", "Single flat test network")
    set_status(by_check["NET-PATCH-001"][0], "blocked", "Vendor advisory unavailable")
    inventory_checks = by_check["NET-INV-001"]
    set_status(inventory_checks[0], "pass")
    set_status(by_check["NET-TLS-001"][0], "fail")
    set_status(by_check["NET-EXP-001"][0], "partial")

    report = upload_client.get(route, headers=plain).json()
    assert report["checks"]["total"] == 12
    assert report["checks"]["applicable"] == 12  # N/A awaits reviewer approval
    assert report["checks"]["assessed"] == 2
    assert report["checks"]["completion"] == "16.6%"  # 2/12, rounded down
    assert report["checks"]["by_status"]["blocked"] == 1
    assert report["by_category"]["segmentation"]["completion"] == "0.0%"
    assert report["by_category"]["inventory"] == {
        "total": 2,
        "applicable": 2,
        "assessed": 1,
        "completion": "50.0%",
        "by_status": {
            "blocked": 0,
            "fail": 0,
            "inconclusive": 0,
            "not_applicable": 0,
            "partial": 0,
            "pass": 1,
            "pending": 1,
        },
    }
    assert report["in_scope_assets"] == 2
    assert report["assessed_assets"] in (1, 2)
    assert report["catalog"] == "pn-network-review 1.0.0"
    with other_session(upload_client, organizations, "analyst") as analyst:
        assert upload_client.get(route, headers=analyst).status_code == 403


# --- M3-05/M3-06 findings: tenant-scoped, never directly confirmed -----------


def finding_setup(client, organizations, key, **scope):
    engagement, plain = checks_engagement(client, organizations, key, **scope)
    items = client.get(f"/v1/engagements/{engagement}/assets", headers=plain).json()[
        "items"
    ]
    host = next(i for i in items if i["canonical_identifier"] == "192.0.2.10")
    detail = client.get(f"/v1/assets/{host['id']}", headers=plain).json()
    https = next(s for s in detail["services"] if s["port"] == 443)
    observation = https["observations"][0]
    return engagement, plain, host["id"], https["id"], observation


def draft_body(asset_id, service_id, observation, relation="supports", **extra):
    return {
        "title": "Legacy TLS protocol versions enabled",
        "category": "encryption",
        "summary": "The gateway accepts legacy TLS versions per the configuration evidence.",
        "instances": [{"asset_id": asset_id, "service_id": service_id}],
        "evidence": [
            {
                "artifact_id": observation["artifact_id"],
                "observation_id": observation["id"],
                "locator": observation["locator"],
                "relation": relation,
            }
        ],
        **extra,
    }


def test_drafts_are_candidates_and_cannot_request_confirmation(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "findings-draft"
    )
    route = f"/v1/engagements/{engagement}/findings"
    created = upload_client.post(
        route, json=draft_body(asset_id, service_id, observation), headers=plain
    )
    assert created.status_code == 201, created.text
    finding = created.json()
    assert (finding["status"], finding["origin"], finding["revision"]) == (
        "candidate",
        "analyst",
        1,
    )
    assert finding["instances"][0]["asset_id"] == asset_id
    assert finding["evidence"][0]["observation_id"] == observation["id"]
    assert (
        upload_client.get(created.headers["location"], headers=plain).json() == finding
    )

    weak = upload_client.post(
        route,
        json=draft_body(asset_id, service_id, observation, "context"),
        headers=plain,
    ).json()
    assert weak["status"] == "needs_evidence"
    for forged in (
        {"status": "confirmed"},
        {"origin": "rule"},
        {"reviewed_by": asset_id},
    ):
        response = upload_client.post(
            route,
            json=draft_body(asset_id, service_id, observation, **forged),
            headers=plain,
        )
        assert response.status_code == 422, forged
    listed = upload_client.get(
        route, params={"status": "candidate"}, headers=plain
    ).json()
    assert [f["id"] for f in listed] == [finding["id"]]

    finding_id = UUID(finding["id"])
    lead = organizations.people["lead"]
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(IntegrityError) as direct, connection.begin_nested():
            connection.execute(
                update(Finding)
                .where(Finding.id == finding_id)
                .values(status="confirmed", revision=2)
            )
        with pytest.raises(IntegrityError) as self_review, connection.begin_nested():
            connection.execute(
                update(Finding)
                .where(Finding.id == finding_id)
                .values(
                    status="confirmed",
                    reviewed_by=lead,
                    review_reason="Looks right to me, the author",
                    revision=2,
                )
            )
        assert self_review.value.orig.sqlstate == "23514"
    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError) as raw, connection.begin_nested():
            connection.execute(
                insert(Finding).values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    title="x",
                    category="encryption",
                    summary="x",
                    origin="model",
                    status="confirmed",
                    created_by=lead,
                )
            )
        assert raw.value.orig.sqlstate == "23514"
        reviewer = organizations.people["reviewer"]
        with pytest.raises(IntegrityError) as no_reason, connection.begin_nested():
            connection.execute(
                update(Finding)
                .where(Finding.id == UUID(weak["id"]))
                .values(
                    status="confirmed",
                    reviewed_by=reviewer,
                    review_reason="ok",
                    revision=3,
                )
            )
        assert no_reason.value.orig.sqlstate == "23514"
        with pytest.raises(IntegrityError) as no_support, connection.begin_nested():
            connection.execute(
                update(Finding)
                .where(Finding.id == UUID(weak["id"]))
                .values(
                    status="confirmed",
                    reviewed_by=reviewer,
                    review_reason="Configuration evidence reviewed",
                    revision=3,
                )
            )
        assert no_support.value.orig.sqlstate == "23514"
    assert direct.value.orig.sqlstate == "23514"


def test_findings_evidence_and_instances_are_tenant_and_engagement_scoped(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "findings-scope"
    )
    other, other_plain, other_asset, other_service, other_observation = finding_setup(
        upload_client, organizations, "findings-other"
    )
    plain = other_plain  # The second setup started a fresh session for the same lead.
    route = f"/v1/engagements/{engagement}/findings"
    cases = [
        draft_body(other_asset, None, observation),  # Asset from another engagement.
        draft_body(
            asset_id, other_service, observation
        ),  # Service from another engagement.
        draft_body(
            asset_id, service_id, other_observation
        ),  # Artifact from another engagement.
        {
            **draft_body(asset_id, service_id, observation),
            "evidence": [
                {
                    "artifact_id": observation["artifact_id"],
                    "observation_id": other_observation["id"],
                    "locator": other_observation["locator"],
                    "relation": "supports",
                }
            ],
        },  # Observation not from the cited artifact.
    ]
    for body in cases:
        response = upload_client.post(route, json=body, headers=plain)
        assert response.status_code == 422, body
        assert response.json()["detail"]["code"] == "reference_outside_engagement"

    finding = upload_client.post(
        route, json=draft_body(asset_id, service_id, observation), headers=plain
    ).json()
    foreign_lead(organizations)
    with other_session(upload_client, organizations, "foreign-lead") as foreign:
        own = {**foreign, "X-Organization-ID": str(organizations.unrelated)}
        assert (
            upload_client.get(f"/v1/findings/{finding['id']}", headers=own).status_code
            == 404
        )
        assert (
            upload_client.post(
                route, json=draft_body(asset_id, service_id, observation), headers=own
            ).status_code
            == 404
        )
    with tenant_transaction(
        organizations.runtime, foreign_lead(organizations), organizations.unrelated
    ) as (connection, _):
        for model in (Finding, FindingInstance, EvidenceLink):
            assert connection.execute(select(model.id)).all() == []
    with other_session(upload_client, organizations, "analyst") as analyst:
        assert (
            upload_client.get(
                f"/v1/findings/{finding['id']}", headers=analyst
            ).status_code
            == 403
        )
    with as_member(organizations, "lead") as (connection, _):
        for statement in (
            update(EvidenceLink).values(relation="contradicts"),
            delete(EvidenceLink),
            update(FindingInstance).values(instance_status="affected"),
            delete(Finding),
        ):
            with pytest.raises(ProgrammingError), connection.begin_nested():
                connection.execute(statement)


# --- M3-07 advisory applicability ---------------------------------------------

ADVISORY = load_advisories(ROOT_DIR / "fixtures/advisories/v1/advisories.json")[
    "PNSA-2026-0001"
]
BANNER_ONLY = synthetic(
    "2026-01-15T10:00:00Z",
    [endpoint("banner", "https", version_label="Example Gateway 1.0")],
)


def advisory_case(client, organizations, key, data):
    headers = draft_session(client, organizations, "lead")
    engagement, revise = engagement_with_scope(client, headers, key, SCOPE_TARGETS)
    assert decide(client, headers, revise(1), "approval").status_code == 200
    artifact = uploaded(client, headers, engagement, data, "application/json")
    assert (
        run_import(client, headers, artifact, "synthetic_network_v1").status_code == 200
    )
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    items = client.get(f"/v1/engagements/{engagement}/assets", headers=plain).json()[
        "items"
    ]
    host = next(i for i in items if i["canonical_identifier"] == "192.0.2.10")
    service = client.get(f"/v1/assets/{host['id']}", headers=plain).json()["services"][
        0
    ]
    observation = service["observations"][0]
    finding = client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(host["id"], service["id"], observation),
        headers=plain,
    ).json()
    with as_member(organizations, "lead") as (connection, _):
        basis = link_advisory(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            finding_id=UUID(finding["id"]),
            service_id=UUID(service["id"]),
            advisory=ADVISORY,
            actor=organizations.people["lead"],
        )
    return UUID(finding["id"]), basis


def confirm_as_reviewer(organizations, finding_id):
    with organizations.admin.begin() as connection:
        connection.execute(
            update(Finding)
            .where(Finding.id == finding_id)
            .values(
                status="confirmed",
                reviewed_by=organizations.people["reviewer"],
                review_reason="Configuration export reviewed against the advisory",
                revision=Finding.revision + 1,
            )
        )


def test_version_only_advisory_match_keeps_the_finding_a_candidate(
    upload_client, organizations, artifact_store
):
    finding_id, basis = advisory_case(
        upload_client, organizations, "advisory-version", BANNER_ONLY
    )
    assert basis is Basis.VERSION_ONLY
    with pytest.raises(IntegrityError) as refused:
        confirm_as_reviewer(organizations, finding_id)
    assert refused.value.orig.sqlstate == "23514"
    assert "more than a version match" in str(refused.value.orig)
    with as_member(organizations, "lead") as (connection, _):
        assert connection.scalar(
            select(Finding.status).where(Finding.id == finding_id)
        ) == ("candidate")
        match = connection.execute(
            select(
                AdvisoryMatch.basis,
                AdvisoryMatch.observed_product,
                AdvisoryMatch.observed_version,
            ).where(AdvisoryMatch.finding_id == finding_id)
        ).one()
        assert tuple(match) == ("version_only", "Example Gateway", "1.0")
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(update(AdvisoryMatch).values(basis="configuration"))


def test_configuration_evidence_allows_independent_confirmation(
    upload_client, organizations, artifact_store
):
    finding_id, basis = advisory_case(
        upload_client, organizations, "advisory-config", SYNTHETIC_FIXTURE
    )
    assert basis is Basis.CONFIGURATION
    confirm_as_reviewer(organizations, finding_id)
    with as_member(organizations, "lead") as (connection, _):
        row = connection.execute(
            select(Finding.status, Finding.reviewed_at).where(Finding.id == finding_id)
        ).one()
    assert row.status == "confirmed" and row.reviewed_at is not None


# --- M3-08 contradictions and uncertainty ------------------------------------


def test_conflicting_evidence_is_visible_to_the_reviewer(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "conflicts", SCOPE_TARGETS
    )
    assert decide(upload_client, headers, revise(1), "approval").status_code == 200
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    for data in (
        SYNTHETIC_FIXTURE,
        synthetic("2026-01-16T10:00:00Z", [endpoint("plain-http", "http")]),
    ):
        artifact = uploaded(
            upload_client, headers, engagement, data, "application/json"
        )
        assert (
            run_import(
                upload_client, headers, artifact, "synthetic_network_v1"
            ).status_code
            == 200
        )
    items = upload_client.get(
        f"/v1/engagements/{engagement}/assets", headers=plain
    ).json()["items"]
    host = next(i for i in items if i["canonical_identifier"] == "192.0.2.10")
    service = upload_client.get(f"/v1/assets/{host['id']}", headers=plain).json()[
        "services"
    ][0]
    by_source = {o["source_observation_id"]: o for o in service["observations"]}

    def link(observation, relation):
        return {
            "artifact_id": observation["artifact_id"],
            "observation_id": observation["id"],
            "locator": observation["locator"],
            "relation": relation,
        }

    body = {
        "title": "Legacy TLS accepted on the gateway",
        "category": "encryption",
        "summary": "Configuration shows legacy TLS; a later scan reports plain HTTP instead.",
        "uncertainty": "high",
        "instances": [{"asset_id": host["id"], "service_id": service["id"]}],
        "evidence": [
            link(by_source["tls-configuration"], "supports"),
            link(by_source["plain-http"], "contradicts"),
            link(by_source["tls-service-banner"], "context"),
        ],
    }
    created = upload_client.post(
        f"/v1/engagements/{engagement}/findings", json=body, headers=plain
    )
    assert created.status_code == 201, created.text
    finding = created.json()
    assert finding["uncertainty"] == "high"
    bad = upload_client.post(
        f"/v1/engagements/{engagement}/findings",
        json={**body, "uncertainty": "certain"},
        headers=plain,
    )
    assert bad.status_code == 422

    with other_session(upload_client, organizations, "reviewer") as reviewer:
        seen = upload_client.get(f"/v1/findings/{finding['id']}", headers=reviewer)
        assert seen.status_code == 200, seen.text
        conflicts = seen.json()["conflicts"]
        assert conflicts["has_conflicts"] is True
        assert (conflicts["supporting"], conflicts["contradicting"]) == (1, 1)
        assert (
            conflicts["contradictions"][0]["observation_id"]
            == by_source["plain-http"]["id"]
        )
        (label_conflict,) = conflicts["service_label_conflicts"]
        assert sorted(label["name"] for label in label_conflict["labels"]) == [
            "http",
            "https",
        ]
        # Reviewers see findings, not the raw inventory or the drafting API.
        assert (
            upload_client.get(
                f"/v1/engagements/{engagement}/assets", headers=reviewer
            ).status_code
            == 403
        )
        assert (
            upload_client.post(
                f"/v1/engagements/{engagement}/findings", json=body, headers=reviewer
            ).status_code
            == 403
        )
    with other_session(upload_client, organizations, "analyst") as analyst:
        assert (
            upload_client.get(
                f"/v1/findings/{finding['id']}", headers=analyst
            ).status_code
            == 403
        )


# --- M3-09 duplicate suggestions and manual merge ----------------------------


def test_duplicates_are_suggested_and_merged_without_losing_history(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "merge"
    )
    route = f"/v1/engagements/{engagement}/findings"

    def draft(**changes):
        body = {
            **draft_body(asset_id, service_id, observation),
            "cwe": "CWE-327",
            **changes,
        }
        response = upload_client.post(route, json=body, headers=plain)
        assert response.status_code == 201, response.text
        return response.json()

    source = draft()
    target = draft(title="Legacy TLS protocol versions accepted")
    unrelated = draft(
        title="Cleartext management protocol exposed",
        category="exposure",
        cwe=None,
        instances=[{"asset_id": asset_id}],
    )
    suggestions = upload_client.get(
        f"/v1/findings/{source['id']}/duplicate-suggestions", headers=plain
    ).json()
    assert [s["finding_id"] for s in suggestions] == [target["id"]]
    assert {
        "same_category",
        "same_cwe",
        "shared_affected_target",
        "similar_title",
    } <= set(suggestions[0]["reasons"])
    assert unrelated["id"] not in {s["finding_id"] for s in suggestions}

    merge_route = f"/v1/findings/{source['id']}/merge"
    body = {
        "target_id": target["id"],
        "reason": "Same TLS configuration issue",
        "revision": 1,
    }
    assert (
        upload_client.post(
            merge_route, json={**body, "revision": 9}, headers=plain
        ).status_code
        == 409
    )
    assert (
        upload_client.post(
            merge_route, json={**body, "reason": "dup"}, headers=plain
        ).status_code
        == 422
    )
    assert (
        upload_client.post(
            merge_route, json={**body, "target_id": source["id"]}, headers=plain
        ).status_code
        == 404
    )
    merged = upload_client.post(merge_route, json=body, headers=plain)
    assert merged.status_code == 200, merged.text
    assert merged.json()["status"] == "duplicate"
    assert merged.json()["duplicate_of"] == target["id"]
    # The source keeps its own instances and evidence unchanged.
    assert merged.json()["instances"] == source["instances"]
    assert merged.json()["evidence"] == source["evidence"]
    after = upload_client.get(f"/v1/findings/{target['id']}", headers=plain).json()
    assert len(after["instances"]) == 1  # Same affected target is not duplicated.
    assert len(after["evidence"]) == 2
    assert after["evidence"][-1]["note"] == f"merged from finding {source['id']}"
    again = upload_client.post(merge_route, json={**body, "revision": 2}, headers=plain)
    assert (
        again.status_code == 409 and again.json()["detail"]["code"] == "finding_closed"
    )
    into_closed = upload_client.post(
        f"/v1/findings/{unrelated['id']}/merge",
        json={
            "target_id": source["id"],
            "reason": "Into a closed finding",
            "revision": 1,
        },
        headers=plain,
    )
    assert into_closed.status_code == 409
    actions = [e["action"] for e in audit_page(upload_client, organizations)]
    assert "finding.merged" in actions


def test_merges_across_engagements_or_tenants_are_denied(
    upload_client, organizations, artifact_store
):
    engagement, _, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "merge-a"
    )
    other, plain, other_asset, other_service, other_observation = finding_setup(
        upload_client, organizations, "merge-b"
    )
    first = upload_client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    second = upload_client.post(
        f"/v1/engagements/{other}/findings",
        json=draft_body(other_asset, other_service, other_observation),
        headers=plain,
    ).json()
    cross = upload_client.post(
        f"/v1/findings/{first['id']}/merge",
        json={
            "target_id": second["id"],
            "reason": "Different engagement",
            "revision": 1,
        },
        headers=plain,
    )
    assert cross.status_code == 422
    assert cross.json()["detail"]["code"] == "different_engagement"
    foreign_lead(organizations)
    with other_session(upload_client, organizations, "foreign-lead") as foreign:
        own = {**foreign, "X-Organization-ID": str(organizations.unrelated)}
        response = upload_client.post(
            f"/v1/findings/{first['id']}/merge",
            json={
                "target_id": second["id"],
                "reason": "Cross tenant merge",
                "revision": 1,
            },
            headers=own,
        )
        assert response.status_code == 404
        assert (
            upload_client.get(
                f"/v1/findings/{first['id']}/duplicate-suggestions", headers=own
            ).status_code
            == 404
        )
    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(Finding)
                .where(Finding.id == UUID(first["id"]))
                .values(status="duplicate", duplicate_of=UUID(second["id"]), revision=2)
            )
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        assert (
            upload_client.post(
                f"/v1/findings/{first['id']}/merge",
                json={
                    "target_id": second["id"],
                    "reason": "Reviewer attempt",
                    "revision": 1,
                },
                headers=reviewer,
            ).status_code
            == 403
        )


# --- M3-10 CVSS -----------------------------------------------------------------


def test_findings_store_only_server_computed_cvss_scores(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "cvss"
    )
    finding = upload_client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    assert finding["cvss_score"] is None and finding["cvss_vector"] is None  # Unscored.
    route = f"/v1/findings/{finding['id']}/cvss"
    vector = "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N"
    WHY = "Network reachable; downgrade needs a man-in-the-middle position"

    scored = upload_client.post(
        route, json={"vector": vector, "revision": 1, "rationale": WHY}, headers=plain
    )
    assert scored.status_code == 200, scored.text
    body = scored.json()
    assert (body["cvss_version"], body["cvss_vector"], body["cvss_severity"]) == (
        "3.1",
        vector,
        "medium",
    )
    assert Decimal(str(body["cvss_score"])) == Decimal("5.9")
    assert body["revision"] == 2
    # The rationale and the calculator that computed the score are kept with it.
    assert body["cvss_rationale"] == WHY and body["cvss_calculator"] == CALCULATOR
    history = upload_client.get(
        f"/v1/findings/{finding['id']}/revisions", headers=plain
    ).json()
    assert history[-1]["snapshot"]["finding"]["cvss_rationale"] == WHY
    # No score without a reason.
    for missing in ({}, {"rationale": "   short  "}):
        refused = upload_client.post(
            route, json={"vector": vector, "revision": 2, **missing}, headers=plain
        )
        assert refused.status_code == 422, missing

    for bad in (
        "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N",
        "CVSS:3.0/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N",
        "9.8",
    ):
        refused = upload_client.post(
            route, json={"vector": bad, "revision": 2, "rationale": WHY}, headers=plain
        )
        assert refused.status_code == 422, bad
        assert refused.json()["detail"]["code"] == "unscorable_vector"
    forged = upload_client.post(
        route,
        json={"vector": vector, "revision": 2, "rationale": WHY, "cvss_score": 10.0},
        headers=plain,
    )
    assert forged.status_code == 422
    assert (
        upload_client.post(
            route,
            json={"vector": vector, "revision": 1, "rationale": WHY},
            headers=plain,
        ).status_code
        == 409
    )
    cleared = upload_client.post(
        route,
        json={"vector": None, "revision": 2, "rationale": "Context was insufficient"},
        headers=plain,
    ).json()
    assert (
        cleared["cvss_score"],
        cleared["cvss_vector"],
        cleared["cvss_severity"],
    ) == (
        None,
        None,
        None,
    )
    # The reason for clearing is kept (and so is in the revision history).
    assert cleared["cvss_rationale"] == "Context was insufficient"
    assert cleared["cvss_calculator"] is None
    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(Finding)
                .where(Finding.id == UUID(finding["id"]))
                .values(cvss_score=Decimal("9.8"), revision=Finding.revision + 1)
            )
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(Finding)
                .where(Finding.id == UUID(finding["id"]))
                .values(
                    cvss_calculator="pn-cvss31-1",
                    revision=Finding.revision + 1,
                )
            )
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        assert (
            upload_client.post(
                route,
                json={"vector": vector, "revision": 3, "rationale": WHY},
                headers=reviewer,
            ).status_code
            == 403
        )


# --- M3-11 review and rejection --------------------------------------------------


def review(client, organizations, finding, decision, reason, revision, role="reviewer"):
    with other_session(client, organizations, role) as headers:
        return client.post(
            f"/v1/findings/{finding['id']}/review",
            json={"decision": decision, "reason": reason, "revision": revision},
            headers=headers,
        )


def test_reviewer_confirms_only_with_reason_and_supporting_evidence(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "review"
    )
    route = f"/v1/engagements/{engagement}/findings"
    supported = upload_client.post(
        route, json=draft_body(asset_id, service_id, observation), headers=plain
    ).json()
    unsupported = upload_client.post(
        route,
        json=draft_body(asset_id, service_id, observation, "context"),
        headers=plain,
    ).json()

    assert (
        review(
            upload_client, organizations, supported, "confirm", "too short", 1
        ).status_code
        == 422
    )
    stale = review(
        upload_client,
        organizations,
        supported,
        "confirm",
        "Evidence reviewed in full",
        7,
    )
    assert stale.status_code == 409
    for role in ("lead", "analyst", "owner"):
        assert (
            review(
                upload_client,
                organizations,
                supported,
                "confirm",
                "Evidence reviewed in full",
                1,
                role,
            ).status_code
            == 403
        )

    confirmed = review(
        upload_client,
        organizations,
        supported,
        "confirm",
        "Configuration export reviewed",
        1,
    )
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["status"] == "confirmed"
    assert body["reviewed_by"] == str(organizations.people["reviewer"])
    assert body["review_reason"] == "Configuration export reviewed"
    assert body["reviewed_at"] is not None and body["revision"] == 2
    again = review(
        upload_client, organizations, supported, "reject", "Changed my mind later", 2
    )
    assert (
        again.status_code == 409 and again.json()["detail"]["code"] == "already_decided"
    )

    refused = review(
        upload_client,
        organizations,
        unsupported,
        "confirm",
        "Looks plausible enough",
        2,
    )
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "confirmation_requirements_unmet"
    returned = review(
        upload_client,
        organizations,
        unsupported,
        "needs_evidence",
        "Need the config export",
        2,
    )
    assert returned.status_code == 200 and returned.json()["status"] == "needs_evidence"
    rejected = review(
        upload_client,
        organizations,
        unsupported,
        "reject",
        "Not reproducible from evidence",
        3,
    )
    assert rejected.json()["status"] == "rejected"
    actions = [e["action"] for e in audit_page(upload_client, organizations)]
    assert {"finding.confirmed", "finding.rejected", "finding.needs_evidence"} <= set(
        actions
    )

    foreign_lead(organizations)
    with other_session(upload_client, organizations, "foreign-lead") as foreign:
        own = {**foreign, "X-Organization-ID": str(organizations.unrelated)}
        assert (
            upload_client.post(
                f"/v1/findings/{supported['id']}/review",
                json={
                    "decision": "reject",
                    "reason": "Cross tenant attempt",
                    "revision": 2,
                },
                headers=own,
            ).status_code
            == 403
        )


def test_a_review_racing_an_edit_is_a_stale_revision_not_a_server_error(
    upload_client, organizations, artifact_store
):
    from packages.database.findings import edit_finding

    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "review-race"
    )
    finding = upload_client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    editing = threading.Event()
    release = threading.Event()

    def lead_edit():
        with as_member(organizations, "lead") as (connection, _):
            edit_finding(
                connection,
                org_id=organizations.org,
                finding_id=UUID(finding["id"]),
                changes={"summary": "Edited while the reviewer decides"},
                reason="Client clarification",
                expected_revision=1,
                actor=organizations.people["lead"],
            )
            editing.set()
            assert release.wait(10)

    editor = threading.Thread(target=lead_edit)
    editor.start()
    try:
        assert editing.wait(10)
        timer = threading.Timer(1.0, release.set)
        timer.start()
        # Waits for the edit to commit, then sees revision 2 instead of 1.
        decided = review(
            upload_client, organizations, finding, "confirm", "Reviewed export", 1
        )
    finally:
        release.set()
        editor.join(10)
    assert decided.status_code == 409, decided.text
    assert decided.json()["detail"]["code"] == "stale_revision"


def test_version_only_advisory_cannot_be_confirmed_through_review(
    upload_client, organizations, artifact_store
):
    finding_id, basis = advisory_case(
        upload_client, organizations, "review-advisory", BANNER_ONLY
    )
    assert basis is Basis.VERSION_ONLY
    response = review(
        upload_client,
        organizations,
        {"id": str(finding_id)},
        "confirm",
        "Version matches the advisory range",
        1,
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "confirmation_requirements_unmet"


def test_database_requires_a_real_reviewer_for_decisions(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "review-db"
    )
    finding = upload_client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    finding_id = UUID(finding["id"])
    with as_member(organizations, "reviewer") as (connection, _):
        # Refused by the reviewer-role trigger or, failing that, row security.
        with (
            pytest.raises((ProgrammingError, IntegrityError)) as impersonated,
            connection.begin_nested(),
        ):
            connection.execute(
                update(Finding)
                .where(Finding.id == finding_id)
                .values(
                    status="rejected",
                    reviewed_by=organizations.people["owner"],
                    review_reason="Signed as someone else",
                    revision=2,
                )
            )
        assert impersonated.value.orig.sqlstate in {"42501", "23514"}
    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError) as not_reviewer, connection.begin_nested():
            connection.execute(
                update(Finding)
                .where(Finding.id == finding_id)
                .values(
                    status="rejected",
                    reviewed_by=organizations.people["owner"],
                    review_reason="Owner is not a reviewer",
                    revision=2,
                )
            )
        assert "only an organization reviewer" in str(not_reviewer.value.orig)


# --- M3-12 immutable finding revisions -----------------------------------------


def test_edits_keep_prior_status_and_evidence_snapshots(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "revisions"
    )
    finding = upload_client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    assert (
        review(
            upload_client,
            organizations,
            finding,
            "confirm",
            "Configuration export reviewed",
            1,
        ).status_code
        == 200
    )

    route = f"/v1/findings/{finding['id']}"
    edited = upload_client.post(
        route + "/edit",
        json={
            "summary": "Updated after client retest window",
            "reason": "Client clarification",
            "revision": 2,
        },
        headers=plain,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["status"] == "candidate"  # Changed content needs re-review.
    assert edited.json()["reviewed_by"] is None
    assert (
        upload_client.post(
            route + "/edit",
            json={"reason": "Nothing to change", "revision": 3},
            headers=plain,
        ).status_code
        == 422
    )
    assert (
        upload_client.post(
            route + "/edit",
            json={"title": "x", "reason": "Stale attempt here", "revision": 2},
            headers=plain,
        ).status_code
        == 409
    )

    history = upload_client.get(route + "/revisions", headers=plain).json()
    assert [(r["revision"], r["status"]) for r in history] == [
        (1, "candidate"),
        (2, "confirmed"),
        (3, "candidate"),
    ]
    confirmed = history[1]["snapshot"]
    assert confirmed["finding"]["reviewed_by"] == str(organizations.people["reviewer"])
    assert confirmed["finding"]["summary"] == finding["summary"]
    assert [e["observation_id"] for e in confirmed["evidence"]] == [observation["id"]]
    assert history[1]["changed_by"] == str(organizations.people["reviewer"])
    assert (
        history[2]["snapshot"]["finding"]["summary"]
        == "Updated after client retest window"
    )

    with other_session(upload_client, organizations, "reviewer") as reviewer:
        assert (
            len(upload_client.get(route + "/revisions", headers=reviewer).json()) == 3
        )
    with other_session(upload_client, organizations, "analyst") as analyst:
        assert (
            upload_client.get(route + "/revisions", headers=analyst).status_code == 403
        )

    finding_id = UUID(finding["id"])
    with as_member(organizations, "lead") as (connection, _):
        for statement in (
            insert(FindingRevision).values(
                org_id=organizations.org,
                engagement_id=engagement,
                finding_id=finding_id,
                revision=99,
                status="confirmed",
                snapshot={},
            ),
            update(FindingRevision).values(status="confirmed"),
            delete(FindingRevision),
        ):
            with pytest.raises(ProgrammingError), connection.begin_nested():
                connection.execute(statement)
    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(FindingRevision)
                .where(FindingRevision.finding_id == finding_id)
                .values(status="rejected")
            )


# --- M3-14 G3 findings gate --------------------------------------------------------


def test_g3_findings_and_coverage_gate(upload_client, organizations, artifact_store):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "g3", SCOPE_TARGETS
    )
    assert decide(upload_client, headers, revise(1), "approval").status_code == 200
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    artifact = uploaded(
        upload_client, headers, engagement, SYNTHETIC_FIXTURE, "application/json"
    )
    assert (
        run_import(upload_client, headers, artifact, "synthetic_network_v1").status_code
        == 200
    )
    host = next(
        i
        for i in upload_client.get(
            f"/v1/engagements/{engagement}/assets", headers=plain
        ).json()["items"]
        if i["canonical_identifier"] == "192.0.2.10"
    )
    service = upload_client.get(f"/v1/assets/{host['id']}", headers=plain).json()[
        "services"
    ][0]
    by_source = {o["source_observation_id"]: o for o in service["observations"]}

    def draft(source, relation="supports", extra=()):
        evidence = [
            {
                "artifact_id": by_source[source]["artifact_id"],
                "observation_id": by_source[source]["id"],
                "locator": by_source[source]["locator"],
                "relation": relation,
            },
            *extra,
        ]
        response = upload_client.post(
            f"/v1/engagements/{engagement}/findings",
            json={
                "title": f"Gate finding from {source}",
                "category": "encryption",
                "summary": "Synthetic G3 gate finding.",
                "instances": [{"asset_id": host["id"], "service_id": service["id"]}],
                "evidence": evidence,
            },
            headers=plain,
        )
        assert response.status_code == 201, response.text
        return response.json()

    # 1. Unsupported (version-only) fixture evidence is never confirmed.
    banner = draft("tls-service-banner")
    with as_member(organizations, "lead") as (connection, _):
        assert link_advisory(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            finding_id=UUID(banner["id"]),
            service_id=UUID(service["id"]),
            advisory=ADVISORY,
            actor=organizations.people["lead"],
        ) in (Basis.CONFIGURATION, Basis.VERSION_ONLY)
    version_only_service = synthetic(
        "2026-01-15T10:00:00Z",
        [endpoint("banner-only", "https", version_label="Example Gateway 1.0")],
    )
    finding_id, basis = advisory_case(
        upload_client, organizations, "g3-version-only", version_only_service
    )
    assert basis is Basis.VERSION_ONLY
    refused = review(
        upload_client,
        organizations,
        {"id": str(finding_id)},
        "confirm",
        "Version is in range",
        1,
    )
    assert refused.json()["detail"]["code"] == "confirmation_requirements_unmet"

    # 2. Supporting and contradictory evidence are both visible to the reviewer.
    headers = draft_session(upload_client, organizations, "lead")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    mixed = draft(
        "tls-configuration",
        extra=[
            {
                "artifact_id": by_source["tls-service-banner"]["artifact_id"],
                "observation_id": by_source["tls-service-banner"]["id"],
                "locator": by_source["tls-service-banner"]["locator"],
                "relation": "contradicts",
            }
        ],
    )
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        conflicts = upload_client.get(
            f"/v1/findings/{mixed['id']}", headers=reviewer
        ).json()["conflicts"]
    assert (
        conflicts["supporting"],
        conflicts["contradicting"],
        conflicts["has_conflicts"],
    ) == (
        1,
        1,
        True,
    )

    # 3. Unauthorized confirmation is blocked; the reviewer can confirm with reason.
    for role in ("lead", "analyst", "owner"):
        assert (
            review(
                upload_client,
                organizations,
                mixed,
                "confirm",
                "Unauthorized confirmation",
                1,
                role,
            ).status_code
            == 403
        )
    unsupported = draft("tls-configuration", relation="context")
    assert (
        review(
            upload_client,
            organizations,
            unsupported,
            "confirm",
            "No supporting evidence",
            2,
        ).json()["detail"]["code"]
        == "confirmation_requirements_unmet"
    )
    assert (
        review(
            upload_client,
            organizations,
            mixed,
            "confirm",
            "Configuration shows legacy TLS",
            1,
        ).json()["status"]
        == "confirmed"
    )

    # 4/5. Coverage math is correct and nothing completes without evidence.
    route = f"/v1/engagements/{engagement}/coverage"
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    checks = list_checks(upload_client, plain, engagement)
    first, second = checks[0], checks[1]
    uncited = upload_client.post(
        f"/v1/checks/{first['id']}/status",
        json={"status": "pass", "version": 1},
        headers=plain,
    )
    assert uncited.json()["detail"]["code"] == "evidence_required"
    before = upload_client.get(route, headers=plain).json()["checks"]
    assert before["assessed"] == 0 and before["completion"] == "0.0%"
    cite(upload_client, plain, engagement, first)
    assert (
        upload_client.post(
            f"/v1/checks/{first['id']}/status",
            json={"status": "pass", "version": 1},
            headers=plain,
        ).status_code
        == 200
    )
    upload_client.post(
        f"/v1/checks/{second['id']}/status",
        json={"status": "blocked", "rationale": "Host offline in window", "version": 1},
        headers=plain,
    )
    after = upload_client.get(route, headers=plain).json()["checks"]
    assert after["assessed"] == 1
    assert after["applicable"] == len(checks)
    assert after["by_status"]["blocked"] == 1
    expected = Fraction(1, len(checks))
    assert after["completion"] == Coverage(0, 0, 0, {}, expected).percent


# --- M4-07 budget ledger -----------------------------------------------------------


def set_budget(organizations, limit):
    with organizations.admin.begin() as connection:
        connection.execute(
            pg_insert(OrgBudget)
            .values(org_id=organizations.org, monthly_limit_inr=limit)
            .on_conflict_do_update(
                index_elements=["org_id"], set_={"monthly_limit_inr": limit}
            )
        )
        # Start each budget test from a clean month for this organization.
        connection.execute(
            text("ALTER TABLE sentinel.budget_reservations DISABLE TRIGGER USER")
        )
        connection.execute(
            text("ALTER TABLE sentinel.model_usage DISABLE TRIGGER USER")
        )
        connection.execute(
            delete(ModelUsage).where(
                ModelUsage.org_id == organizations.org,
                ModelUsage.reservation_id.is_not(None),
            )
        )
        connection.execute(text("ALTER TABLE sentinel.model_usage ENABLE TRIGGER USER"))
        connection.execute(
            delete(BudgetReservation).where(
                BudgetReservation.org_id == organizations.org
            )
        )
        connection.execute(
            text("ALTER TABLE sentinel.budget_reservations ENABLE TRIGGER USER")
        )


def reserve_as_lead(organizations, amount, lifetime=timedelta(minutes=10)):
    with as_member(organizations, "lead") as (connection, _):
        return reserve(
            connection,
            org_id=organizations.org,
            actor=organizations.people["lead"],
            amount_inr=Decimal(amount),
            purpose="model:triage",
            lifetime=lifetime,
        )


def test_concurrent_reservations_cannot_overspend(organizations):
    set_budget(organizations, Decimal("10.00"))

    def attempt(_):
        try:
            reserve_as_lead(organizations, "1.00")
            return "ok"
        except BudgetRefused as refused:
            return refused.reason

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(attempt, range(20)))
    assert results.count("ok") == 10
    assert results.count("budget_exhausted") == 10
    with as_member(organizations, "lead") as (connection, _):
        state = budget_state(connection, organizations.org)
    assert (state.reserved_inr, state.available_inr) == (Decimal("10.0000"), Decimal(0))


def test_settlement_expiry_and_defaults(organizations):
    set_budget(organizations, Decimal("0"))
    with pytest.raises(BudgetRefused, match="budget_exhausted"):
        reserve_as_lead(
            organizations, "0.01"
        )  # Zero budget means no paid calls at all.

    set_budget(organizations, Decimal("3.00"))
    first = reserve_as_lead(organizations, "1.00")
    second = reserve_as_lead(organizations, "1.00")
    reserve_as_lead(organizations, "1.00", lifetime=timedelta(seconds=1))
    with pytest.raises(BudgetRefused):
        reserve_as_lead(organizations, "0.50")
    with as_member(organizations, "lead") as (connection, _):
        settle(connection, reservation_id=first, actual_inr=Decimal("0.25"))
        settle(connection, reservation_id=second, actual_inr=None)
        with pytest.raises(BudgetRefused):
            settle(connection, reservation_id=second, actual_inr=Decimal("0.10"))
    time.sleep(1.5)
    with as_member(organizations, "lead") as (connection, _):
        state = budget_state(connection, organizations.org)
    assert state.committed_inr == Decimal("0.25") and state.reserved_inr == 0
    assert state.available_inr == Decimal("2.75")

    third = reserve_as_lead(organizations, "1.00")
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(IntegrityError), connection.begin_nested():
            settle(connection, reservation_id=third, actual_inr=Decimal("1.50"))
        for statement in (
            update(OrgBudget).values(monthly_limit_inr=Decimal("1000")),
            update(BudgetReservation).values(amount_inr=Decimal("0.01")),
            delete(BudgetReservation),
        ):
            with (
                pytest.raises((ProgrammingError, IntegrityError)),
                connection.begin_nested(),
            ):
                connection.execute(statement)
    attacker = foreign_lead(organizations)
    with tenant_transaction(
        organizations.runtime, attacker, organizations.unrelated
    ) as (
        connection,
        _,
    ):
        assert connection.execute(select(BudgetReservation.id)).all() == []
        assert budget_state(connection, organizations.org).limit_inr == 0


# --- Third independent review regressions (R3-1..R3-5) -----------------------------


def test_r3_1_merging_into_a_confirmed_finding_sends_it_back_for_review(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "r3-merge"
    )
    route = f"/v1/engagements/{engagement}/findings"
    target = upload_client.post(
        route, json=draft_body(asset_id, service_id, observation), headers=plain
    ).json()
    assert (
        review(
            upload_client,
            organizations,
            target,
            "confirm",
            "Configuration export reviewed",
            1,
        ).status_code
        == 200
    )
    items = upload_client.get(
        f"/v1/engagements/{engagement}/assets", headers=plain
    ).json()["items"]
    other_asset = next(i["id"] for i in items if i["id"] != asset_id)
    source = upload_client.post(
        route,
        json={
            **draft_body(asset_id, service_id, observation),
            "instances": [{"asset_id": other_asset}],
        },
        headers=plain,
    ).json()
    merged = upload_client.post(
        f"/v1/findings/{source['id']}/merge",
        json={
            "target_id": target["id"],
            "reason": "Same issue on another host",
            "revision": 1,
        },
        headers=plain,
    )
    assert merged.status_code == 200, merged.text
    after = upload_client.get(f"/v1/findings/{target['id']}", headers=plain).json()
    assert after["status"] == "candidate" and after["reviewed_by"] is None
    assert len(after["instances"]) == 2 and after["revision"] == 3
    history = upload_client.get(
        f"/v1/findings/{target['id']}/revisions", headers=plain
    ).json()
    assert [
        (r["revision"], r["status"], len(r["snapshot"]["instances"])) for r in history
    ] == [
        (1, "candidate", 0),
        (2, "confirmed", 1),
        (3, "candidate", 2),
    ]


def test_r3_2_returned_findings_can_be_completed_by_the_lead(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "r3-return"
    )
    finding = upload_client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation, "context"),
        headers=plain,
    ).json()
    assert (
        review(
            upload_client,
            organizations,
            finding,
            "needs_evidence",
            "Need the configuration export",
            2,
        ).status_code
        == 200
    )
    route = f"/v1/findings/{finding['id']}"
    edited = upload_client.post(
        route + "/edit",
        json={
            "summary": "Clarified after review",
            "reason": "Reviewer asked for detail",
            "revision": 3,
        },
        headers=plain,
    )
    assert edited.status_code == 200, edited.text
    scored = upload_client.post(
        route + "/cvss",
        json={
            "vector": "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N",
            "revision": 4,
            "rationale": "Scored after the reviewer's request",
        },
        headers=plain,
    )
    assert scored.status_code == 200, scored.text
    added = upload_client.post(
        route + "/evidence",
        json={
            "artifact_id": observation["artifact_id"],
            "observation_id": observation["id"],
            "locator": observation["locator"],
            "relation": "supports",
            "revision": 5,
        },
        headers=plain,
    )
    assert added.status_code == 200, added.text
    assert added.json()["conflicts"]["supporting"] == 1
    confirmed = review(
        upload_client,
        organizations,
        added.json(),
        "confirm",
        "Evidence now supports it",
        6,
    )
    assert confirmed.json()["status"] == "confirmed"
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(Finding)
                .where(Finding.id == UUID(finding["id"]))
                .values(
                    status="candidate",
                    reviewed_by=organizations.people["reviewer"],
                    review_reason="Forged by the lead",
                    revision=8,
                )
            )


def test_r3_3_advisory_control_is_reachable_and_patch_findings_need_it(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "r3-advisory", SCOPE_TARGETS
    )
    assert decide(upload_client, headers, revise(1), "approval").status_code == 200
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    artifact = uploaded(
        upload_client, headers, engagement, BANNER_ONLY, "application/json"
    )
    assert (
        run_import(upload_client, headers, artifact, "synthetic_network_v1").status_code
        == 200
    )
    host = upload_client.get(
        f"/v1/engagements/{engagement}/assets", headers=plain
    ).json()["items"][0]
    service = upload_client.get(f"/v1/assets/{host['id']}", headers=plain).json()[
        "services"
    ][0]
    body = {
        **draft_body(host["id"], service["id"], service["observations"][0]),
        "category": "patch_applicability",
    }
    finding = upload_client.post(
        f"/v1/engagements/{engagement}/findings", json=body, headers=plain
    ).json()
    unassessed = review(
        upload_client, organizations, finding, "confirm", "Version is in range", 1
    )
    assert unassessed.json()["detail"]["code"] == "confirmation_requirements_unmet"
    linked = upload_client.post(
        f"/v1/findings/{finding['id']}/advisory-matches",
        json={"advisory_id": "PNSA-2026-0001", "service_id": service["id"]},
        headers=plain,
    )
    assert linked.status_code == 200 and linked.json()["basis"] == "version_only"
    assert (
        upload_client.post(
            f"/v1/findings/{finding['id']}/advisory-matches",
            json={"advisory_id": "PNSA-9999-0001", "service_id": service["id"]},
            headers=plain,
        ).status_code
        == 404
    )
    still = review(
        upload_client, organizations, finding, "confirm", "Version is in range", 1
    )
    assert still.json()["detail"]["code"] == "confirmation_requirements_unmet"


def test_r3_4_and_5_coverage_needs_approved_na_and_current_scope(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "r3-coverage", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    revision = revise(1)
    assert decide(upload_client, headers, revision, "approval").status_code == 200
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    checks = list_checks(upload_client, plain, engagement)
    route = f"/v1/engagements/{engagement}/coverage"
    seg = next(c for c in checks if c["check_id"] == "NET-SEG-001")
    na = upload_client.post(
        f"/v1/checks/{seg['id']}/status",
        json={
            "status": "not_applicable",
            "rationale": "Single flat lab network",
            "version": 1,
        },
        headers=plain,
    ).json()
    report = upload_client.get(route, headers=plain).json()
    unapproved = report["checks"]
    assert unapproved["applicable"] == 12  # Unapproved N/A still counts as work to do.
    # M6-07: the open item is listed as a limit, with its reason and the catalog's
    # own limitation; nothing is counted twice or dropped.
    assert report["na_awaiting_approval"] == 1
    (limit,) = [item for item in report["limits"] if item["id"] == seg["id"]]
    assert limit["status"] == "not_applicable_unapproved"
    assert limit["rationale"] == "Single flat lab network" and limit["limitation"]
    assert report["excluded"] == {"out_of_scope_assets": 0, "other_catalog_versions": 0}
    assert report["checks"]["total"] == len(checks)
    blocked_check = next(
        c for c in checks if c["id"] != seg["id"] and c["asset_id"] is not None
    )
    blocked = upload_client.post(
        f"/v1/checks/{blocked_check['id']}/status",
        json={
            "status": "blocked",
            "rationale": "Host unreachable from the jump box",
            "version": blocked_check["version"],
        },
        headers=plain,
    )
    assert blocked.status_code == 200, blocked.text
    report = upload_client.get(route, headers=plain).json()
    statuses = {item["id"]: item["status"] for item in report["limits"]}
    assert statuses == {
        seg["id"]: "not_applicable_unapproved",
        blocked_check["id"]: "blocked",
    }
    assert report["checks"]["by_status"]["blocked"] == 1
    assert report["limits_truncated"] is False
    assert (
        upload_client.post(
            f"/v1/checks/{seg['id']}/na-approval", json={"version": 2}, headers=plain
        ).status_code
        == 403
    )
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        approved = upload_client.post(
            f"/v1/checks/{seg['id']}/na-approval",
            json={"version": na["version"]},
            headers=reviewer,
        )
        assert approved.status_code == 200, approved.text
    approved_report = upload_client.get(route, headers=plain).json()
    assert approved_report["checks"]["applicable"] == 11
    assert approved_report["na_awaiting_approval"] == 0
    assert [item["status"] for item in approved_report["limits"]] == ["blocked"]
    # A check this test has not changed, so its listed version is still current.
    untouched = next(
        c for c in checks if c["id"] not in (seg["id"], blocked_check["id"])
    )
    with as_member(organizations, "reviewer") as (connection, _):
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(MethodologyCheck)
                .where(MethodologyCheck.id == UUID(untouched["id"]))
                .values(
                    status="not_applicable",
                    rationale="Reviewer deciding for the lead",
                    decided_by=organizations.people["lead"],
                    na_approved_by=organizations.people["reviewer"],
                    version=untouched["version"] + 1,
                )
            )

    # Once the scope is revoked, per-asset checks stop counting toward coverage.
    assert decide(upload_client, headers, revision, "revocation").status_code == 200
    revoked_report = upload_client.get(route, headers=plain).json()
    revoked = revoked_report["checks"]
    assert (
        revoked["total"] == 1
        and revoked["applicable"] == 0
        and revoked["completion"] == "N/A"
    )
    # The checks that stopped counting are reported, so the totals reconcile.
    assert revoked_report["excluded"]["out_of_scope_assets"] == len(checks) - 1
    assert revoked_report["limits"] == []


def test_r3_reviewers_inspect_redacted_sources_but_cannot_download(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(upload_client, organizations, "r3-inspect")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    note = upload_client.post(
        f"/v1/engagements/{engagement}/notes",
        json={"text": "Observed legacy TLS on 192.0.2.10 during review"},
        headers=plain,
    ).json()
    assert (
        upload_client.post(
            f"/v1/artifacts/{note['id']}/redactions", headers=plain
        ).status_code
        == 200
    )
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        meta = upload_client.get(f"/v1/artifacts/{note['id']}", headers=reviewer)
        assert meta.status_code == 200 and meta.json()["sha256"] == note["sha256"]
        preview = upload_client.get(
            f"/v1/artifacts/{note['id']}/preview", headers=reviewer
        )
        assert preview.status_code == 200 and "legacy TLS" in preview.json()["content"]
        assert (
            upload_client.post(
                f"/v1/artifacts/{note['id']}/download-grants", headers=reviewer
            ).status_code
            == 403
        )


def test_preview_is_withheld_when_flagged_values_cannot_be_located(
    upload_client, organizations, artifact_store
):
    """A short value after a keyword has no shape of its own, and where it sits
    depends on layout (after a blank line, before the keyword). No window around the
    flag is safe, so the whole preview is withheld; the report says why."""
    engagement, _, headers = approved_scope(upload_client, organizations, "withheld")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    community = "Win" + "ter25#"
    note = f"Observed on 192.0.2.10\n\nSNMP community string:\n\n    {community}\n"
    created = upload_client.post(
        f"/v1/engagements/{engagement}/notes", json={"text": note}, headers=plain
    ).json()
    route = f"/v1/artifacts/{created['id']}"
    report = upload_client.post(route + "/redactions", headers=plain).json()["report"]
    assert report["ambiguous"] is True
    assert "unmasked_secret_keyword" in {hit["kind"] for hit in report["hits"]}
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        preview = upload_client.get(route + "/preview", headers=reviewer)
    assert preview.status_code == 200
    body = preview.json()
    assert body["withheld"] is True and body["content"] == ""
    assert community not in preview.text and "192.0.2.10" not in preview.text


def test_a_random_run_across_the_preview_cut_shows_no_part_of_it(
    organizations, artifact_store
):
    from packages.database.redactions import PREVIEW_CHARACTERS

    with make_client(organizations, artifact_store, sandbox_runner) as client:
        run_across_cut(client, organizations, PREVIEW_CHARACTERS)


def run_across_cut(upload_client, organizations, cut):
    engagement, _, headers = approved_scope(upload_client, organizations, "cut-run")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    key = "".join("Qw7rKzP2xLm4Nv8B"[i % 16] + str(i % 9) for i in range(20))
    filler = ("observed banner " * 5000)[: cut - 15]
    note = upload_client.post(
        f"/v1/engagements/{engagement}/notes",
        json={"text": f"{filler}{key}\nend"},
        headers=plain,
    ).json()
    route = f"/v1/artifacts/{note['id']}"
    upload_client.post(route + "/redactions", headers=plain)
    preview = upload_client.get(route + "/preview", headers=plain).json()
    assert preview["withheld"] is False and preview["truncated"] is True
    assert key[:12] not in preview["content"]


# --- M4-08 usage and pricing metadata ------------------------------------------------


def test_usage_records_distinguish_local_remote_and_label_costs(organizations):
    request = ModelRequest(
        task=ModelTask.TRIAGE,
        prompt_version="triage-1",
        response_schema="triage.v1",
        messages=(
            Message(role=Role.SYSTEM, content="s"),
            Message(role=Role.USER, content="u"),
        ),
    )
    local = ModelRouter(MockProvider()).run(request)
    fallback = ModelRouter(MockProvider([RuntimeError("down")])).run(request)
    lead = organizations.people["lead"]
    set_budget(organizations, Decimal("5.00"))
    reservation = reserve_as_lead(organizations, "1.00")
    remote = Routed(
        Mode.MODEL,
        "ok",
        "cloud",
        ModelResponse(
            finish_reason=FinishReason.STOP,
            text="{}",
            usage=Usage(
                provider="cloud",
                model="c-1",
                local=False,
                input_tokens=10,
                output_tokens=5,
                latency_ms=900,
                cost_inr=0.42,
                cost_basis="estimate",
            ),
        ),
    )
    with as_member(organizations, "lead") as (connection, _):
        ids = [
            record_usage(
                connection,
                org_id=organizations.org,
                actor=lead,
                request=request,
                routed=local,
            ),
            record_usage(
                connection,
                org_id=organizations.org,
                actor=lead,
                request=request,
                routed=fallback,
            ),
            record_usage(
                connection,
                org_id=organizations.org,
                actor=lead,
                request=request,
                routed=remote,
                reservation_id=reservation,
            ),
        ]
        rows = {
            row.id: row
            for row in connection.execute(
                select(ModelUsage).where(ModelUsage.id.in_(ids))
            )
        }
        with pytest.raises(IntegrityError), connection.begin_nested():
            record_usage(
                connection,
                org_id=organizations.org,
                actor=lead,
                request=request,
                routed=remote,
            )
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(update(ModelUsage).values(cost_inr=Decimal("0")))
    first, second, third = (rows[i] for i in ids)
    assert (first.local, first.mode, first.cost_basis, first.provider) == (
        True,
        "model",
        "none",
        "mock",
    )
    assert (second.mode, second.outcome, second.cost_inr) == (
        "rule_only",
        "mock_unavailable",
        0,
    )
    assert (third.local, third.cost_basis, third.cost_inr) == (
        False,
        "estimate",
        Decimal("0.4200"),
    )
    assert third.reservation_id == reservation


# --- M6-08 model and budget status ----------------------------------------------


def ai_client(organizations, local=None, probe=None):
    from packages.ai.ollama import check_health

    settings = OIDCSettings(
        issuer=ISSUER,
        authorization_endpoint=ISSUER + "/authorize",
        token_endpoint=ISSUER + "/token",
        jwks_uri=ISSUER + "/keys",
        client_id="synthetic-client",
        client_secret="synthetic-test-only",
        public_origin=ORIGIN,
    )
    app = create_app(
        OIDCClient(settings),
        organizations.store,
        organizations.runtime,
        local_model=local,
        model_probe=probe or check_health,
    )
    return TestClient(app, base_url=ORIGIN)


def test_ai_status_shows_cloud_off_local_health_budget_and_usage(organizations):
    from packages.ai.ollama import Health, OllamaSettings

    probes = []

    def probe(settings):
        probes.append(settings.model)
        return Health("ok", f"model {settings.model} available", 12)

    local = OllamaSettings("http://127.0.0.1:11434", "llama3.1:8b")
    set_budget(organizations, Decimal("250.00"))
    reserve_as_lead(organizations, "1.50")
    request = ModelRequest(
        task=ModelTask.TRIAGE,
        prompt_version="triage-1",
        response_schema="triage.v1",
        messages=(Message(role=Role.SYSTEM, content="s"),),
    )

    def usage_count(rows, mode):
        return sum(row["requests"] for row in rows if row["mode"] == mode)

    with ai_client(organizations, local, probe) as client:
        headers = draft_session(client, organizations, "lead")
        before = client.get("/v1/ai/status", headers=headers)
        assert before.status_code == 200, before.text
        assert before.headers["cache-control"] == "no-store"
        lead = organizations.people["lead"]
        with as_member(organizations, "lead") as (connection, _):
            for routed in (
                ModelRouter(MockProvider()).run(request),
                ModelRouter(MockProvider([RuntimeError("down")])).run(request),
            ):
                record_usage(
                    connection,
                    org_id=organizations.org,
                    actor=lead,
                    request=request,
                    routed=routed,
                )
        body = client.get("/v1/ai/status", headers=headers).json()
        # Cloud is off as a fact of this release, and says why.
        assert (
            body["cloud"]["enabled"] is False and "disabled" in body["cloud"]["reason"]
        )
        assert body["mode"] == "model"
        assert (
            body["local"]["state"] == "ok" and body["local"]["model"] == "llama3.1:8b"
        )
        assert body["local"]["endpoint"] == "http://127.0.0.1:11434"
        budget = body["budget"]
        assert Decimal(budget["limit_inr"]) == Decimal("250.00")
        assert Decimal(budget["reserved_inr"]) >= Decimal("1.50")
        assert Decimal(budget["available_inr"]) == Decimal(
            budget["limit_inr"]
        ) - Decimal(budget["committed_inr"]) - Decimal(budget["reserved_inr"])
        assert len(budget["month"]) == 7
        old = before.json()["usage"]
        assert usage_count(body["usage"], "model") == usage_count(old, "model") + 1
        assert (
            usage_count(body["usage"], "rule_only") == usage_count(old, "rule_only") + 1
        )
        # One probe serves many requests.
        assert probes == ["llama3.1:8b"]
        # Roles without the permission get 403 and never trigger a probe.
        for role in ("analyst", "reviewer"):
            assert (
                client.get(
                    "/v1/ai/status", headers=draft_session(client, organizations, role)
                ).status_code
                == 403
            )
        other = {**headers, "X-Organization-ID": str(organizations.unrelated)}
        assert client.get("/v1/ai/status", headers=other).status_code in (403, 404)
        assert probes == ["llama3.1:8b"]

    # On a fresh application (empty cache), refused callers never reach the probe.
    fresh = []

    def counted(settings):
        fresh.append(settings.model)
        return Health("ok", "available", 1)

    with ai_client(organizations, local, counted) as client:
        for role in ("analyst", "reviewer"):
            refused = client.get(
                "/v1/ai/status", headers=draft_session(client, organizations, role)
            )
            assert refused.status_code == 403
        assert fresh == []

    down = Health("unreachable", "connection failed", 3000)
    with ai_client(organizations, local, lambda _: down) as client:
        body = client.get(
            "/v1/ai/status", headers=draft_session(client, organizations, "owner")
        ).json()
        assert (
            body["mode"] == "rule_only" and "connection failed" in body["mode_reason"]
        )
        assert body["local"]["state"] == "unreachable"
    with ai_client(organizations) as client:
        body = client.get(
            "/v1/ai/status", headers=draft_session(client, organizations, "lead")
        ).json()
        assert body["mode"] == "rule_only" and body["local"] is None
        assert body["mode_reason"] == "No local model is configured."


def test_the_local_model_must_be_private_and_fully_configured(monkeypatch):
    from apps.api.main import local_model_from_environment

    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    assert local_model_from_environment() is None
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    with pytest.raises(RuntimeError):
        local_model_from_environment()
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.1:8b")
    assert local_model_from_environment().model == "llama3.1:8b"
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://api.example.com")
    with pytest.raises(ValueError):
        local_model_from_environment()


# --- M6-09 report snapshots ---------------------------------------------------------


def test_report_snapshot_is_immutable_and_holds_only_reviewed_findings(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "snapshot"
    )
    route = f"/v1/engagements/{engagement}/report-snapshots"
    made = []
    for title in ("Legacy TLS protocol versions enabled", "Weak SSH ciphers offered"):
        made.append(
            upload_client.post(
                f"/v1/engagements/{engagement}/findings",
                json={**draft_body(asset_id, service_id, observation), "title": title},
                headers=plain,
            ).json()
        )
    confirmed, candidate = made
    scored = upload_client.post(
        f"/v1/findings/{confirmed['id']}/cvss",
        json={
            "vector": "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N",
            "revision": confirmed["revision"],
            "rationale": "Reachable; downgrade needs an on-path attacker",
        },
        headers=plain,
    ).json()
    decided = review(
        upload_client,
        organizations,
        confirmed,
        "confirm",
        "Configuration export reviewed",
        scored["revision"],
    )
    assert decided.status_code == 200, decided.text

    created = upload_client.post(route, headers=plain)
    assert created.status_code == 201, created.text
    first = created.json()
    assert first["revision"] == 1 and first["scope_revision"] == 1
    assert len(first["content_sha256"]) == 64
    detail = upload_client.get(f"/v1/report-snapshots/{first['id']}", headers=plain)
    assert detail.status_code == 200
    content = detail.json()["content"]
    # Exactly the stored text is what was hashed.
    assert (
        hashlib.sha256(canonical(content).encode()).hexdigest()
        == first["content_sha256"]
    )
    assert [f["id"] for f in content["findings"]] == [confirmed["id"]]
    finding = content["findings"][0]
    assert finding["severity"]["rating"] == "medium"
    assert finding["severity"]["rationale"].startswith("Reachable")
    assert finding["review"]["reason"] == "Configuration export reviewed"
    assert finding["evidence"] and finding["evidence"][0]["artifact_sha256"]
    assert finding["affected"][0]["asset"]
    assert content["findings_not_reported"]["candidate"] == 1
    assert content["severity_distribution"]["medium"] == 1
    assert content["scope"]["revision"] == 1 and content["scope"]["targets"]
    assert content["methodology"]["catalog"] and content["coverage"]["checks"]
    assert content["limitations"]["standing"]
    assert candidate["title"] not in detail.text

    # Later changes do not reach an existing snapshot; a new one is a new revision.
    upload_client.post(
        f"/v1/findings/{candidate['id']}/edit",
        json={"summary": "Changed later", "reason": "Analyst update", "revision": 1},
        headers=plain,
    )
    again = upload_client.get(f"/v1/report-snapshots/{first['id']}", headers=plain)
    assert again.json()["content"] == content
    second = upload_client.post(route, headers=plain).json()
    assert second["revision"] == 2
    listed = upload_client.get(route, headers=plain).json()
    assert [s["revision"] for s in listed] == [2, 1]

    # M6-10: exports are rendered from the stored snapshot only, byte for byte.
    exports = f"/v1/report-snapshots/{first['id']}/exports"
    report = upload_client.get(f"{exports}/report.md", headers=plain)
    assert report.status_code == 200, report.text
    assert report.headers["content-type"].startswith("text/markdown")
    assert report.headers["x-snapshot-sha256"] == first["content_sha256"]
    assert "attachment" in report.headers["content-disposition"]
    assert report.content == render_markdown(content, first).encode()
    assert "Weak SSH ciphers offered" not in report.text  # Not confirmed then.
    assert upload_client.get(f"{exports}/report.md", headers=plain).content == (
        report.content
    )
    remediation = upload_client.get(f"{exports}/remediation.csv", headers=plain)
    assert remediation.text == remediation_csv(content)
    assert confirmed["id"] in remediation.text
    assert upload_client.get(f"{exports}/coverage.csv", headers=plain).text == (
        coverage_csv(content)
    )
    assert upload_client.get(f"{exports}/other.txt", headers=plain).status_code == 422

    # No role can change or remove a snapshot, not even the table owner.
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                update(ReportSnapshot)
                .where(ReportSnapshot.id == UUID(first["id"]))
                .values(content="{}")
            )
    with organizations.admin.begin() as connection:
        for statement in (
            update(ReportSnapshot)
            .where(ReportSnapshot.id == UUID(first["id"]))
            .values(content_sha256="0" * 64),
            delete(ReportSnapshot).where(ReportSnapshot.id == UUID(first["id"])),
        ):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(statement)
        # A hash that does not match the text is refused at insert.
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                insert(ReportSnapshot).values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    revision=99,
                    schema_version="pn.report-snapshot.v1",
                    scope_revision=1,
                    content="{}",
                    content_sha256="0" * 64,
                    created_by=organizations.people["lead"],
                )
            )

    # Reviewers read snapshots; they cannot create one. Analysts and others: nothing.
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        assert upload_client.get(route, headers=reviewer).status_code == 200
        assert (
            upload_client.get(
                f"/v1/report-snapshots/{first['id']}", headers=reviewer
            ).status_code
            == 200
        )
        assert upload_client.post(route, headers=reviewer).status_code == 403
    with other_session(upload_client, organizations, "analyst") as analyst:
        assert upload_client.get(route, headers=analyst).status_code == 403
        assert (
            upload_client.get(f"{exports}/report.md", headers=analyst).status_code
            == 403
        )
    other = {**plain, "X-Organization-ID": str(organizations.unrelated)}
    assert (
        upload_client.get(
            f"/v1/report-snapshots/{first['id']}", headers=other
        ).status_code
        == 404
    )


def test_a_snapshot_needs_an_approved_scope(client, organizations):
    headers = draft_session(client, organizations, "lead")
    created = client.post(
        "/v1/engagements",
        json={"name": "No scope yet", "assessment_type": "network"},
        headers={**headers, "Idempotency-Key": "snapshot-no-scope"},
    ).json()
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    refused = client.post(
        f"/v1/engagements/{created['id']}/report-snapshots", headers=plain
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "scope_never_approved"


# --- M6-11 narrative drafts -------------------------------------------------------


def test_narrative_draft_flags_invalid_claims_and_reviewers_see_it(
    organizations, artifact_store
):
    model = MockProvider()
    with make_client(
        organizations, artifact_store, sandbox_runner, 4096, model_provider=model
    ) as client:
        engagement, plain, asset_id, service_id, observation = finding_setup(
            client, organizations, "narrative"
        )
        made = client.post(
            f"/v1/engagements/{engagement}/findings",
            json=draft_body(asset_id, service_id, observation),
            headers=plain,
        ).json()
        decided = review(
            client, organizations, made, "confirm", "Export reviewed", made["revision"]
        )
        assert decided.status_code == 200, decided.text
        snapshot = client.post(
            f"/v1/engagements/{engagement}/report-snapshots", headers=plain
        ).json()
        content = client.get(
            f"/v1/report-snapshots/{snapshot['id']}", headers=plain
        ).json()["content"]
        finding = content["findings"][0]
        link = finding["evidence"][0]["link_id"]
        model.script.append(
            json.dumps(
                {
                    "sections": [
                        {
                            "heading": "Summary",
                            "paragraphs": [
                                {
                                    "text": "Legacy TLS versions are accepted.",
                                    "claims": [
                                        {
                                            "finding_id": finding["id"],
                                            "evidence_link_ids": [link],
                                        }
                                    ],
                                },
                                {
                                    "text": "A critical issue was exploited on 203.0.113.9.",
                                    "claims": [{"finding_id": str(uuid4())}],
                                },
                            ],
                        }
                    ]
                }
            )
        )
        route = f"/v1/report-snapshots/{snapshot['id']}/narratives"
        created = client.post(route, headers=plain)
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["invalid_paragraphs"] == 1 and body["provider"] == "mock"
        # The model saw only the snapshot's facts, as untrusted data.
        request = model.requests[-1]
        assert all(m.untrusted for m in request.messages[1:])
        assert finding["id"] in request.messages[0].content

        with other_session(client, organizations, "reviewer") as reviewer:
            listed = client.get(route, headers=reviewer)
            assert [n["id"] for n in listed.json()] == [body["id"]]
            detail = client.get(
                f"/v1/report-narratives/{body['id']}", headers=reviewer
            ).json()
            assert client.post(route, headers=reviewer).status_code == 403
        good, bad = detail["content"]["sections"][0]["paragraphs"]
        assert good["problems"] == []
        assert {p.split(":")[0] for p in bad["problems"]} == {"unknown_finding"}

        # M6-12: release checks block the invalid claim and the fixture placeholder,
        # without repeating any matched text.
        qa = client.get(
            f"/v1/report-snapshots/{snapshot['id']}/qa?narrative={body['id']}",
            headers=plain,
        )
        assert qa.status_code == 200, qa.text
        result = qa.json()
        assert result["passed"] is False
        assert {"unsupported_claim", "placeholder"} <= {
            b["check"] for b in result["blockers"]
        }
        assert "SYNTHETIC" not in qa.text
        other = client.post(
            f"/v1/engagements/{engagement}/report-snapshots", headers=plain
        ).json()
        assert (
            client.get(
                f"/v1/report-snapshots/{other['id']}/qa?narrative={body['id']}",
                headers=plain,
            ).status_code
            == 404
        )

        # Without a usable answer: no draft is stored, and the use is recorded.
        model.script.extend([RuntimeError("down")])
        refused = client.post(route, headers=plain)
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "model_unavailable"
        assert len(client.get(route, headers=plain).json()) == 1
        with as_member(organizations, "lead") as (connection, _):
            tasks = connection.execute(
                select(ModelUsage.mode).where(
                    ModelUsage.task == "report_narrative",
                    ModelUsage.engagement_id == engagement,
                )
            ).scalars()
            assert sorted(tasks) == ["model", "rule_only"]
            with pytest.raises(ProgrammingError), connection.begin_nested():
                connection.execute(update(ReportNarrative).values(content="{}"))


# --- M6-13 release and amendment ---------------------------------------------------


def clean_snapshot(organizations, engagement, revision, title):
    """A snapshot as the builder would store it, from synthetic report content."""
    from tests.test_report_export import CONTENT

    content = {
        **CONTENT,
        "engagement": {**CONTENT["engagement"], "id": str(engagement)},
    }
    # One stable finding ID per engagement, so later snapshots describe the same one.
    finding_id = str(uuid5(NAMESPACE_URL, f"pn-test-finding-{engagement}"))
    content["findings"] = [{**CONTENT["findings"][1], "id": finding_id, "title": title}]
    text = canonical(content)
    snapshot_id = uuid4()
    with organizations.admin.begin() as connection:
        connection.execute(
            insert(ReportSnapshot).values(
                id=snapshot_id,
                org_id=organizations.org,
                engagement_id=engagement,
                revision=revision,
                schema_version="pn.report-snapshot.v1",
                scope_revision=1,
                content=text,
                content_sha256=hashlib.sha256(text.encode()).hexdigest(),
                created_by=organizations.people["lead"],
            )
        )
    return str(snapshot_id), text


def test_a_revoked_authorization_blocks_release_of_an_earlier_snapshot(
    upload_client, organizations, artifact_store
):
    """P-01: a snapshot taken under a scope that is later revoked cannot be released."""
    engagement, _, headers = approved_scope(upload_client, organizations, "p01-revoke")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    snapshot, _ = clean_snapshot(organizations, engagement, 2, "Legacy TLS")
    qa = upload_client.get(f"/v1/report-snapshots/{snapshot}/qa", headers=plain)
    assert qa.status_code == 200 and qa.json()["passed"], qa.text
    scope = upload_client.get(
        f"/v1/engagements/{engagement}/authorization", headers=plain
    ).json()["scope_revision_id"]
    revoked = upload_client.post(
        f"/v1/scope-revisions/{scope}/revocation", headers=headers
    )
    assert revoked.status_code == 200, revoked.text
    qa = upload_client.get(f"/v1/report-snapshots/{snapshot}/qa", headers=plain).json()
    assert [(b["check"], b["detail"]) for b in qa["blockers"]] == [
        (
            "authorization",
            "the scope revision is no longer approved (revoked, or reset by a stop); take a new snapshot under the current scope",
        )
    ]
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        blocked = upload_client.post(
            f"/v1/report-snapshots/{snapshot}/releases",
            json={"reason": "Reviewed against the evidence and QA"},
            headers=reviewer,
        )
    assert blocked.status_code == 409
    assert {b["check"] for b in blocked.json()["detail"]["blockers"]} == {
        "authorization"
    }


def test_no_model_sees_an_engagement_whose_client_refused_ai(
    organizations, artifact_store
):
    """P-01: with ai_processing "none", narrative drafting is refused before any call."""
    model = MockProvider()
    with make_client(
        organizations, artifact_store, sandbox_runner, 4096, model_provider=model
    ) as client:
        engagement, plain, asset_id, service_id, observation = finding_setup(
            client, organizations, "p01-no-ai", ai_processing="none"
        )
        made = client.post(
            f"/v1/engagements/{engagement}/findings",
            json=draft_body(asset_id, service_id, observation),
            headers=plain,
        ).json()
        decided = review(
            client, organizations, made, "confirm", "Export reviewed", made["revision"]
        )
        assert decided.status_code == 200, decided.text
        snapshot = client.post(
            f"/v1/engagements/{engagement}/report-snapshots", headers=plain
        ).json()
        content = client.get(
            f"/v1/report-snapshots/{snapshot['id']}", headers=plain
        ).json()["content"]
        assert content["scope"]["ai_processing"] == "none"
        assert content["scope"]["client_authorizer"] == "Synthetic client CISO"
        # P-02: the source of each item and its original time are frozen too.
        cited = content["findings"][0]
        assert cited["provenance"] == "analyst_supplied"
        assert cited["evidence"][0]["provenance"] == "scanner_supplied"
        assert cited["evidence"][0]["parser"]
        assert cited["evidence"][0]["received_at"]
        assert "observed_at" in cited["evidence"][0]
        assert cited["vendor_references"] == []
        detail = client.get(f"/v1/findings/{made['id']}", headers=plain).json()
        assert detail["provenance"] == "analyst_supplied"
        assert detail["evidence"][0]["provenance"] == "scanner_supplied"
        assert detail["evidence"][0]["received_at"]
        refused = client.post(
            f"/v1/report-snapshots/{snapshot['id']}/narratives", headers=plain
        )
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "ai_not_permitted"
        assert model.requests == []


def test_only_a_reviewer_releases_a_checked_snapshot_and_amendments_preserve_it(
    upload_client, organizations, artifact_store
):
    engagement, _, headers = approved_scope(upload_client, organizations, "release")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    reason = {"reason": "Reviewed against the evidence and QA"}
    # The fixture's synthetic authorization reference is placeholder text: blocked.
    fixture = upload_client.post(
        f"/v1/engagements/{engagement}/report-snapshots", headers=plain
    ).json()
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        blocked = upload_client.post(
            f"/v1/report-snapshots/{fixture['id']}/releases",
            json=reason,
            headers=reviewer,
        )
        assert blocked.status_code == 409
        detail = blocked.json()["detail"]
        assert detail["code"] == "qa_blocked"
        assert "placeholder" in {b["check"] for b in detail["blockers"]}
        assert "SYNTHETIC" not in blocked.text

    first, first_text = clean_snapshot(organizations, engagement, 2, "Legacy TLS")
    second, _ = clean_snapshot(organizations, engagement, 3, "Legacy TLS (corrected)")
    route = f"/v1/report-snapshots/{first}/releases"
    exported = f"/v1/report-snapshots/{first}/exports/report.md"
    draft = upload_client.get(exported, headers=plain)
    assert draft.headers["x-report-status"] == "draft"
    assert "DRAFT: not released" in draft.text
    assert "report-r2-draft.md" in draft.headers["content-disposition"]
    # The lead who built it cannot release it; neither can an analyst.
    assert upload_client.post(route, json=reason, headers=plain).status_code == 403
    with other_session(upload_client, organizations, "analyst") as analyst:
        assert (
            upload_client.post(route, json=reason, headers=analyst).status_code == 403
        )
    # Nor can the lead bypass the API: row security refuses the insert.
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                insert(ReportRelease).values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    snapshot_id=UUID(first),
                    snapshot_sha256=hashlib.sha256(first_text.encode()).hexdigest(),
                    reason="Lead releasing alone",
                    qa_passed=True,
                    approved_by=organizations.people["lead"],
                )
            )

    with other_session(upload_client, organizations, "reviewer") as reviewer:
        short = upload_client.post(route, json={"reason": "ok"}, headers=reviewer)
        assert short.status_code == 422
        released = upload_client.post(route, json=reason, headers=reviewer)
        assert released.status_code == 201, released.text
        original = released.json()
        assert original["amends_release_id"] is None
        final = upload_client.get(exported, headers=plain)
        assert final.headers["x-report-status"] == "released"
        assert "DRAFT" not in final.text and original["id"] in final.text
        assert "report-r2-released.md" in final.headers["content-disposition"]
        # A second first release is refused; a change is an amendment.
        again = upload_client.post(
            f"/v1/report-snapshots/{second}/releases", json=reason, headers=reviewer
        )
        assert again.json()["detail"]["code"] == "already_released"
        backwards = upload_client.post(
            f"/v1/report-snapshots/{fixture['id']}/releases",
            json={**reason, "amends_release_id": original["id"]},
            headers=reviewer,
        )
        assert backwards.status_code == 409  # QA, and older than the release.
        amended = upload_client.post(
            f"/v1/report-snapshots/{second}/releases",
            json={**reason, "amends_release_id": original["id"]},
            headers=reviewer,
        )
        assert amended.status_code == 201, amended.text
        twice = upload_client.post(
            f"/v1/report-snapshots/{second}/releases",
            json={**reason, "amends_release_id": original["id"]},
            headers=reviewer,
        )
        assert twice.json()["detail"]["code"] == "already_amended"
    listed = upload_client.get(
        f"/v1/engagements/{engagement}/releases", headers=plain
    ).json()
    # M6-15: a dry run of the release maps the snapshot's findings and sends nothing.
    preview = upload_client.get(
        f"/v1/report-releases/{original['id']}/export-preview", headers=plain
    )
    assert preview.status_code == 200, preview.text
    shown = preview.json()
    assert shown["template_verified_against"] is None
    assert [f["payload"]["title"] for f in shown["findings"]] == ["Legacy TLS"]
    assert shown["findings"][0]["payload"]["pn_finding_id"]
    assert (
        upload_client.get(
            f"/v1/report-releases/{uuid4()}/export-preview", headers=plain
        ).status_code
        == 404
    )
    assert [r["id"] for r in listed] == [original["id"], amended.json()["id"]]
    # The original release and its snapshot are untouched and cannot be changed.
    detail = upload_client.get(f"/v1/report-snapshots/{first}", headers=plain).json()
    assert canonical(detail["content"]) == first_text
    # The database itself refuses an amendment that does not move forward.
    third, third_text = clean_snapshot(organizations, engagement, 4, "Later")
    with as_member(organizations, "reviewer") as (connection, _):
        with pytest.raises(IntegrityError, match="newer snapshot"):
            with connection.begin_nested():
                connection.execute(
                    insert(ReportRelease).values(
                        org_id=organizations.org,
                        engagement_id=engagement,
                        snapshot_id=UUID(first),
                        snapshot_sha256=hashlib.sha256(first_text.encode()).hexdigest(),
                        amends_release_id=UUID(amended.json()["id"]),
                        reason="Amending with an older snapshot",
                        qa_passed=True,
                        approved_by=organizations.people["reviewer"],
                    )
                )
        # And a release must name the snapshot's exact content.
        with pytest.raises(IntegrityError, match="snapshot content"):
            with connection.begin_nested():
                connection.execute(
                    insert(ReportRelease).values(
                        org_id=organizations.org,
                        engagement_id=engagement,
                        snapshot_id=UUID(third),
                        snapshot_sha256="0" * 64,
                        amends_release_id=UUID(amended.json()["id"]),
                        reason="Wrong content hash here",
                        qa_passed=True,
                        approved_by=organizations.people["reviewer"],
                    )
                )
    with organizations.admin.begin() as connection:
        for statement in (
            update(ReportRelease).values(reason="Rewritten later on"),
            delete(ReportRelease),
        ):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(statement)


# --- M6-15/16 draft export ------------------------------------------------------------


def test_export_retries_never_duplicate_and_remote_edits_are_not_overwritten(
    organizations, artifact_store, upload_client
):
    from packages.integrations.remote_reports import MemoryRemote

    remote = MemoryRemote(lose_next_create=1)
    with make_client(
        organizations, artifact_store, sandbox_runner, 4096, export_remote=remote
    ) as client:
        engagement, _, headers = approved_scope(client, organizations, "export")
        plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
        first, _ = clean_snapshot(organizations, engagement, 1, "Legacy TLS")
        second, _ = clean_snapshot(organizations, engagement, 2, "Legacy TLS v2")
        reason = {"reason": "Reviewed against the evidence and QA"}
        with other_session(client, organizations, "reviewer") as reviewer:
            release = client.post(
                f"/v1/report-snapshots/{first}/releases", json=reason, headers=reviewer
            ).json()
            amendment = client.post(
                f"/v1/report-snapshots/{second}/releases",
                json={**reason, "amends_release_id": release["id"]},
                headers=reviewer,
            ).json()
            assert (
                client.post(
                    f"/v1/report-releases/{release['id']}/exports",
                    json={"project_ref": "p1"},
                    headers=reviewer,
                ).status_code
                == 403
            )

        def send(release_id, project):
            response = client.post(
                f"/v1/report-releases/{release_id}/exports",
                json={"project_ref": project},
                headers=plain,
            )
            assert response.status_code == 200, response.text
            return response.json()

        # The create's response is lost: the ledger says pending, nothing is assumed.
        assert send(release["id"], "p1")["pending"] == 1
        # The retry finds the copy by PN finding ID and adopts it: no duplicate.
        assert send(release["id"], "p1")["unchanged"] == 1
        assert send(release["id"], "p1")["unchanged"] == 1
        assert len(remote.projects["p1"]) == 1
        # An analyst edits the remote draft; the amendment does not overwrite it.
        (remote_id,) = remote.projects["p1"]
        remote.edit("p1", remote_id, summary="Analyst wording")
        assert send(amendment["id"], "p1")["conflict"] == 1
        assert remote.projects["p1"][remote_id].payload["summary"] == "Analyst wording"
        # Untouched remote copies are updated by the amendment, still not duplicated.
        assert send(release["id"], "p2")["created"] == 1
        assert send(amendment["id"], "p2")["updated"] == 1
        (copy_id,) = remote.projects["p2"]
        assert remote.projects["p2"][copy_id].payload["title"] == "Legacy TLS v2"
        # A remote record that disappeared is not recreated silently.
        del remote.projects["p2"][copy_id]
        assert send(amendment["id"], "p2")["manual"] == 1
        assert remote.projects["p2"] == {}
        # H-08: the remote commits, then the client times out with a raw transport
        # error. The attempt is pending (outcome unknown); the retry adopts the
        # committed copy by PN finding ID instead of creating a second one.
        remote.timeout_next_create = 1
        assert send(release["id"], "p3")["pending"] == 1
        assert len(remote.projects["p3"]) == 1
        assert send(release["id"], "p3")["unchanged"] == 1
        assert len(remote.projects["p3"]) == 1
        records = client.get(
            f"/v1/report-releases/{amendment['id']}/exports", headers=plain
        ).json()
        assert {(r["project_ref"], r["state"]) for r in records} == {
            ("p1", "conflict"),
            ("p2", "manual"),
        }
        assert remote.calls.count("create") == 3
    # With no reporting tool configured, nothing is sent.
    lead = {
        k: v
        for k, v in draft_session(upload_client, organizations, "lead").items()
        if k != "Idempotency-Key"
    }
    unconfigured = upload_client.post(
        f"/v1/report-releases/{release['id']}/exports",
        json={"project_ref": "p1"},
        headers=lead,
    )
    assert unconfigured.json()["detail"]["code"] == "export_target_unconfigured"


def test_concurrent_exports_of_one_release_create_one_remote_record(
    organizations, artifact_store
):
    from packages.integrations.remote_reports import MemoryRemote

    entered, go = threading.Event(), threading.Event()

    class PausingRemote(MemoryRemote):
        def find_by_marker(self, project, finding_id):
            found = super().find_by_marker(project, finding_id)
            if not entered.is_set():
                entered.set()
                go.wait(10)  # The first request stalls between lookup and create.
            return found

    remote = PausingRemote()
    with make_client(
        organizations, artifact_store, sandbox_runner, 4096, export_remote=remote
    ) as client:
        engagement, _, headers = approved_scope(client, organizations, "export-race")
        plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
        snapshot, _ = clean_snapshot(organizations, engagement, 1, "Legacy TLS")
        with other_session(client, organizations, "reviewer") as reviewer:
            release = client.post(
                f"/v1/report-snapshots/{snapshot}/releases",
                json={"reason": "Reviewed against the evidence and QA"},
                headers=reviewer,
            ).json()
        route = f"/v1/report-releases/{release['id']}/exports"
        results = {}

        def first():
            results["first"] = client.post(
                route, json={"project_ref": "p1"}, headers=plain
            ).json()

        worker = threading.Thread(target=first)
        worker.start()
        assert entered.wait(10)
        # A retry while the first request is mid-flight sends nothing.
        results["second"] = client.post(
            route, json={"project_ref": "p1"}, headers=plain
        ).json()
        go.set()
        worker.join(15)
    assert results["second"].get("in_progress") == 1, results
    assert results["first"].get("created") == 1, results
    assert len(remote.projects["p1"]) == 1 and remote.calls.count("create") == 1


def test_concurrent_exports_of_a_release_and_its_amendment_create_one_record(
    organizations, artifact_store
):
    """The claim is per finding and project, across releases."""
    from packages.integrations.remote_reports import MemoryRemote

    entered, go = threading.Event(), threading.Event()

    class PausingRemote(MemoryRemote):
        def find_by_marker(self, project, finding_id):
            found = super().find_by_marker(project, finding_id)
            if not entered.is_set():
                entered.set()
                go.wait(10)
            return found

    remote = PausingRemote()
    with make_client(
        organizations, artifact_store, sandbox_runner, 4096, export_remote=remote
    ) as client:
        engagement, _, headers = approved_scope(client, organizations, "cross-race")
        plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
        first, _ = clean_snapshot(organizations, engagement, 1, "Legacy TLS")
        second, _ = clean_snapshot(organizations, engagement, 2, "Legacy TLS v2")
        reason = {"reason": "Reviewed against the evidence and QA"}
        with other_session(client, organizations, "reviewer") as reviewer:
            original = client.post(
                f"/v1/report-snapshots/{first}/releases", json=reason, headers=reviewer
            ).json()
            amended = client.post(
                f"/v1/report-snapshots/{second}/releases",
                json={**reason, "amends_release_id": original["id"]},
                headers=reviewer,
            ).json()
        results = {}

        def first_export():
            results["original"] = client.post(
                f"/v1/report-releases/{original['id']}/exports",
                json={"project_ref": "p1"},
                headers=plain,
            ).json()

        worker = threading.Thread(target=first_export)
        worker.start()
        assert entered.wait(10)
        results["amended"] = client.post(
            f"/v1/report-releases/{amended['id']}/exports",
            json={"project_ref": "p1"},
            headers=plain,
        ).json()
        go.set()
        worker.join(15)
        assert results["amended"].get("in_progress") == 1, results
        assert results["original"].get("created") == 1, results
        assert remote.calls.count("create") == 1 and len(remote.projects["p1"]) == 1
        # Once the first request is done, the amendment goes through as an update.
        later = client.post(
            f"/v1/report-releases/{amended['id']}/exports",
            json={"project_ref": "p1"},
            headers=plain,
        ).json()
        assert later.get("updated") == 1, later
        assert len(remote.projects["p1"]) == 1


# --- M6-17 retest lifecycle ---------------------------------------------------------


def test_retests_link_new_evidence_and_never_change_the_finding(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, "retest"
    )
    made = [
        upload_client.post(
            f"/v1/engagements/{engagement}/findings",
            json={**draft_body(asset_id, service_id, observation), "title": title},
            headers=plain,
        ).json()
        for title in ("Legacy TLS protocol versions enabled", "Unconfirmed banner")
    ]
    confirmed, candidate = made
    assert (
        review(
            upload_client,
            organizations,
            confirmed,
            "confirm",
            "Export reviewed",
            confirmed["revision"],
        ).status_code
        == 200
    )
    finding_route = f"/v1/findings/{confirmed['id']}"
    before = upload_client.get(finding_route, headers=plain).json()
    history = upload_client.get(finding_route + "/revisions", headers=plain).json()

    assert (
        upload_client.post(
            f"/v1/findings/{candidate['id']}/retests", json={}, headers=plain
        ).json()["detail"]["code"]
        == "finding_not_confirmed"
    )
    scheduled = upload_client.post(
        finding_route + "/retests", json={"scheduled_for": "2027-01-15"}, headers=plain
    )
    assert scheduled.status_code == 201, scheduled.text
    retest = scheduled.json()["id"]
    again = upload_client.post(finding_route + "/retests", json={}, headers=plain)
    assert again.json()["detail"]["code"] == "retest_already_open"

    decision = f"/v1/retests/{retest}/decision"
    fixed = {"disposition": "fixed", "reason": "Retest shows only TLS 1.2 and 1.3"}
    # The lead who scheduled it cannot close it.
    assert upload_client.post(decision, json=fixed, headers=plain).status_code == 403
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        early = upload_client.post(decision, json=fixed, headers=reviewer)
        assert early.json()["detail"]["code"] == "evidence_required"
    # The evidence the finding was confirmed on is not retest evidence.
    old = upload_client.post(
        f"/v1/retests/{retest}/evidence",
        json={
            "artifact_id": observation["artifact_id"],
            "observation_id": observation["id"],
            "locator": observation["locator"],
            "relation": "shows_fixed",
        },
        headers=plain,
    )
    assert old.json()["detail"]["code"] == "evidence_not_new"
    fresh = upload_client.post(
        f"/v1/engagements/{engagement}/notes",
        json={"text": "Retest scan: only TLS 1.2 and 1.3 offered on 192.0.2.10"},
        headers=plain,
    ).json()
    link = upload_client.post(
        f"/v1/retests/{retest}/evidence",
        json={"artifact_id": fresh["id"], "locator": "note", "relation": "shows_fixed"},
        headers=plain,
    )
    assert link.status_code == 201, link.text
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        closed = upload_client.post(decision, json=fixed, headers=reviewer)
        assert closed.status_code == 200, closed.text
        assert (
            upload_client.post(decision, json=fixed, headers=reviewer).json()["detail"][
                "code"
            ]
            == "retest_closed"
        )
    late = upload_client.post(
        f"/v1/retests/{retest}/evidence",
        json={"artifact_id": fresh["id"], "locator": "note", "relation": "context"},
        headers=plain,
    )
    assert late.json()["detail"]["code"] == "retest_closed"

    # A second round: accepted risk needs a reason, not evidence.
    second = upload_client.post(
        finding_route + "/retests", json={}, headers=plain
    ).json()
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        accepted = upload_client.post(
            f"/v1/retests/{second['id']}/decision",
            json={"disposition": "accepted_risk", "reason": "Client accepted the risk"},
            headers=reviewer,
        )
        assert accepted.status_code == 200, accepted.text
        rounds = upload_client.get(finding_route + "/retests", headers=reviewer).json()
    assert [(r["round"], r["disposition"]) for r in rounds] == [
        (1, "fixed"),
        (2, "accepted_risk"),
    ]
    assert rounds[0]["evidence"][0]["relation"] == "shows_fixed"
    assert rounds[0]["scheduled_for"] == "2027-01-15"

    # The finding and its history are untouched.
    after = upload_client.get(finding_route, headers=plain).json()
    assert (after["status"], after["revision"]) == ("confirmed", before["revision"])
    assert upload_client.get(finding_route + "/revisions", headers=plain).json() == (
        history
    )
    # Closed rounds and their evidence cannot be changed or removed by anyone.
    with organizations.admin.begin() as connection:
        for statement in (
            update(Retest)
            .where(Retest.id == UUID(retest))
            .values(reason="Rewritten afterwards"),
            delete(Retest),
            delete(RetestEvidence),
        ):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(statement)
    with other_session(upload_client, organizations, "analyst") as analyst:
        assert (
            upload_client.get(finding_route + "/retests", headers=analyst).status_code
            == 403
        )


# --- G6 gate: synthetic import to reviewed report, and retest ----------------------


def test_g6_import_to_reviewed_report_and_retest(
    upload_client, organizations, artifact_store
):
    """The whole review path on synthetic evidence, through the API only."""
    review_path(upload_client, organizations, "g6")


def review_path(upload_client, organizations, key):
    """Import, finding, score, review, snapshot, QA, release, retest. Returns the
    engagement, the lead's headers and the snapshot."""
    engagement, plain, asset_id, service_id, observation = finding_setup(
        upload_client, organizations, key, reference=f"SOW-{key.upper()}-0001"
    )
    finding = upload_client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    scored = upload_client.post(
        f"/v1/findings/{finding['id']}/cvss",
        json={
            "vector": "CVSS:3.1/AV:N/AC:H/PR:N/UI:N/S:U/C:H/I:N/A:N",
            "rationale": "Network reachable; downgrade needs an on-path attacker",
            "revision": finding["revision"],
        },
        headers=plain,
    ).json()
    assert (
        review(
            upload_client,
            organizations,
            scored,
            "confirm",
            "Configuration export and scan agree",
            scored["revision"],
        ).status_code
        == 200
    )
    snapshot = upload_client.post(
        f"/v1/engagements/{engagement}/report-snapshots", headers=plain
    ).json()
    report = upload_client.get(
        f"/v1/report-snapshots/{snapshot['id']}/exports/report.md", headers=plain
    )
    assert finding["title"] in report.text and "5.9 (medium)" in report.text
    qa = upload_client.get(
        f"/v1/report-snapshots/{snapshot['id']}/qa", headers=plain
    ).json()
    assert qa["passed"], qa["blockers"]
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        released = upload_client.post(
            f"/v1/report-snapshots/{snapshot['id']}/releases",
            json={"reason": "Reviewed findings, evidence and checks"},
            headers=reviewer,
        )
        assert released.status_code == 201, released.text
    preview = upload_client.get(
        f"/v1/report-releases/{released.json()['id']}/export-preview", headers=plain
    ).json()
    assert preview["exportable"], preview["findings"]

    # Retest: new evidence, an independent decision, the finding unchanged.
    retest = upload_client.post(
        f"/v1/findings/{finding['id']}/retests", json={}, headers=plain
    ).json()["id"]
    rescan = upload_client.post(
        f"/v1/engagements/{engagement}/notes",
        json={"text": "Retest: legacy TLS still accepted on 192.0.2.10"},
        headers=plain,
    ).json()
    assert (
        upload_client.post(
            f"/v1/retests/{retest}/evidence",
            json={
                "artifact_id": rescan["id"],
                "locator": "note",
                "relation": "shows_present",
            },
            headers=plain,
        ).status_code
        == 201
    )
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        closed = upload_client.post(
            f"/v1/retests/{retest}/decision",
            json={"disposition": "still_open", "reason": "Legacy TLS still accepted"},
            headers=reviewer,
        )
        assert closed.status_code == 200, closed.text
    after = upload_client.get(f"/v1/findings/{finding['id']}", headers=plain).json()
    assert after["status"] == "confirmed"
    # The released snapshot is exactly what was reviewed, unchanged.
    stored = upload_client.get(
        f"/v1/report-snapshots/{snapshot['id']}", headers=plain
    ).json()
    assert stored["content_sha256"] == snapshot["content_sha256"]
    return engagement, plain, snapshot


# --- H-01 degraded modes: no model, no queue ---------------------------------------


def test_h01_offline_review_path_works_with_the_model_down_and_no_worker(
    organizations, artifact_store
):
    """The model is configured but unreachable and no worker drains the queue: the
    whole evidence-to-released-report path still works, model features say so
    plainly, and the circuit breaker stops calling the dead model."""
    from packages.ai.contracts import ProviderError

    dead = MockProvider([ProviderError("connection refused")] * 50)
    with make_client(
        organizations, artifact_store, sandbox_runner, 4096, model_provider=dead
    ) as client:
        engagement, plain, snapshot = review_path(client, organizations, "h01")
        # Queued work nobody runs: it waits, visible, and blocks nothing above.
        with as_member(organizations, "lead") as (connection, _):
            run = create_run(
                connection,
                org_id=organizations.org,
                engagement_id=engagement,
                actor=organizations.people["lead"],
                purpose="offline",
            )
            queued_task(connection, organizations, engagement, run, "offline-a")
        with organizations.admin.connect() as connection:
            waiting = connection.execute(
                text(
                    "SELECT count(*) FROM sentinel.tasks "
                    "WHERE engagement_id = :e AND state = 'queued'"
                ),
                {"e": engagement},
            ).scalar_one()
        assert waiting == 1
        # Model features degrade with a clear reason, never a server error.
        route = f"/v1/report-snapshots/{snapshot['id']}/narratives"
        answers = [client.post(route, headers=plain) for _ in range(5)]
        assert {a.status_code for a in answers} == {409}, [a.text for a in answers]
        assert all("model_unavailable" in a.text for a in answers)
        # After three failures the circuit is open: the dead model is not called.
        assert len(dead.requests) == 3
        status = client.get("/v1/ai/status", headers=plain).json()
        assert status["mode"] == "rule_only"
        # Manual work continues: a note and the report export still work.
        assert (
            client.post(
                f"/v1/engagements/{engagement}/notes",
                json={"text": "Manual observation while offline"},
                headers=plain,
            ).status_code
            == 201
        )
        report = client.get(
            f"/v1/report-snapshots/{snapshot['id']}/exports/report.md", headers=plain
        )
        assert report.status_code == 200


# --- M4-09 curated knowledge documents -----------------------------------------------


def knowledge_values(**changes):
    return {
        "namespace": "tenant",
        "title": "Synthetic TLS hardening guide",
        "source_name": "synthetic-tls-guide",
        "source_url": "https://docs.example.test/tls",
        "version": "1.0",
        "license": "CC-BY-4.0 (synthetic)",
        "retrieved_at": datetime(2026, 11, 1, tzinfo=UTC),
        "content_sha256": hashlib.sha256(b"guide").hexdigest(),
        "classification": "internal",
        **changes,
    }


def test_knowledge_provenance_approval_and_namespaces(organizations):
    owner = organizations.people["owner"]
    with organizations.admin.begin() as connection:
        curated_id = connection.execute(
            insert(KnowledgeDocument)
            .values(
                **knowledge_values(
                    namespace="curated",
                    source_name="synthetic-curated",
                    classification="public",
                    status="approved",
                    approved_by=owner,
                )
            )
            .returning(KnowledgeDocument.id)
        ).scalar_one()
        draft_curated = connection.execute(
            insert(KnowledgeDocument)
            .values(
                **knowledge_values(
                    namespace="curated",
                    source_name="curated-draft",
                    classification="public",
                )
            )
            .returning(KnowledgeDocument.id)
        ).scalar_one()
        for bad in (
            {
                "namespace": "curated",
                "org_id": organizations.org,
                "classification": "public",
            },
            {
                "namespace": "curated",
                "source_name": "x2",
                "classification": "confidential",
            },
            {
                "org_id": organizations.org,
                "source_url": "http://insecure.example.test/",
            },
            {"org_id": organizations.org, "content_sha256": "abc"},
            {"org_id": organizations.org, "license": " "},
        ):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    insert(KnowledgeDocument).values(**knowledge_values(**bad))
                )

    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                insert(KnowledgeDocument).values(
                    **knowledge_values(
                        org_id=organizations.org,
                        created_by=organizations.people["lead"],
                    )
                )
            )
        visible = set(connection.scalars(select(KnowledgeDocument.id)))
        assert curated_id in visible and draft_curated not in visible

    with as_member(organizations, "owner") as (connection, _):
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                insert(KnowledgeDocument).values(
                    **knowledge_values(
                        namespace="curated",
                        classification="public",
                        source_name="forged-curated",
                        created_by=owner,
                    )
                )
            )
        tenant_id = connection.execute(
            insert(KnowledgeDocument)
            .values(**knowledge_values(org_id=organizations.org, created_by=owner))
            .returning(KnowledgeDocument.id)
        ).scalar_one()
        connection.execute(
            insert(KnowledgeChunk).values(
                document_id=tenant_id,
                chunk_index=0,
                anchor="protocol-versions",
                text="Disable TLS 1.0 and 1.1.",
                text_sha256=hashlib.sha256(b"c").hexdigest(),
            )
        )
    with as_member(organizations, "lead") as (connection, _):
        assert tenant_id not in set(connection.scalars(select(KnowledgeDocument.id)))
    with as_member(organizations, "owner") as (connection, _):
        connection.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == tenant_id)
            .values(status="approved", approved_by=owner)
        )
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                insert(KnowledgeChunk).values(
                    document_id=tenant_id,
                    chunk_index=1,
                    anchor="late",
                    text="Added after approval",
                    text_sha256=hashlib.sha256(b"d").hexdigest(),
                )
            )
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(KnowledgeDocument)
                .where(KnowledgeDocument.id == tenant_id)
                .values(status="draft", approved_by=None)
            )
    with as_member(organizations, "lead") as (connection, _):
        assert tenant_id in set(connection.scalars(select(KnowledgeDocument.id)))
        assert connection.scalars(
            select(KnowledgeChunk.anchor).where(KnowledgeChunk.document_id == tenant_id)
        ).all() == ["protocol-versions"]
    attacker = foreign_lead(organizations)
    with tenant_transaction(
        organizations.runtime, attacker, organizations.unrelated
    ) as (
        connection,
        _,
    ):
        seen = set(connection.scalars(select(KnowledgeDocument.id)))
        assert curated_id in seen and tenant_id not in seen
        assert (
            connection.scalars(
                select(KnowledgeChunk.id).where(KnowledgeChunk.document_id == tenant_id)
            ).all()
            == []
        )
    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(KnowledgeDocument)
                .where(KnowledgeDocument.id == curated_id)
                .values(content_sha256="0" * 64)
            )
        connection.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == curated_id)
            .values(status="retired")
        )
    with as_member(organizations, "lead") as (connection, _):
        assert curated_id not in set(connection.scalars(select(KnowledgeDocument.id)))


def test_curated_reference_ingest_is_allowlisted_idempotent_and_visible(organizations):
    documents = load_manifest(ROOT_DIR / "fixtures/knowledge/v1/manifest.json")
    owner = organizations.people["owner"]
    with organizations.admin.begin() as connection:
        first = ingest_curated(connection, documents, owner)
        second = ingest_curated(connection, documents, owner)
    assert all(result.startswith("ingested") for result in first.values())
    assert set(second.values()) == {"unchanged"}
    changed = (
        type(documents[0])(
            documents[0].entry.model_copy(update={"sha256": "f" * 64}),
            documents[0].content,
            documents[0].chunks,
        ),
    )
    with organizations.admin.begin() as connection:
        with pytest.raises(ManifestError, match="bump the version"):
            ingest_curated(connection, changed, owner)
    with as_member(organizations, "lead") as (connection, _):
        anchors = connection.scalars(
            select(KnowledgeChunk.anchor)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(KnowledgeDocument.source_name == "pn-ref-tls-review")
            .order_by(KnowledgeChunk.chunk_index)
        ).all()
        assert anchors[1] == "tls-configuration-review.protocol-versions"
        status = connection.scalar(
            select(KnowledgeDocument.status).where(
                KnowledgeDocument.source_name == "pn-ref-tls-review"
            )
        )
        assert status == "approved"


# --- M4-11 retrieval --------------------------------------------------------------


def add_knowledge(connection, *, org, owner, name, classification, body, approve=True):
    """Insert one single-chunk document with a mock embedding; returns the chunk id."""
    document = connection.execute(
        insert(KnowledgeDocument)
        .values(
            **knowledge_values(
                namespace="tenant" if org else "curated",
                org_id=org,
                source_name=name,
                classification=classification,
                created_by=owner if org else None,
            )
        )
        .returning(KnowledgeDocument.id)
    ).scalar_one()
    chunk = connection.execute(
        insert(KnowledgeChunk)
        .values(
            document_id=document,
            chunk_index=0,
            anchor="part-0",
            text=body,
            text_sha256=hashlib.sha256(body.encode()).hexdigest(),
        )
        .returning(KnowledgeChunk.id)
    ).scalar_one()
    store_embedding(connection, chunk, MOCK_MODEL_VERSION, mock_embedding(body))
    if approve:
        connection.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == document)
            .values(status="approved", approved_by=owner)
        )
    return document, chunk


def test_retrieval_filters_tenant_status_and_classification_before_ranking(
    organizations,
):
    owner = organizations.people["owner"]
    with organizations.admin.begin() as connection:
        register(connection, MOCK_MODEL_VERSION, 384)
        # Retrieval searches only the active version.
        backfill(
            connection,
            MOCK_MODEL_VERSION,
            lambda texts: [mock_embedding(text) for text in texts],
        )
        activate(connection, MOCK_MODEL_VERSION)
    attacker = foreign_lead(organizations)
    term = "quokkafrobnication"
    with as_member(organizations, "owner") as (connection, _):
        tenant = organizations.org
        _, internal = add_knowledge(
            connection,
            org=tenant,
            owner=owner,
            name="ret-internal",
            classification="internal",
            body=f"{term} internal runbook guidance",
        )
        _, secret = add_knowledge(
            connection,
            org=tenant,
            owner=owner,
            name="ret-restricted",
            classification="restricted",
            body=f"{term} restricted crown jewels",
        )
        _, draft = add_knowledge(
            connection,
            org=tenant,
            owner=owner,
            name="ret-draft",
            classification="internal",
            body=f"{term} unreviewed draft",
            approve=False,
        )
        # The owner can read its own draft, but retrieval still leaves it out.
        assert draft in set(connection.scalars(select(KnowledgeChunk.id)))
        assert draft not in {
            p.chunk_id
            for p in retrieve(connection, term, ceiling=Classification.RESTRICTED)
        }
    with organizations.admin.begin() as connection:
        _, foreign = add_knowledge(
            connection,
            org=organizations.unrelated,
            owner=attacker,
            name="ret-foreign",
            classification="public",
            body=f"{term} other tenant secret",
        )
        _, public = add_knowledge(
            connection,
            org=None,
            owner=owner,
            name="ret-curated",
            classification="public",
            body=f"{term} curated public reference",
        )
        retired_document, retired = add_knowledge(
            connection,
            org=None,
            owner=owner,
            name="ret-retired",
            classification="public",
            body=f"{term} retired curated reference",
        )
        connection.execute(
            update(KnowledgeDocument)
            .where(KnowledgeDocument.id == retired_document)
            .values(status="retired")
        )

    def found(connection, **options):
        # Only this test's documents (others in the database may rank by vector too).
        return {
            p.chunk_id
            for p in retrieve(connection, term, limit=20, **options)
            if term in p.text
        }

    with as_member(organizations, "lead") as (connection, _):
        assert found(connection, ceiling=Classification.CONFIDENTIAL) == {
            internal,
            public,
        }
        assert found(connection, ceiling=Classification.RESTRICTED) == {
            internal,
            secret,
            public,
        }
        assert found(connection, ceiling=Classification.PUBLIC) == {public}
        assert found(
            connection, ceiling=Classification.RESTRICTED, include_tenant=False
        ) == {public}
        closest = mock_embedding(f"{term} restricted crown jewels")
        nearest = retrieve(
            connection,
            "zzzunmatchable",
            ceiling=Classification.INTERNAL,
            limit=20,
            embedding=closest,
            model_version=MOCK_MODEL_VERSION,
        )
        # The nearest vector is above the ceiling, so it never reaches ranking.
        assert {p.chunk_id for p in nearest if term in p.text} == {internal, public}
        exact = retrieve(
            connection,
            "zzzunmatchable",
            ceiling=Classification.INTERNAL,
            embedding=mock_embedding(f"{term} curated public reference"),
            model_version=MOCK_MODEL_VERSION,
        )
        assert exact[0].chunk_id == public and exact[0].text.endswith("reference")
        assert (
            retrieve(
                connection,
                "zzzunmatchable",
                ceiling=Classification.RESTRICTED,
                embedding=closest,
                model_version="other-model:1",
            )
            == []
        )
        passage = retrieve(connection, term, ceiling=Classification.PUBLIC)[0]
        assert (passage.namespace, passage.anchor) == ("curated", "part-0")
    with tenant_transaction(
        organizations.runtime, attacker, organizations.unrelated
    ) as (connection, _):
        assert found(connection, ceiling=Classification.RESTRICTED) == {
            foreign,
            public,
        }
        assert found(
            connection,
            ceiling=Classification.RESTRICTED,
            embedding=mock_embedding(f"{term} internal runbook guidance"),
            model_version=MOCK_MODEL_VERSION,
        ) == {foreign, public}


def test_embeddings_are_append_only_and_tenant_bound(organizations):
    owner = organizations.people["owner"]
    with organizations.admin.begin() as connection:
        _, chunk = add_knowledge(
            connection,
            org=None,
            owner=owner,
            name="ret-append-only",
            classification="public",
            body="append only embedding",
        )
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                text(
                    "UPDATE sentinel.knowledge_embeddings SET model_version = 'x' "
                    "WHERE chunk_id = :id"
                ),
                {"id": chunk},
            )
    with as_member(organizations, "owner") as (connection, _):
        # Runtime may embed only its own tenant drafts, never curated chunks.
        with pytest.raises(ProgrammingError), connection.begin_nested():
            store_embedding(connection, chunk, MOCK_MODEL_VERSION, mock_embedding("y"))
    with pytest.raises(ValueError):
        mock_vector = [float("nan")] * 4
        store_embedding(None, chunk, "bad:1", mock_vector)


# --- M4-12 embedding version migration ---------------------------------------------


def small_embedder(tag):
    def embed(texts):
        return [[float(len(body) % 7 + 1), float(tag), 1.0, 0.5] for body in texts]

    return embed


def test_embedding_versions_are_isolated_staged_and_roll_back(organizations):
    owner = organizations.people["owner"]
    old, new = "migration-old:1", "migration-new:2"
    with organizations.admin.begin() as connection:
        register(connection, old, 4)
        register(connection, old, 4)  # idempotent
        with pytest.raises(MigrationRefused):
            register(connection, old, 8)
        backfill(connection, old, small_embedder(1))
        activate(connection, old)
        _, chunk = add_knowledge(
            connection,
            org=None,
            owner=owner,
            name="migration-ref",
            classification="public",
            body="lanternfishmigration reference text",
        )
        backfill(connection, old, small_embedder(1))
        assert active_version(connection) == old

        register(connection, new, 4)
        with pytest.raises(MigrationRefused, match="missing"):
            activate(connection, new)
        assert active_version(connection) == old
        with pytest.raises(IntegrityError), connection.begin_nested():
            store_embedding(connection, chunk, new, [1.0, 2.0, 3.0])
        backfill(connection, new, small_embedder(2))
        # A building version is not searched, even when fully backfilled.
        for version, tag, found in ((new, 2.0, False), (old, 1.0, True)):
            hits = retrieve(
                connection,
                "zzznolexicalmatch",
                ceiling=Classification.PUBLIC,
                embedding=[1.0, tag, 1.0, 0.5],
                model_version=version,
                limit=20,
            )
            assert (chunk in {p.chunk_id for p in hits}) is found
        assert activate(connection, new) == old
        states = dict(
            connection.execute(
                select(EmbeddingVersion.model_version, EmbeddingVersion.state).where(
                    EmbeddingVersion.model_version.in_((old, new))
                )
            ).all()
        )
        assert states == {old: "retired", new: "active"}

    with as_member(organizations, "lead") as (connection, _):
        # Only the active version is searched; the retired one contributes nothing.
        for version, tag, found in ((old, 1.0, False), (new, 2.0, True)):
            hits = retrieve(
                connection,
                "zzznolexicalmatch",
                ceiling=Classification.PUBLIC,
                embedding=[1.0, tag, 1.0, 0.5],
                model_version=version,
                limit=20,
            )
            assert (chunk in {p.chunk_id for p in hits}) is found
        with pytest.raises(ValueError, match="width"):
            retrieve(
                connection,
                "x",
                ceiling=Classification.PUBLIC,
                embedding=mock_embedding("x"),
                model_version=new,
            )
        stored = connection.execute(
            select(KnowledgeEmbedding.model_version).where(
                KnowledgeEmbedding.chunk_id == chunk
            )
        ).scalars()
        assert {old, new} <= set(stored)

    with organizations.admin.begin() as connection:
        # A chunk added after the switch has only the new vector, so rollback waits.
        _, late = add_knowledge(
            connection,
            org=None,
            owner=owner,
            name="migration-late",
            classification="public",
            body="added after the switch",
        )
        # Ingestion keeps the active version covered when it has its embedder.
        assert maintain_coverage(connection, {}) == {new: 1}
        assert maintain_coverage(connection, {new: small_embedder(2)}) == {new: 0}
        with pytest.raises(MigrationRefused, match="missing 1 "):
            activate(connection, old)
        assert backfill(connection, old, small_embedder(1)) == 1
        assert activate(connection, old) == new
        assert active_version(connection) == old
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(EmbeddingVersion)
                .where(EmbeddingVersion.model_version == new)
                .values(state="building")
            )
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                delete(EmbeddingVersion).where(EmbeddingVersion.model_version == new)
            )
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(EmbeddingVersion)
                .where(EmbeddingVersion.model_version == new)
                .values(state="active")
            )
    del late
    with as_member(organizations, "owner") as (connection, _):
        with pytest.raises(ProgrammingError), connection.begin_nested():
            activate(connection, new)


# --- M2-08 ScanRunner import ------------------------------------------------------


def test_scanrunner_results_import_end_to_end(upload_client, organizations):
    engagement, _, headers = approved_scope(
        upload_client, organizations, "import-scanrunner"
    )
    bundle = uploaded(
        upload_client, headers, engagement, SCANRUNNER_FIXTURE, "application/zip"
    )
    response = run_import(upload_client, headers, bundle, "scanrunner")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "artifact_id": bundle,
        "state": "accepted",
        "adapter": "scanrunner",
        "assets": 3,
        "observations": 3,
        "aliases": 1,
        "reason": None,
        "complete": True,
    }
    assets, observations, _ = inventory(organizations, engagement)
    assert set(assets) == {"192.0.2.10", "198.51.100.1", "198.51.100.2"}
    ssh = next(
        o for o in observations if o.source_observation_id == "192.0.2.10-tcp-22"
    )
    assert ssh.parser == "scanrunner_results_v1"
    assert ssh.locator == "192.0.2.10.xml/nmaprun/host[1]/ports/port[1]"
    # Not a zip at all: refused at upload, before any parser sees it.
    refused = upload(
        upload_client, headers, engagement, b"<nmaprun/>", "application/zip"
    )
    assert refused.status_code == 415 or refused.status_code == 422


# --- M4-14 evidence-grounded finding suggestions ----------------------------------


def test_model_suggestions_cite_only_scoped_evidence_and_stay_drafts(
    upload_client, organizations, artifact_store
):
    engagement, plain, asset_id, _, observation = finding_setup(
        upload_client, organizations, "suggestions"
    )
    lead = organizations.people["lead"]
    with as_member(organizations, "lead") as (connection, _):
        everything = connection.execute(
            select(ObservationRow.id, ObservationRow.asset_id).where(
                ObservationRow.engagement_id == engagement
            )
        ).all()
        context = evidence_context(
            connection, engagement, [row.id for row in everything] + [uuid4()]
        )
        offered = {item.id for item in context.evidence}
        assert UUID(observation["id"]) in offered
        # Out-of-scope hosts and unknown IDs are never offered to the model.
        out_of_scope = (
            connection.execute(
                select(ObservationRow.id)
                .join(Asset, Asset.id == ObservationRow.asset_id)
                .where(
                    ObservationRow.engagement_id == engagement,
                    Asset.canonical_identifier == "198.51.100.20",
                )
            )
            .scalars()
            .all()
        )
        assert out_of_scope and not offered & set(out_of_scope)
        assert len(offered) < len(everything) + 1

        reply = {
            "title": "Legacy TLS protocol versions enabled",
            "description": "Cited evidence shows the HTTPS service.",
            "evidence_ids": [observation["id"]],
            "asset_ids": [asset_id],
            "cwe": "CWE-327",
            "cves": [],
            "impact_type": "potential",
            "recommendation": "Disable legacy TLS versions.",
            "uncertainty": "high",
            "source_ids": [],
        }
        result = suggest(ModelRouter(MockProvider([json.dumps(reply)])), context)
        assert result.outcome is SuggestionOutcome.SUGGESTED
        finding_id = record_suggestion(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=lead,
            suggestion=result.suggestion,
        )
        # Model text reaches analysts only after control and bidi characters go.
        hostile = record_suggestion(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=lead,
            suggestion=result.suggestion.model_copy(
                update={
                    "title": "Legacy\x1b[2J TLS\u202e enabled",
                    "description": "Line one\u200b\x07\nLine two",
                    "recommendation": "Disable\u202e it",
                }
            ),
        )
        stored = connection.execute(
            select(Finding.title, Finding.summary).where(Finding.id == hostile)
        ).one()
        for value in stored:
            assert not set(value) & {"\x1b", "\x07", "\u202e", "\u200b"}, value
        assert stored.title == "Legacy [2J TLS enabled"
        assert stored.summary.startswith("Line one\nLine two")
        outside_asset = connection.scalar(
            select(ObservationRow.asset_id).where(ObservationRow.id == out_of_scope[0])
        )
        stale = result.suggestion.model_copy(
            update={"evidence_ids": [out_of_scope[0]], "asset_ids": [outside_asset]}
        )
        with pytest.raises(ValueError), connection.begin_nested():
            record_suggestion(
                connection,
                org_id=organizations.org,
                engagement_id=engagement,
                actor=lead,
                suggestion=stale,
            )
    detail = upload_client.get(f"/v1/findings/{finding_id}", headers=plain).json()
    assert (detail["status"], detail["origin"]) == ("candidate", "model")
    assert [e["relation"] for e in detail["evidence"]] == ["supports"]

    attacker = foreign_lead(organizations)
    with tenant_transaction(
        organizations.runtime, attacker, organizations.unrelated
    ) as (connection, _):
        assert (
            evidence_context(
                connection, engagement, [row.id for row in everything]
            ).evidence
            == ()
        )


# --- M5-01 run and task lifecycles ---------------------------------------------------


def plain_engagement(organizations, key):
    """An engagement with an approved local-analysis scope (written directly)."""
    with organizations.admin.begin() as connection:
        engagement = connection.execute(
            insert(Engagement)
            .values(
                org_id=organizations.org,
                lead_id=organizations.people["lead"],
                name=f"Lifecycle {key}",
                assessment_type="network",
                idempotency_key=f"lifecycle-{key}",
                request_digest="0" * 64,
            )
            .returning(Engagement.id)
        ).scalar_one()
    approve_plain_scope(organizations, engagement, 1)
    return engagement


def approve_plain_scope(
    organizations,
    engagement,
    revision,
    *,
    status="approved",
    exclusions=(),
    activities=("local_analysis", "draft_report"),
):
    rules = {
        "targets": ["192.0.2.0/24"],
        "exclusions": list(exclusions),
        "allowed_activities": list(activities),
        "classification": "confidential",
    }
    with organizations.admin.begin() as connection:
        connection.execute(
            insert(ScopeRevision).values(
                org_id=organizations.org,
                engagement_id=engagement,
                revision=revision,
                rules=rules,
                rules_hash=hashlib.sha256(
                    json.dumps(rules, sort_keys=True).encode()
                ).hexdigest(),
                idempotency_key=f"plain-{engagement}-{revision}",
                created_by=organizations.people["lead"],
                starts_at=func.now() - timedelta(hours=1),
                expires_at=func.now() + timedelta(days=1),
                status=status,
                approved_by=organizations.people["owner"],
                approved_at=func.clock_timestamp(),
                revoked_by=organizations.people["owner"]
                if status == "revoked"
                else None,
                revoked_at=func.clock_timestamp() if status == "revoked" else None,
            )
        )


def test_lifecycle_rules_match_the_domain_definition(organizations):
    with organizations.admin.begin() as connection:
        for model, expected in (
            (RunTransitionRule, RUN_TRANSITIONS),
            (TaskTransitionRule, TASK_TRANSITIONS),
        ):
            stored = set(connection.execute(select(model.from_state, model.to_state)))
            assert stored == {(a.value, b.value) for a, b in expected}


def test_task_lifecycle_refuses_invalid_transitions_with_audited_reason(
    organizations,
):
    engagement = plain_engagement(organizations, "tasks")
    lead = organizations.people["lead"]
    org = organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection,
            org_id=org,
            engagement_id=engagement,
            actor=lead,
            purpose="Review imported evidence",
        )
        task = propose_task(
            connection,
            org_id=org,
            engagement_id=engagement,
            run_id=run,
            actor=lead,
            task_type="review_inventory",
            task_input={"asset_ids": []},
            reason="methodology rule NR-01",
        )
        with pytest.raises(TransitionRejected, match="unknown_task_type"):
            propose_task(
                connection,
                org_id=org,
                engagement_id=engagement,
                run_id=run,
                actor=lead,
                task_type="run_exploit",
                task_input={},
                reason="x",
            )
        # The same logical task cannot be proposed twice in a run.
        with pytest.raises(IntegrityError), connection.begin_nested():
            propose_task(
                connection,
                org_id=org,
                engagement_id=engagement,
                run_id=run,
                actor=lead,
                task_type="review_inventory",
                task_input={"asset_ids": []},
                reason="again",
            )
        version = 1
        for state in (
            TaskState.QUEUED,
            TaskState.RUNNING,
            TaskState.FAILED_RETRYABLE,
            TaskState.QUEUED,
            TaskState.RUNNING,
            TaskState.EVIDENCE_COLLECTED,
            TaskState.UNDER_REVIEW,
            TaskState.COMPLETED,
        ):
            if state is TaskState.QUEUED:
                # Queueing goes through policy (M5-08); a direct move is refused.
                with pytest.raises(TransitionRejected):
                    move_task(
                        connection,
                        org_id=org,
                        actor=lead,
                        task_id=task,
                        to=state,
                        reason="skip policy",
                        expected_version=version,
                    )
                decide = check_task_policy if version == 1 else requeue_task
                assert (
                    decide(
                        connection,
                        org_id=org,
                        actor=lead,
                        role=MembershipRole.LEAD,
                        task_id=task,
                    ).state
                    is TaskState.QUEUED
                )
                version = connection.scalar(select(Task.version).where(Task.id == task))
                continue
            version = move_task(
                connection,
                org_id=org,
                actor=lead,
                task_id=task,
                to=state,
                reason=f"to {state.value}",
                expected_version=version,
            )
        for state in (TaskState.RUNNING, TaskState.QUEUED, TaskState.PROPOSED):
            with pytest.raises(TransitionRejected) as refused:
                move_task(
                    connection,
                    org_id=org,
                    actor=lead,
                    task_id=task,
                    to=state,
                    reason="reopen",
                    expected_version=version,
                )
            assert (
                refused.value.reason
                == f"invalid_task_transition:completed->{state.value}"
            )
        with pytest.raises(TransitionRejected, match="stale_task_version"):
            move_task(
                connection,
                org_id=org,
                actor=lead,
                task_id=task,
                to=TaskState.CANCELLED,
                reason="late",
                expected_version=1,
            )
        other = propose_task(
            connection,
            org_id=org,
            engagement_id=engagement,
            run_id=run,
            actor=lead,
            task_type="review_coverage",
            task_input={},
            reason="coverage",
        )
        with pytest.raises(TransitionRejected, match="proposed->running"):
            move_task(
                connection,
                org_id=org,
                actor=lead,
                task_id=other,
                to=TaskState.RUNNING,
                reason="skip policy",
                expected_version=1,
            )
        with pytest.raises(TransitionRejected):
            move_task(
                connection,
                org_id=org,
                actor=lead,
                task_id=other,
                to=TaskState.POLICY_CHECK,
                reason="   ",
                expected_version=1,
            )
        replacement = propose_task(
            connection,
            org_id=org,
            engagement_id=engagement,
            run_id=run,
            actor=lead,
            task_type="review_coverage",
            task_input={"v": 2},
            reason="coverage v2",
        )
        move_task(
            connection,
            org_id=org,
            actor=lead,
            task_id=other,
            to=TaskState.SUPERSEDED,
            reason="replaced",
            expected_version=1,
            superseded_by=replacement,
        )
        # Raw writes cannot bypass the guard either.
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(Task)
                .where(Task.id == replacement)
                .values(state="completed", state_reason="forged", version=2)
            )
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(delete(Task).where(Task.id == replacement))

        history = connection.execute(
            select(
                LifecycleEvent.from_state,
                LifecycleEvent.to_state,
                LifecycleEvent.actor_id,
            )
            .where(LifecycleEvent.object_id == task)
            .order_by(LifecycleEvent.id)
        ).all()
        assert [h.to_state for h in history][:3] == [
            "proposed",
            "policy_check",
            "queued",
        ]
        assert history[-1].to_state == "completed" and len(history) == 10
        assert {h.actor_id for h in history} == {lead}
    with as_member(organizations, "lead") as (connection, _):
        # Denials were committed with the transaction, history is append-only.
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(delete(LifecycleEvent))
    with organizations.admin.begin() as connection:
        denials = connection.execute(
            select(AuditEvent.action, AuditEvent.reason).where(
                AuditEvent.object_id == str(task), AuditEvent.outcome == "denied"
            )
        ).all()
        assert (
            "task.transition_denied",
            "invalid_task_transition:completed->running",
        ) in {(d.action, d.reason) for d in denials}
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(LifecycleEvent)
                .where(LifecycleEvent.object_id == task)
                .values(reason="rewritten")
            )
    attacker = foreign_lead(organizations)
    with tenant_transaction(
        organizations.runtime, attacker, organizations.unrelated
    ) as (
        connection,
        _,
    ):
        assert connection.execute(select(Task.id).where(Task.id == task)).all() == []
        assert (
            connection.execute(
                select(LifecycleEvent.id).where(LifecycleEvent.object_id == task)
            ).all()
            == []
        )
        changed = connection.execute(
            update(Task)
            .where(Task.id == task)
            .values(state="cancelled", state_reason="x", version=Task.version + 1)
        )
        assert changed.rowcount == 0


def test_run_lifecycle(organizations):
    engagement = plain_engagement(organizations, "runs")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="r"
        )
        version = move_run(
            connection,
            org_id=org,
            actor=lead,
            run_id=run,
            to=RunState.RUNNING,
            reason="start",
            expected_version=1,
        )
        version = move_run(
            connection,
            org_id=org,
            actor=lead,
            run_id=run,
            to=RunState.PAUSED,
            reason="analyst input needed",
            expected_version=version,
        )
        with pytest.raises(TransitionRejected, match="paused->completed"):
            move_run(
                connection,
                org_id=org,
                actor=lead,
                run_id=run,
                to=RunState.COMPLETED,
                reason="done",
                expected_version=version,
            )
        version = move_run(
            connection,
            org_id=org,
            actor=lead,
            run_id=run,
            to=RunState.CANCELLED,
            reason="cancelled by lead",
            expected_version=version,
        )
        with pytest.raises(TransitionRejected, match="cancelled->running"):
            move_run(
                connection,
                org_id=org,
                actor=lead,
                run_id=run,
                to=RunState.RUNNING,
                reason="restart",
                expected_version=version,
            )


# --- M5-02 transactional outbox --------------------------------------------------


def queued_task(connection, organizations, engagement, run, key):
    lead, org = organizations.people["lead"], organizations.org
    task = propose_task(
        connection,
        org_id=org,
        engagement_id=engagement,
        run_id=run,
        actor=lead,
        task_type="review_inventory",
        task_input={"key": key},
        reason="rule",
    )
    decision = check_task_policy(
        connection, org_id=org, actor=lead, role=MembershipRole.LEAD, task_id=task
    )
    assert decision.state is TaskState.QUEUED, decision.reasons
    return task, connection.scalar(select(Task.version).where(Task.id == task))


def requeue(connection, organizations, task):
    decision = requeue_task(
        connection,
        org_id=organizations.org,
        actor=organizations.people["lead"],
        role=MembershipRole.LEAD,
        task_id=task,
    )
    assert decision.state is TaskState.QUEUED, decision.reasons
    return connection.scalar(select(Task.version).where(Task.id == task))


def test_queueing_a_task_and_its_job_intent_commit_together(organizations):
    engagement = plain_engagement(organizations, "outbox")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="o"
        )
        committed, version = queued_task(
            connection, organizations, engagement, run, "a"
        )
        assert connection.execute(
            select(JobOutbox.task_version).where(JobOutbox.task_id == committed)
        ).scalars().all() == [version]
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                update(JobOutbox)
                .where(JobOutbox.task_id == committed)
                .values(dispatched_at=func.now())
            )
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                insert(JobOutbox).values(
                    org_id=org,
                    engagement_id=engagement,
                    run_id=run,
                    task_id=committed,
                    task_version=99,
                    task_type="review_inventory",
                    input_hash="0" * 64,
                )
            )

    # A rolled-back queue leaves neither the state change nor the intent behind.
    class Abort(Exception):
        pass

    with pytest.raises(Abort):
        with as_member(organizations, "lead") as (connection, _):
            rolled_back, _ = queued_task(
                connection, organizations, engagement, run, "rolled-back"
            )
            raise Abort
    with organizations.admin.begin() as connection:
        assert (
            connection.execute(
                select(func.count()).select_from(Task).where(Task.id == rolled_back)
            ).scalar_one()
            == 0
        )
        assert (
            connection.execute(
                select(func.count())
                .select_from(JobOutbox)
                .where(JobOutbox.task_id == rolled_back)
            ).scalar_one()
            == 0
        )

    # Retrying puts the task back in the queue: a new intent for the new version.
    with as_member(organizations, "lead") as (connection, _):
        version = move_task(
            connection,
            org_id=org,
            actor=lead,
            task_id=committed,
            to=TaskState.RUNNING,
            reason="leased",
            expected_version=version,
        )
        version = move_task(
            connection,
            org_id=org,
            actor=lead,
            task_id=committed,
            to=TaskState.FAILED_RETRYABLE,
            reason="timeout",
            expected_version=version,
        )
        version = requeue(connection, organizations, committed)
        assert (
            len(
                connection.execute(
                    select(JobOutbox.id).where(JobOutbox.task_id == committed)
                ).all()
            )
            == 2
        )
    attacker = foreign_lead(organizations)
    with tenant_transaction(
        organizations.runtime, attacker, organizations.unrelated
    ) as (
        connection,
        _,
    ):
        assert (
            connection.execute(
                select(JobOutbox.id).where(JobOutbox.task_id == committed)
            ).all()
            == []
        )


def test_dispatchers_claim_each_intent_once(organizations):
    engagement = plain_engagement(organizations, "dispatch")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="d"
        )
        tasks = {
            queued_task(connection, organizations, engagement, run, f"d{i}")[0]
            for i in range(6)
        }
    # Drain anything left by earlier tests so the counts below are exact.
    with organizations.admin.begin() as connection:
        while claim_jobs(connection, 100):
            pass
    with as_member(organizations, "lead") as (connection, _):
        more = {
            queued_task(connection, organizations, engagement, run, f"e{i}")[0]
            for i in range(6)
        }
    first = organizations.admin.connect()
    second = organizations.admin.connect()
    try:
        first.begin()
        second.begin()
        claimed_first = claim_jobs(first, 4)
        claimed_second = claim_jobs(second, 10)  # skips the four locked rows
        assert len(claimed_first) == 4 and len(claimed_second) == 2
        assert {j.task_id for j in claimed_first}.isdisjoint(
            {j.task_id for j in claimed_second}
        )
        second.rollback()  # a crashed dispatcher releases its claims
        first.commit()
    finally:
        first.close()
        second.close()
    with organizations.admin.begin() as connection:
        again = claim_jobs(connection, 10)
        assert {j.task_id for j in again} == more - {j.task_id for j in claimed_first}
        assert claim_jobs(connection, 10) == []
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(JobOutbox)
                .where(JobOutbox.task_id.in_(more))
                .values(dispatched_at=func.now())
            )
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(delete(JobOutbox).where(JobOutbox.task_id.in_(tasks)))
    with pytest.raises(ValueError):
        claim_jobs(None, 0)


# --- M5-03 worker identity and fenced leases ---------------------------------------


@pytest.fixture(scope="module")
def workers(organizations):
    engines = {}
    with organizations.admin.begin() as connection:
        for name in ("alpha", "beta", "unregistered"):
            login = f"pn_test_worker_{name}"
            exists = connection.scalar(
                text("SELECT 1 FROM pg_roles WHERE rolname = :login"), {"login": login}
            )
            if exists:
                connection.execute(text(f'DROP ROLE "{login}"'))
    for name in ("alpha", "beta", "unregistered"):
        engines[name] = role_engine(
            organizations.admin, "sentinel_worker", f"pn_test_worker_{name}"
        )
    with organizations.admin.begin() as connection:
        for name in ("alpha", "beta"):
            connection.execute(
                insert(Worker).values(
                    name=f"worker-{name}", login=f"pn_test_worker_{name}"
                )
            )
    try:
        yield engines
    finally:
        for engine in engines.values():
            engine.dispose()


def lease_error(engine, call):
    with pytest.raises(DBAPIError) as error:
        with engine.begin() as connection:
            call(connection)
    return str(error.value.orig).split("\n")[0]


def test_a_disabled_worker_is_refused_at_every_lease_call(organizations, workers):
    engagement = plain_engagement(organizations, "disabled-worker")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="d"
        )
        held, _ = queued_task(connection, organizations, engagement, run, "held")
        other, _ = queued_task(connection, organizations, engagement, run, "other")
    alpha = workers["alpha"]
    with alpha.begin() as connection:
        lease = leases.acquire(connection, held, ttl=60)

    def disable(flag):
        with organizations.admin.begin() as connection:
            connection.execute(
                update(Worker)
                .where(Worker.login == "pn_test_worker_alpha")
                .values(disabled=flag)
            )

    disable(True)
    try:
        for call in (
            lambda c: leases.acquire(c, other),
            lambda c: leases.leased_task(c, lease),
            lambda c: leases.heartbeat(c, lease),
            lambda c: leases.finish(c, lease, "failed_final", "disabled"),
        ):
            assert "unregistered_worker" in lease_error(alpha, call)
    finally:
        disable(False)
    # Re-enabled, the same worker still holds its lease and can finish it.
    with alpha.begin() as connection:
        leases.heartbeat(connection, lease, ttl=60)
        leases.finish(connection, lease, "failed_final", "done")


def test_worker_leases_are_single_fenced_and_recoverable(organizations, workers):
    engagement = plain_engagement(organizations, "leases")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="l"
        )
        task, _ = queued_task(connection, organizations, engagement, run, "lease")
        idle = propose_task(
            connection,
            org_id=org,
            engagement_id=engagement,
            run_id=run,
            actor=lead,
            task_type="review_coverage",
            task_input={},
            reason="not queued",
        )
    alpha, beta = workers["alpha"], workers["beta"]
    with alpha.begin() as connection:
        lease = leases.acquire(connection, task, ttl=60)
        leased = leases.leased_task(connection, lease)
        assert (leased.task_type, leased.input) == (
            "review_inventory",
            {"key": "lease"},
        )
        # Workers cannot read tenant tables directly.
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(select(Task.id)).all()
    assert "task_not_queued" in lease_error(beta, lambda c: leases.acquire(c, task))
    assert "task_not_queued" in lease_error(beta, lambda c: leases.acquire(c, idle))
    assert "lease_lost" in lease_error(beta, lambda c: leases.heartbeat(c, lease))
    assert "lease_lost" in lease_error(
        beta, lambda c: leases.finish(c, lease, "failed_final", "stolen")
    )
    assert "unregistered_worker" in lease_error(
        workers["unregistered"], lambda c: leases.acquire(c, task)
    )
    assert "invalid_lease_ttl" in lease_error(
        alpha, lambda c: leases.heartbeat(c, lease, 1)
    )
    with alpha.begin() as connection:
        leases.heartbeat(connection, lease, ttl=60)

    # Simulate a stalled worker: its lease runs out and another worker recovers the task.
    with organizations.admin.begin() as connection:
        connection.execute(
            update(TaskLease)
            .where(TaskLease.id == lease)
            .values(expires_at=func.now() - timedelta(seconds=1))
        )
    with beta.begin() as connection:
        assert leases.recover_expired(connection) >= 1
    assert "lease_lost" in lease_error(
        alpha, lambda c: leases.finish(c, lease, "failed_final", "late result")
    )
    with as_member(organizations, "lead") as (connection, _):
        state, version = connection.execute(
            select(Task.state, Task.version).where(Task.id == task)
        ).one()
        assert state == "failed_retryable"
        requeue(connection, organizations, task)
        lease_rows = (
            connection.execute(
                select(TaskLease.outcome).where(TaskLease.task_id == task)
            )
            .scalars()
            .all()
        )
        assert lease_rows == ["expired"]
    with beta.begin() as connection:
        second = leases.acquire(connection, task, ttl=60)
        leases.submit_result(
            connection, second, {"reviewed": True}, "inventory reviewed"
        )
    assert "lease_lost" in lease_error(
        beta, lambda c: leases.finish(c, second, "failed_final", "twice")
    )
    assert "invalid_lease_outcome" in lease_error(
        beta, lambda c: leases.finish(c, second, "completed", "skip review")
    )
    # Success is reported only with a stored result (submit_result), never by finish.
    with as_member(organizations, "lead") as (connection, _):
        other, _ = queued_task(connection, organizations, engagement, run, "lease-3")
    with beta.begin() as connection:
        third = leases.acquire(connection, other, ttl=60)
    assert "invalid_lease_outcome" in lease_error(
        beta, lambda c: leases.finish(c, third, "evidence_collected", "no result")
    )
    with beta.begin() as connection:
        leases.finish(connection, third, "failed_final", "abandoned")
    with as_member(organizations, "lead") as (connection, _):
        assert connection.execute(
            select(Task.state).where(Task.id == task)
        ).scalar_one() == ("evidence_collected")
        # The API role cannot call worker functions.
        with pytest.raises(ProgrammingError), connection.begin_nested():
            leases.acquire(connection, idle)
    # The database allows only one active lease per task.
    with organizations.admin.begin() as connection:
        worker_id = connection.scalar(select(Worker.id).limit(1))

        def raw_lease():
            connection.execute(
                insert(TaskLease).values(
                    id=uuid4(),
                    task_id=task,
                    org_id=org,
                    engagement_id=engagement,
                    worker_id=worker_id,
                    task_version=1,
                    expires_at=func.now() + timedelta(minutes=1),
                )
            )

        with connection.begin_nested() as savepoint:
            raw_lease()
            with pytest.raises(IntegrityError), connection.begin_nested():
                raw_lease()
            savepoint.rollback()


def test_stops_block_new_leases(organizations, workers):
    engagement = plain_engagement(organizations, "lease-stop")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="s"
        )
        task, _ = queued_task(connection, organizations, engagement, run, "stop")
    with organizations.admin.begin() as connection:
        set_global_stop(
            connection, stopped=True, operator="operator", reason="incident drill"
        )
    try:
        assert "global_stop" in lease_error(
            workers["alpha"], lambda c: leases.acquire(c, task)
        )
    finally:
        with organizations.admin.begin() as connection:
            set_global_stop(
                connection, stopped=False, operator="operator", reason="drill over"
            )
    with organizations.admin.begin() as connection:
        connection.execute(
            update(Engagement)
            .where(Engagement.id == engagement)
            .values(
                status="stopped",
                stop_flag=True,
                stopped_by=lead,
                stop_reason="client request",
                version=Engagement.version + 1,
            )
        )
    assert "engagement_stopped" in lease_error(
        workers["alpha"], lambda c: leases.acquire(c, task)
    )


def test_duplicate_result_delivery_yields_one_logical_result(organizations, workers):
    engagement = plain_engagement(organizations, "results")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="r"
        )
        task, _ = queued_task(connection, organizations, engagement, run, "result")
    alpha, beta = workers["alpha"], workers["beta"]
    payload = {"assets": 3, "notes": ["synthetic"]}

    # Attempt 1 stalls and is recovered; attempt 2 delivers its result twice.
    with alpha.begin() as connection:
        first = leases.acquire(connection, task, ttl=60)
    with organizations.admin.begin() as connection:
        connection.execute(
            update(TaskLease)
            .where(TaskLease.id == first)
            .values(expires_at=func.now() - timedelta(seconds=1))
        )
    with beta.begin() as connection:
        leases.recover_expired(connection)
    assert "lease_lost" in lease_error(
        alpha, lambda c: leases.submit_result(c, first, payload, "late")
    )
    with as_member(organizations, "lead") as (connection, _):
        requeue(connection, organizations, task)
    with beta.begin() as connection:
        second = leases.acquire(connection, task, ttl=60)
        assert leases.submit_result(connection, second, payload, "reviewed") == "stored"
    with beta.begin() as connection:
        # Redelivery of the same result (key order differs) is acknowledged, not repeated.
        same = {"notes": ["synthetic"], "assets": 3}
        assert leases.submit_result(connection, second, same, "reviewed") == "duplicate"
    assert "result_conflict" in lease_error(
        beta, lambda c: leases.submit_result(c, second, {"assets": 4}, "changed")
    )
    assert "lease_lost" in lease_error(
        alpha, lambda c: leases.submit_result(c, second, payload, "not mine")
    )
    assert "invalid_result" in lease_error(
        beta, lambda c: leases.submit_result(c, second, {"x": "y" * 70000}, "big")
    )
    with as_member(organizations, "lead") as (connection, _):
        state = connection.scalar(select(Task.state).where(Task.id == task))
        assert state == "evidence_collected"
        results = connection.execute(
            select(TaskResult.result, TaskResult.lease_id).where(
                TaskResult.task_id == task
            )
        ).all()
        assert results == [(payload, second)]
        attempts = connection.execute(
            select(TaskLease.attempt, TaskLease.outcome)
            .where(TaskLease.task_id == task)
            .order_by(TaskLease.attempt)
        ).all()
        assert attempts == [(1, "expired"), (2, "evidence_collected")]
        # The API role cannot submit results or alter them.
        with pytest.raises(ProgrammingError), connection.begin_nested():
            leases.submit_result(connection, second, payload, "api")
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(update(TaskResult).values(result={}))
    with organizations.admin.begin() as connection:
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(update(TaskResult).values(result={}))
    with tenant_transaction(
        organizations.runtime, organizations.foreign, organizations.unrelated
    ) as (connection, _):
        assert connection.scalar(select(func.count()).select_from(TaskResult)) == 0


def test_stops_and_cancellation_reach_held_leases(organizations, workers):
    engagement = plain_engagement(organizations, "held-stop")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="h"
        )
        tasks = [
            queued_task(connection, organizations, engagement, run, f"held-{n}")[0]
            for n in range(3)
        ]
    alpha = workers["alpha"]
    with alpha.begin() as connection:
        held = [leases.acquire(connection, task, ttl=60) for task in tasks]

    # Cancelling a running task revokes its lease at once.
    with as_member(organizations, "lead") as (connection, _):
        version = connection.scalar(select(Task.version).where(Task.id == tasks[0]))
        move_task(
            connection,
            org_id=org,
            actor=lead,
            task_id=tasks[0],
            to=TaskState.CANCELLED,
            reason="analyst cancelled",
            expected_version=version,
        )
        assert (
            connection.scalar(select(TaskLease.outcome).where(TaskLease.id == held[0]))
            == "revoked"
        )
    for call in (
        lambda c: leases.heartbeat(c, held[0]),
        lambda c: leases.leased_task(c, held[0]),
        lambda c: leases.finish(c, held[0], "failed_final", "late"),
        lambda c: leases.submit_result(c, held[0], {"a": 1}, "late"),
    ):
        assert "lease_lost" in lease_error(alpha, call)

    # A global stop halts held leases: only reporting failure is still allowed.
    with organizations.admin.begin() as connection:
        set_global_stop(connection, stopped=True, operator="operator", reason="drill")
    try:
        for call in (
            lambda c: leases.heartbeat(c, held[1]),
            lambda c: leases.leased_task(c, held[1]),
            lambda c: leases.submit_result(c, held[1], {"a": 1}, "after stop"),
        ):
            assert "stopped" in lease_error(alpha, call)
        with alpha.begin() as connection:
            leases.finish(
                connection, held[1], "failed_retryable", "stopped by operator"
            )
    finally:
        with organizations.admin.begin() as connection:
            set_global_stop(
                connection, stopped=False, operator="operator", reason="over"
            )

    # An engagement stop does the same for that engagement's leases.
    with organizations.admin.begin() as connection:
        connection.execute(
            update(Engagement)
            .where(Engagement.id == engagement)
            .values(
                status="stopped",
                stop_flag=True,
                stopped_by=lead,
                stop_reason="client request",
                version=Engagement.version + 1,
            )
        )
    for call in (
        lambda c: leases.heartbeat(c, held[2]),
        lambda c: leases.submit_result(c, held[2], {"a": 1}, "after stop"),
    ):
        assert "stopped" in lease_error(alpha, call)
    with as_member(organizations, "lead") as (connection, _):
        states = connection.execute(
            select(Task.id, Task.state).where(Task.id.in_(tasks))
        ).all()
        assert dict(states) == {
            tasks[0]: "cancelled",
            tasks[1]: "failed_retryable",
            tasks[2]: "running",
        }
        stored = select(func.count()).where(TaskResult.task_id.in_(tasks))
        assert connection.scalar(stored) == 0


# --- M5-05 deterministic methodology task generation --------------------------


def generate(organizations, engagement, run, **options):
    with as_member(organizations, "lead") as (connection, _):
        return generate_review_tasks(
            connection,
            org_id=organizations.org,
            engagement_id=UUID(str(engagement)),
            run_id=run,
            actor=organizations.people["lead"],
            loaded=load_catalog(),
            **options,
        )


def new_run(organizations, engagement, purpose="generate"):
    with as_member(organizations, "lead") as (connection, _):
        return create_run(
            connection,
            org_id=organizations.org,
            engagement_id=UUID(str(engagement)),
            actor=organizations.people["lead"],
            purpose=purpose,
        )


def test_concurrent_planning_is_serialized_per_engagement(
    upload_client, organizations, artifact_store
):
    """Two planners on the same run at once: the second waits for the first to commit
    and then sees its tasks, so nothing is planned twice. Non-planners are refused."""
    engagement, plain = checks_engagement(upload_client, organizations, "gen-race")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    first_holds = threading.Event()
    release_first = threading.Event()
    results = {}

    def first():
        with as_member(organizations, "lead") as (connection, _):
            results["first"] = generate_review_tasks(
                connection,
                org_id=organizations.org,
                engagement_id=UUID(str(engagement)),
                run_id=run,
                actor=organizations.people["lead"],
                loaded=load_catalog(),
            )
            first_holds.set()
            release_first.wait(30)

    def second():
        first_holds.wait(30)
        results["second"] = generate(organizations, engagement, run)
        results["second_done"] = time.monotonic()

    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    for thread in threads:
        thread.start()
    first_holds.wait(30)
    time.sleep(1.0)
    # The second planner is still waiting on the first one's transaction.
    assert "second" not in results
    released = time.monotonic()
    release_first.set()
    for thread in threads:
        thread.join(60)
    assert results["second_done"] >= released
    assert len(results["first"].created) == 12
    assert results["second"].created == ()
    with as_member(organizations, "lead") as (connection, _):
        hashes = connection.execute(
            select(Task.input_hash).where(Task.run_id == run)
        ).scalars()
        hashes = list(hashes)
    assert len(hashes) == len(set(hashes)) == 12
    # A role that may not plan is refused before anything is read.
    with as_member(organizations, "reviewer") as (connection, _):
        with pytest.raises(TransitionRejected, match="role_not_permitted"):
            generate_review_tasks(
                connection,
                org_id=organizations.org,
                engagement_id=UUID(str(engagement)),
                run_id=run,
                actor=organizations.people["reviewer"],
                loaded=load_catalog(),
            )


def test_methodology_tasks_are_scoped_applicable_deterministic_and_deduplicated(
    upload_client, organizations, artifact_store
):
    engagement, plain = checks_engagement(upload_client, organizations, "gen-scope")
    assert (
        upload_client.post(
            f"/v1/engagements/{engagement}/checks/sync", headers=plain
        ).json()["created"]
        == 12
    )
    # The IPv6 host's authorization lapses after its checks were created.
    with organizations.admin.begin() as connection:
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(
            update(Asset)
            .where(
                Asset.engagement_id == UUID(str(engagement)),
                Asset.canonical_identifier == "2001:db8::20",
            )
            .values(scope_valid_until=func.now() - timedelta(minutes=1))
        )
    first_run = new_run(organizations, engagement)
    result = generate(organizations, engagement, first_run)
    assert not result.truncated and result.skipped_existing == 0
    with as_member(organizations, "lead") as (connection, _):
        rows = connection.execute(
            select(Task.id, Task.task_type, Task.input, Task.state).where(
                Task.run_id == first_run
            )
        ).all()
        v4 = connection.scalar(
            select(Asset.id).where(
                Asset.engagement_id == UUID(str(engagement)),
                Asset.canonical_identifier == "192.0.2.10",
            )
        )
        checks = {
            str(row.id): row
            for row in connection.execute(
                select(MethodologyCheck).where(
                    MethodologyCheck.engagement_id == UUID(str(engagement))
                )
            )
        }
    assert [row.id for row in rows] and {row.id for row in rows} == set(result.created)
    assert {row.state for row in rows} == {"proposed"}
    # Only the in-scope host and the engagement-level check; never the lapsed host.
    assert {row.input["asset_id"] for row in rows} == {str(v4), None}
    for row in rows:
        check = checks[row.input["methodology_check"]]
        assert check.check_id == row.input["check_id"]
        assert row.input["catalog_sha256"] == load_catalog().sha256
        assert row.task_type == review_task_type(
            load_catalog().catalog.check(check.check_id)
        )
    by_check = {row.input["check_id"]: row.task_type for row in rows}
    assert by_check["NET-SEG-001"] == "request_analyst_evidence"
    assert by_check["NET-INV-001"] == "review_inventory"

    # Running again, in this run or a new one, adds nothing.
    again = generate(organizations, engagement, first_run)
    assert again.created == () and again.skipped_existing == len(rows)
    second_run = new_run(organizations, engagement)
    assert generate(organizations, engagement, second_run).created == ()

    # A cancelled task frees its check for a later run, but not for the same run.
    cancelled = rows[0]
    with as_member(organizations, "lead") as (connection, _):
        move_task(
            connection,
            org_id=organizations.org,
            actor=organizations.people["lead"],
            task_id=cancelled.id,
            to=TaskState.CANCELLED,
            reason="analyst cancelled",
            expected_version=1,
        )
    assert generate(organizations, engagement, first_run).created == ()
    replanned = generate(organizations, engagement, second_run)
    assert len(replanned.created) == 1
    with as_member(organizations, "lead") as (connection, _):
        assert (
            connection.scalar(select(Task.input).where(Task.id == replanned.created[0]))
            == cancelled.input
        )
    with organizations.admin.begin() as connection:
        assert (
            connection.scalar(
                text(
                    "SELECT count(*) FROM sentinel.audit_events "
                    "WHERE action = 'run.tasks_generated' AND object_id = :run"
                ),
                {"run": str(first_run)},
            )
            == 3
        )


def test_methodology_generation_respects_status_limits_and_run_state(
    upload_client, organizations, artifact_store
):
    engagement, plain = checks_engagement(upload_client, organizations, "gen-limit")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    checks = list_checks(upload_client, plain, engagement)
    decided = upload_client.post(
        f"/v1/checks/{checks[0]['id']}/status",
        json={
            "status": "blocked",
            "version": 1,
            "rationale": "Host was offline during the window",
        },
        headers=plain,
    )
    assert decided.status_code == 200, decided.text

    # A check row from another catalog snapshot is never planned from this one.
    with organizations.admin.begin() as connection:
        connection.execute(
            insert(MethodologyCheck).values(
                org_id=organizations.org,
                engagement_id=UUID(str(engagement)),
                catalog_name="older-review",
                catalog_version="0.9.0",
                catalog_sha256="0" * 64,
                check_id="NET-SEG-001",
                check_version="0.9.0",
            )
        )
    run = new_run(organizations, engagement)
    first = generate(organizations, engagement, run, limit=4)
    assert len(first.created) == 4 and first.truncated
    rest = generate(organizations, engagement, run)
    assert len(rest.created) == 7 and not rest.truncated  # 12 checks, one decided.
    with as_member(organizations, "lead") as (connection, _):
        planned = {
            row
            for row in connection.execute(
                select(Task.input["methodology_check"].astext).where(Task.run_id == run)
            ).scalars()
        }
    assert checks[0]["id"] not in planned and len(planned) == 11
    with pytest.raises(ValueError):
        generate(organizations, engagement, run, limit=0)

    other = plain_engagement(organizations, "gen-other")
    with pytest.raises(TransitionRejected, match="run_unavailable"):
        generate(organizations, str(other), run)
    with as_member(organizations, "lead") as (connection, _):
        move_run(
            connection,
            org_id=organizations.org,
            actor=organizations.people["lead"],
            run_id=run,
            to=RunState.CANCELLED,
            reason="analyst cancelled",
            expected_version=1,
        )
    with pytest.raises(TransitionRejected, match="run_not_open"):
        generate(organizations, engagement, run)
    stopped_run = new_run(organizations, engagement)
    with organizations.admin.begin() as connection:
        connection.execute(
            update(Engagement)
            .where(Engagement.id == UUID(str(engagement)))
            .values(
                status="stopped",
                stop_flag=True,
                stopped_by=organizations.people["lead"],
                stop_reason="client request",
                version=Engagement.version + 1,
            )
        )
    with pytest.raises(TransitionRejected, match="engagement_stopped"):
        generate(organizations, engagement, stopped_run)


# --- M5-06 bounded AI planner -------------------------------------------------


def test_model_task_proposals_are_gated_deduplicated_and_capped(
    upload_client, organizations, artifact_store, monkeypatch
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "ai-plan", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    for index in (1, 2):  # The proposal must name the revision in force: 2.
        decided = decide(upload_client, headers, revise(index), "approval")
        assert decided.status_code == 200, decided.text
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    with organizations.admin.begin() as connection:
        rows = connection.execute(
            select(
                ObservationRow.id, ObservationRow.asset_id, Asset.canonical_identifier
            )
            .join(Asset, Asset.id == ObservationRow.asset_id)
            .where(ObservationRow.engagement_id == engagement)
            .order_by(ObservationRow.id)
        ).all()
    inside = [r for r in rows if r.canonical_identifier == "192.0.2.10"]
    outside = [
        r for r in rows if r.canonical_identifier not in ("192.0.2.10", "2001:db8::20")
    ]
    assert len(inside) >= 2 and outside
    run = new_run(organizations, engagement)

    def plan(replies, observations):
        with as_member(organizations, "lead") as (connection, _):
            return plan_with_model(
                connection,
                ModelRouter(MockProvider([json.dumps(r) for r in replies])),
                org_id=organizations.org,
                engagement_id=engagement,
                run_id=run,
                actor=organizations.people["lead"],
                observation_ids=[r.id for r in observations],
            )

    def reply(
        evidence, task_type="review_configuration_evidence", assets=None, **extra
    ):
        return {
            "task_type": task_type,
            "engagement_id": str(engagement),
            "scope_revision": 2,
            "asset_ids": [
                str(a) for a in (assets if assets is not None else [evidence.asset_id])
            ],
            "evidence_ids": [str(evidence.id)],
            "summary": "Review\x1b[2J the ‮service banner.",
            "uncertainty": "medium",
            **extra,
        }

    first = plan([reply(inside[0])], inside + outside)
    assert first.outcome is PlanOutcome.PROPOSED, first.problems
    with as_member(organizations, "lead") as (connection, _):
        task = connection.execute(
            select(Task.task_type, Task.input, Task.state, Task.state_reason).where(
                Task.id == first.task_id
            )
        ).one()
    assert (
        task.state == "proposed" and task.task_type == "review_configuration_evidence"
    )
    assert task.input == {
        "origin": "model",
        "scope_revision": 2,
        "asset_ids": [str(inside[0].asset_id)],
        "evidence_ids": [str(inside[0].id)],
    }
    assert "\x1b" not in task.state_reason and "‮" not in task.state_reason

    # The same suggestion again is a duplicate, not a second task.
    assert plan([reply(inside[0])], inside).outcome is PlanOutcome.DUPLICATE
    # Out-of-scope evidence is never offered, so citing it fails validation twice.
    bad = reply(outside[0])
    rejected = plan([bad, bad], inside + outside)
    assert rejected.outcome is PlanOutcome.REJECTED and rejected.task_id is None
    # Prerequisites are checked by the server, not trusted from the model.
    refused = plan([reply(inside[1], "review_finding")], inside)
    assert refused.outcome is PlanOutcome.REFUSED
    assert refused.problems == ("no_open_finding",)
    report = plan([reply(inside[1], "draft_report")], inside)
    assert report.problems == ("review_not_finished",)
    unlisted = plan([reply(inside[1], assets=[])], inside)
    assert set(unlisted.problems) == {"asset_required", "evidence_asset_not_listed"}
    # A model outage falls back to rule-only and proposes nothing.
    with as_member(organizations, "lead") as (connection, _):
        down = plan_with_model(
            connection,
            ModelRouter(MockProvider([RuntimeError("down")])),
            org_id=organizations.org,
            engagement_id=engagement,
            run_id=run,
            actor=organizations.people["lead"],
            observation_ids=[r.id for r in inside],
        )
    assert down.outcome is PlanOutcome.RULE_ONLY
    # The per-run cap counts model tasks already in the run.
    monkeypatch.setattr("packages.ai.planning.MAX_MODEL_TASKS_PER_RUN", 1)
    capped = plan([reply(inside[1])], inside)
    assert capped.outcome is PlanOutcome.REFUSED and capped.problems == (
        "model_task_limit",
    )
    with as_member(organizations, "lead") as (connection, _):
        assert connection.scalar(select(func.count()).where(Task.run_id == run)) == 1
    with organizations.admin.begin() as connection:
        outcomes = (
            connection.execute(
                text(
                    "SELECT outcome FROM sentinel.audit_events "
                    "WHERE action = 'run.model_proposal' AND object_id = :run "
                    "ORDER BY id"
                ),
                {"run": str(run)},
            )
            .scalars()
            .all()
        )
    assert sorted(outcomes) == ["denied"] * 6 + ["success"] * 2


# --- M5-07 LangGraph coordinator and checkpoint --------------------------------


def coordinate_run(organizations, engagement, run, **options):
    return coordinate(
        organizations.runtime,
        org_id=organizations.org,
        actor=organizations.people["lead"],
        engagement_id=UUID(str(engagement)),
        run_id=run,
        **options,
    )


def checkpoint_dump(organizations, run):
    """Everything stored for the run's thread, as text and bytes (admin view)."""
    thread = f"{organizations.org}:{run}"
    with organizations.admin.begin() as connection:
        rows = []
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            rows += [
                tuple(row)
                for row in connection.execute(
                    text(f"SELECT * FROM sentinel_graph.{table} WHERE thread_id = :t"),
                    {"t": thread},
                )
            ]
    return rows


def test_coordinator_checkpoints_references_only_and_isolates_tenants(
    upload_client, organizations, artifact_store, monkeypatch
):
    engagement, plain = checks_engagement(upload_client, organizations, "graph")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    monkeypatch.setattr("packages.agent.coordinator.BATCH", 5)
    final = coordinate_run(organizations, engagement, run)
    assert final["stop_reason"] == "admitted" and final["phase"] == "admitted"
    assert len(final["task_ids"]) == 12 and final["scope_revision"] == 1
    # load + three generate batches + three admit batches, at most five each
    assert final["steps"] == 7
    with as_member(organizations, "lead") as (connection, _):
        assert connection.scalar(select(Run.state).where(Run.id == run)) == "running"
        queued = set(
            connection.execute(select(Task.state).where(Task.run_id == run)).scalars()
        )
        assert queued == {"queued"}
        stored = set(
            connection.execute(select(Task.id).where(Task.run_id == run)).scalars()
        )
    assert {str(t) for t in stored} == set(final["task_ids"])
    # Calling again returns the finished state without running anything.
    assert coordinate_run(organizations, engagement, run) == final

    dump = checkpoint_dump(organizations, run)
    assert dump
    flat = repr(dump)
    for raw in (
        "192.0.2.10",
        "ExampleSSH",
        "gateway.example.test",
        "SYNTHETIC-FIXTURE",
    ):
        assert raw not in flat
    # Another organisation sees none of the thread; the runtime role cannot do DDL.
    with tenant_transaction(
        organizations.runtime, organizations.foreign, organizations.unrelated
    ) as (connection, _):
        assert (
            connection.scalar(text("SELECT count(*) FROM sentinel_graph.checkpoints"))
            == 0
        )
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                text(
                    "INSERT INTO sentinel_graph.checkpoints "
                    "(thread_id, checkpoint_id, checkpoint) VALUES (:t, 'x', '{}')"
                ),
                {"t": f"{organizations.org}:{run}"},
            )
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(text("CREATE TABLE sentinel_graph.extra (x int)"))
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    with pytest.raises(TracingEnabled):
        coordinate_run(organizations, engagement, new_run(organizations, engagement))


def test_coordinator_resumes_after_a_crash_without_duplicates(
    upload_client, organizations, artifact_store, monkeypatch
):
    engagement, plain = checks_engagement(upload_client, organizations, "graph-crash")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    monkeypatch.setattr("packages.agent.coordinator.BATCH", 5)
    # The process dies outright (no exception handling, no exit hooks) in the middle
    # of the second batch, after its tasks were inserted but before commit.
    script = """
import os, sys
from uuid import UUID
from sqlalchemy import create_engine
import packages.agent.coordinator as c
calls = []
real = c.generate_review_tasks
def crash(connection, **kwargs):
    calls.append(1)
    result = real(connection, **kwargs)
    if len(calls) == 2:
        os._exit(3)
    return result
c.generate_review_tasks = crash
c.BATCH = 5
org, actor, engagement, run = (UUID(v) for v in sys.argv[1:5])
c.coordinate(create_engine(os.environ["PN_RUNTIME_URL"]), org_id=org, actor=actor,
             engagement_id=engagement, run_id=run)
"""
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            str(organizations.org),
            str(organizations.people["lead"]),
            str(engagement),
            str(run),
        ],
        env={
            **os.environ,
            "PN_RUNTIME_URL": organizations.runtime.url.render_as_string(
                hide_password=False
            ),
        },
        capture_output=True,
        timeout=120,
    )
    assert child.returncode == 3, child.stderr.decode()[-2000:]
    with as_member(organizations, "lead") as (connection, _):
        assert connection.scalar(select(func.count()).where(Task.run_id == run)) == 5
    final = coordinate_run(organizations, engagement, run)
    assert final["stop_reason"] == "admitted" and len(final["task_ids"]) == 12
    assert final["steps"] == 7  # the crashed step left no checkpoint
    with as_member(organizations, "lead") as (connection, _):
        assert connection.scalar(select(func.count()).where(Task.run_id == run)) == 12
        started = connection.scalar(
            select(func.count()).where(
                LifecycleEvent.object_id == run,
                LifecycleEvent.reason == "coordinator started",
            )
        )
    assert started == 1  # `load` was not replayed


def test_coordinator_replayed_step_still_reports_every_task(
    upload_client, organizations, artifact_store, monkeypatch
):
    """The process dies after a batch of tasks committed but before its checkpoint was
    written; the replayed step creates nothing new, yet the state lists every task."""
    engagement, plain = checks_engagement(upload_client, organizations, "graph-replay")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    monkeypatch.setattr("packages.agent.coordinator.BATCH", 5)
    script = """
import os, sys
from uuid import UUID
from sqlalchemy import create_engine
import packages.agent.coordinator as c
from langgraph.checkpoint.postgres import PostgresSaver
real = PostgresSaver.put
def put(self, config, checkpoint, *args, **kwargs):
    # The first checkpoint that would record tasks: the generate step has committed.
    if checkpoint["channel_values"].get("task_ids"):
        os._exit(4)
    return real(self, config, checkpoint, *args, **kwargs)
PostgresSaver.put = put
c.BATCH = 5
org, actor, engagement, run = (UUID(v) for v in sys.argv[1:5])
c.coordinate(create_engine(os.environ["PN_RUNTIME_URL"]), org_id=org, actor=actor,
             engagement_id=engagement, run_id=run)
"""
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            str(organizations.org),
            str(organizations.people["lead"]),
            str(engagement),
            str(run),
        ],
        env={
            **os.environ,
            "PN_RUNTIME_URL": organizations.runtime.url.render_as_string(
                hide_password=False
            ),
        },
        capture_output=True,
        timeout=120,
    )
    assert child.returncode == 4, child.stderr.decode()[-2000:]
    with as_member(organizations, "lead") as (connection, _):
        assert connection.scalar(select(func.count()).where(Task.run_id == run)) == 5
    final = coordinate_run(organizations, engagement, run)
    assert final["stop_reason"] == "admitted"
    with as_member(organizations, "lead") as (connection, _):
        stored = {
            str(t)
            for t in connection.execute(
                select(Task.id).where(Task.run_id == run)
            ).scalars()
        }
    assert len(stored) == 12 and set(final["task_ids"]) == stored


def test_coordinator_runs_only_as_a_permitted_caller_with_strict_decoding(
    upload_client, organizations, artifact_store, monkeypatch
):
    engagement, plain = checks_engagement(upload_client, organizations, "graph-caller")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    serdes = []
    real = coordinator_module.PostgresSaver

    def saver(connection, **kwargs):
        serdes.append(kwargs.get("serde"))
        return real(connection, **kwargs)

    monkeypatch.setattr(coordinator_module, "PostgresSaver", saver)
    monkeypatch.setattr("packages.agent.coordinator.BATCH", 5)
    monkeypatch.setattr("packages.agent.coordinator.MAX_STEPS", 2)
    partial = coordinate_run(organizations, engagement, run, max_steps=2)
    assert partial["stop_reason"] == "step_limit"
    # Checkpoints decode only LangGraph's own and plain types.
    assert serdes and all(
        serde is not None and serde._allowed_msgpack_modules is None for serde in serdes
    )

    def as_person(person):
        return coordinate(
            organizations.runtime,
            org_id=organizations.org,
            actor=person,
            engagement_id=UUID(str(engagement)),
            run_id=run,
        )

    before = checkpoint_dump(organizations, run)
    # Another lead of the organization cannot drive (or resume) this lead's run.
    with pytest.raises(TransitionRejected, match="run_unavailable"):
        as_person(second_lead(organizations))
    # A reviewer may not plan at all, whatever the checkpoint says.
    with pytest.raises(CallerRefused, match="role_not_permitted"):
        as_person(organizations.people["reviewer"])
    # Another organization's user is not a member here.
    with pytest.raises(OrganizationUnavailable):
        coordinate(
            organizations.runtime,
            org_id=organizations.org,
            actor=organizations.foreign,
            engagement_id=UUID(str(engagement)),
            run_id=run,
        )
    # A run named under the wrong engagement is refused before its checkpoint is read.
    other, _ = checks_engagement(upload_client, organizations, "graph-caller-2")
    with pytest.raises(TransitionRejected, match="run_unavailable"):
        coordinate(
            organizations.runtime,
            org_id=organizations.org,
            actor=organizations.people["lead"],
            engagement_id=UUID(str(other)),
            run_id=run,
        )
    assert checkpoint_dump(organizations, run) == before


def test_coordinator_stops_on_scope_change_and_step_limit(
    upload_client, organizations, artifact_store, monkeypatch
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "graph-scope", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    assert decide(upload_client, headers, revise(1), "approval").status_code == 200
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)

    monkeypatch.setattr("packages.agent.coordinator.BATCH", 1)
    limited = coordinate_run(
        organizations, engagement, new_run(organizations, engagement), max_steps=3
    )
    assert limited["stop_reason"] == "step_limit" and len(limited["task_ids"]) == 2

    run = new_run(organizations, engagement)
    real = coordinator_module.generate_review_tasks
    monkeypatch.setattr(
        coordinator_module,
        "generate_review_tasks",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("paused")),
    )
    with pytest.raises(RuntimeError):
        coordinate_run(organizations, engagement, run)
    monkeypatch.setattr(coordinator_module, "generate_review_tasks", real)
    # A new scope revision is approved while the run is interrupted.
    assert decide(upload_client, headers, revise(2), "approval").status_code == 200
    resumed = coordinate_run(organizations, engagement, run)
    assert resumed["stop_reason"] == "scope_changed" and resumed["task_ids"] == []


# --- M5-08 policy at proposal, queue and worker boundaries -----------------------


def propose(
    connection, organizations, engagement, run, task_input, task_type="review_inventory"
):
    return propose_task(
        connection,
        org_id=organizations.org,
        engagement_id=engagement,
        run_id=run,
        actor=organizations.people["lead"],
        task_type=task_type,
        task_input=task_input,
        reason="rule",
    )


def record_allow(connection, task, task_version, scope_revision):
    """Try to record an `allow` without the Python policy. The runtime cannot insert
    decisions itself; the definer function re-checks the policy floor. Returns None
    when recorded, otherwise the database's refusal."""
    with pytest.raises(DBAPIError), connection.begin_nested():
        connection.execute(
            insert(TaskPolicyDecision).values(
                org_id=connection.scalar(select(Task.org_id).where(Task.id == task)),
                engagement_id=connection.scalar(
                    select(Task.engagement_id).where(Task.id == task)
                ),
                task_id=task,
                task_version=task_version,
                stage="queue",
                outcome="allow",
                policy_version="forged",
                scope_revision=scope_revision,
                decided_by=connection.scalar(
                    text("SELECT current_setting('sentinel.user_id')::uuid")
                ),
            )
        )
    try:
        with connection.begin_nested():
            connection.execute(
                text(
                    "SELECT sentinel.record_task_decision("
                    ":task, :version, 'queue', 'allow', '{}', 'forged', :revision)"
                ),
                {"task": task, "version": task_version, "revision": scope_revision},
            )
    except DBAPIError as error:
        return str(error.orig)
    return None


def policy(connection, organizations, task, role=MembershipRole.LEAD):
    return check_task_policy(
        connection,
        org_id=organizations.org,
        actor=organizations.people["lead"],
        role=role,
        task_id=task,
    )


def test_policy_decides_at_proposal_and_the_database_refuses_unchecked_queueing(
    organizations,
):
    engagement = plain_engagement(organizations, "policy-gate")
    with organizations.admin.begin() as connection:
        inside, outside = (
            connection.scalar(
                insert(Asset)
                .values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    asset_type="ip",
                    canonical_identifier=address,
                )
                .returning(Asset.id)
            )
            for address in ("192.0.2.5", "198.51.100.5")
        )
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=organizations.people["lead"],
            purpose="policy",
        )
        allowed = propose(
            connection, organizations, engagement, run, {"asset_id": str(inside)}
        )
        decision = policy(connection, organizations, allowed)
        assert decision.state is TaskState.QUEUED and decision.scope_revision == 1
        assert (
            connection.scalar(select(Task.scope_revision).where(Task.id == allowed))
            == 1
        )
        out = propose(
            connection, organizations, engagement, run, {"asset_id": str(outside)}
        )
        assert policy(connection, organizations, out).reasons == (
            "target_out_of_scope",
        )
        unknown = propose(
            connection, organizations, engagement, run, {"asset_ids": [str(uuid4())]}
        )
        assert "unknown_asset" in policy(connection, organizations, unknown).reasons
        reviewer = propose(connection, organizations, engagement, run, {"k": "role"})
        # A caller cannot claim a role it does not hold.
        with pytest.raises(TransitionRejected, match="role_not_current"):
            policy(connection, organizations, reviewer, MembershipRole.REVIEWER)
        states = dict(
            connection.execute(
                select(Task.id, Task.state).where(Task.id.in_([out, unknown]))
            ).all()
        )
        assert set(states.values()) == {"blocked"}
        decisions = connection.execute(
            select(TaskPolicyDecision.task_id, TaskPolicyDecision.outcome).where(
                TaskPolicyDecision.task_id.in_([allowed, out, unknown, reviewer])
            )
        ).all()
        assert sorted(o for _, o in decisions) == ["allow", "deny", "deny"]

        # Skipping policy cannot queue: not directly, not with a forged decision for
        # another version, not with a decision naming a stale scope revision.
        bypass = propose(connection, organizations, engagement, run, {"k": "bypass"})
        version = move_task(
            connection,
            org_id=organizations.org,
            actor=organizations.people["lead"],
            task_id=bypass,
            to=TaskState.POLICY_CHECK,
            reason="manual",
            expected_version=1,
        )

        def forge(task_version, scope_revision):
            return record_allow(connection, bypass, task_version, scope_revision)

        def try_queue(scope_revision):
            with pytest.raises(TransitionRejected):
                move_task(
                    connection,
                    org_id=organizations.org,
                    actor=organizations.people["lead"],
                    task_id=bypass,
                    to=TaskState.QUEUED,
                    reason="skip",
                    expected_version=version,
                    scope_revision=scope_revision,
                )

        try_queue(1)
        assert "stale_task_version" in forge(version - 1, 1)
        try_queue(1)
        assert "no_authorized_scope" in forge(version, 7)
        try_queue(7)
        # Even a matching decision counts only in the transaction that recorded it.
        assert forge(version, 1) is None
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(TransitionRejected):
            move_task(
                connection,
                org_id=organizations.org,
                actor=organizations.people["lead"],
                task_id=bypass,
                to=TaskState.QUEUED,
                reason="stale decision",
                expected_version=version,
                scope_revision=1,
            )
        # Decisions are append-only.
        with pytest.raises(DBAPIError), connection.begin_nested():
            connection.execute(update(TaskPolicyDecision).values(outcome="allow"))

    # Revocation: the proposal boundary blocks, and a new approval unblocks.
    approve_plain_scope(organizations, engagement, 2, status="revoked")
    with as_member(organizations, "lead") as (connection, _):
        later = propose(connection, organizations, engagement, run, {"k": "later"})
        blocked = policy(connection, organizations, later)
        assert blocked.state is TaskState.BLOCKED and "scope_revoked" in blocked.reasons
    approve_plain_scope(organizations, engagement, 3)
    with as_member(organizations, "lead") as (connection, _):
        again = policy(connection, organizations, later)
        assert again.state is TaskState.QUEUED and again.scope_revision == 3


def test_scope_change_after_queueing_blocks_workers_and_requeue_rechecks(
    organizations, workers
):
    engagement = plain_engagement(organizations, "policy-worker")
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=organizations.people["lead"],
            purpose="policy",
        )
        waiting, _ = queued_task(connection, organizations, engagement, run, "waiting")
        held, _ = queued_task(connection, organizations, engagement, run, "held")
    alpha = workers["alpha"]
    with alpha.begin() as connection:
        lease = leases.acquire(connection, held, ttl=60)
        assert lease is not None

    # A new revision replaces the one both tasks were queued under.
    approve_plain_scope(organizations, engagement, 2)
    with alpha.begin() as connection:
        assert leases.acquire(connection, waiting, ttl=60) is None
    with as_member(organizations, "lead") as (connection, _):
        state, reason = connection.execute(
            select(Task.state, Task.state_reason).where(Task.id == waiting)
        ).one()
        assert (state, reason) == ("blocked", "scope_changed_after_queue")
    # The held lease halts: no heartbeat, input or result; failure can be reported.
    for call in (
        lambda c: leases.heartbeat(c, lease),
        lambda c: leases.leased_task(c, lease),
        lambda c: leases.submit_result(c, lease, {"a": 1}, "after change"),
    ):
        assert "stopped" in lease_error(alpha, call)
    with alpha.begin() as connection:
        leases.finish(connection, lease, "failed_retryable", "scope changed")
    with as_member(organizations, "lead") as (connection, _):
        assert requeue(connection, organizations, held)
        assert policy(connection, organizations, waiting).state is TaskState.QUEUED
        pinned = dict(
            connection.execute(
                select(Task.id, Task.scope_revision).where(Task.id.in_([held, waiting]))
            ).all()
        )
        assert pinned == {held: 2, waiting: 2}
    with alpha.begin() as connection:
        assert leases.acquire(connection, waiting, ttl=60) is not None
    # Revoking the revision itself (no replacement) also stops queued work.
    with as_member(organizations, "lead") as (connection, _):
        third, _ = queued_task(connection, organizations, engagement, run, "third")
    with organizations.admin.begin() as connection:
        connection.execute(
            update(ScopeRevision)
            .where(
                ScopeRevision.engagement_id == engagement, ScopeRevision.revision == 2
            )
            .values(
                status="revoked",
                revoked_by=organizations.people["owner"],
                revoked_at=func.now(),
            )
        )
    with alpha.begin() as connection:
        assert leases.acquire(connection, third, ttl=60) is None


# --- M5-09 durable approvals for tasks -----------------------------------------


@pytest.fixture
def report_needs_approval(monkeypatch):
    from dataclasses import replace
    from types import MappingProxyType

    from packages.domain import policy as policy_module

    rules = dict(policy_module.RULES)
    rules[policy_module.Action.DRAFT_REPORT] = replace(
        rules[policy_module.Action.DRAFT_REPORT], approval=True
    )
    monkeypatch.setattr(policy_module, "RULES", MappingProxyType(rules))


def approval_of(connection, task):
    return connection.scalar(select(Task.approval_id).where(Task.id == task))


def decide_as(organizations, role, approval_id, grant):
    with as_member(organizations, role) as (connection, _):
        return decide_approval(
            connection,
            approval_id=approval_id,
            decider=organizations.people[role],
            grant=grant,
            reason="reviewed the synthetic request",
        )


def resume(connection, organizations, task, person="lead"):
    return resume_after_approval(
        connection,
        org_id=organizations.org,
        actor=organizations.people[person],
        role=MembershipRole(person),
        task_id=task,
    )


def test_approval_gated_tasks_resume_only_with_exact_scope_and_input(
    organizations, report_needs_approval
):
    engagement = plain_engagement(organizations, "approvals")
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=organizations.people["lead"],
            purpose="approvals",
        )
        tasks = {
            key: propose(
                connection, organizations, engagement, run, {"k": key}, "draft_report"
            )
            for key in ("ok", "stale", "rejected", "expired", "changed")
        }
        for task in tasks.values():
            decision = policy(connection, organizations, task)
            assert decision.state is TaskState.AWAITING_APPROVAL
            assert decision.outcome.value == "require_approval"
        approvals = {key: approval_of(connection, task) for key, task in tasks.items()}
        assert all(approvals.values()) and len(set(approvals.values())) == 5
        # Nothing happens while the approval is pending.
        pending = resume(connection, organizations, tasks["ok"])
        assert pending.state is TaskState.AWAITING_APPROVAL

    # The requester cannot approve their own request.
    assert decide_as(organizations, "lead", approvals["ok"], True) is None
    for key in ("ok", "stale", "expired", "changed"):
        assert decide_as(organizations, "reviewer", approvals[key], True) is not None
    assert (
        decide_as(organizations, "reviewer", approvals["rejected"], False) is not None
    )

    with as_member(organizations, "lead") as (connection, _):
        # A granted approval alone is not enough: it must be consumed by the resume.
        version = connection.scalar(select(Task.version).where(Task.id == tasks["ok"]))
        assert record_allow(connection, tasks["ok"], version, 1) is None
        with pytest.raises(TransitionRejected):
            move_task(
                connection,
                org_id=organizations.org,
                actor=organizations.people["lead"],
                task_id=tasks["ok"],
                to=TaskState.QUEUED,
                reason="skip approval",
                expected_version=version,
                scope_revision=1,
            )
        # Only the requester resumes, and a caller cannot act as someone else.
        with pytest.raises(TransitionRejected, match="role_not_current"):
            resume(connection, organizations, tasks["ok"], "analyst")
    with as_member(organizations, "lead") as (connection, _):
        resumed = resume(connection, organizations, tasks["ok"])
        assert resumed.state is TaskState.QUEUED and resumed.scope_revision == 1
        assert get_approval(connection, approvals["ok"]).status.value == "consumed"
        refused = resume(connection, organizations, tasks["rejected"])
        assert refused.state is TaskState.REJECTED
        assert refused.reasons == ("approval_rejected",)
    with organizations.admin.begin() as connection:
        # Simulate time passing and the task's input changing (bypassing guards).
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(
            update(Approval)
            .where(Approval.id == approvals["expired"])
            .values(
                requested_at=func.now() - timedelta(hours=3),
                decided_at=func.now() - timedelta(hours=2),
                expires_at=func.now() - timedelta(hours=1),
            )
        )
        connection.execute(
            update(Task).where(Task.id == tasks["changed"]).values(input_hash="f" * 64)
        )
    with as_member(organizations, "lead") as (connection, _):
        assert (
            resume(connection, organizations, tasks["expired"]).state
            is TaskState.EXPIRED
        )
        changed = resume(connection, organizations, tasks["changed"])
        assert changed.state is TaskState.REJECTED
        assert "approval_input_changed" in changed.reasons[0]
        assert get_approval(connection, approvals["changed"]).status.value == "granted"

    # The scope changes while the approval waits: the old approval is not carried over.
    approve_plain_scope(organizations, engagement, 2)
    with as_member(organizations, "lead") as (connection, _):
        # Even consuming the old approval by hand in the same transaction, with a
        # forged allow for the new revision, cannot queue the task: the approval was
        # for revision 1.
        savepoint = connection.begin_nested()
        version = connection.scalar(
            select(Task.version).where(Task.id == tasks["stale"])
        )
        connection.execute(
            update(Approval)
            .where(Approval.id == approvals["stale"])
            .values(status="consumed", consumed_at=func.now())
        )
        assert record_allow(connection, tasks["stale"], version, 2) is None
        with pytest.raises(TransitionRejected):
            move_task(
                connection,
                org_id=organizations.org,
                actor=organizations.people["lead"],
                task_id=tasks["stale"],
                to=TaskState.QUEUED,
                reason="carry approval over",
                expected_version=version,
                scope_revision=2,
            )
        savepoint.rollback()
    with as_member(organizations, "lead") as (connection, _):
        stale = resume(connection, organizations, tasks["stale"])
        assert stale.state is TaskState.BLOCKED
        assert "approval_stale_scope" in stale.reasons[0]
        assert get_approval(connection, approvals["stale"]).status.value == "granted"
        again = policy(connection, organizations, tasks["stale"])
        assert again.state is TaskState.AWAITING_APPROVAL
        fresh = approval_of(connection, tasks["stale"])
        assert fresh != approvals["stale"]
    assert decide_as(organizations, "reviewer", fresh, True) is not None
    with as_member(organizations, "lead") as (connection, _):
        done = resume(connection, organizations, tasks["stale"])
        assert done.state is TaskState.QUEUED and done.scope_revision == 2


@pytest.fixture
def inventory_needs_approval(monkeypatch):
    from dataclasses import replace
    from types import MappingProxyType

    from packages.domain import policy as policy_module

    rules = dict(policy_module.RULES)
    rules[policy_module.Action.REVIEW_INVENTORY] = replace(
        rules[policy_module.Action.REVIEW_INVENTORY], approval=True
    )
    monkeypatch.setattr(policy_module, "RULES", MappingProxyType(rules))


def test_coordinator_pauses_durably_for_approvals_and_rechecks_on_resume(
    upload_client, organizations, artifact_store, inventory_needs_approval
):
    engagement, plain = checks_engagement(upload_client, organizations, "graph-approve")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    paused = coordinate_run(organizations, engagement, run)
    assert paused["stop_reason"] is None and paused["phase"] == "awaiting_approval"
    waiting = [UUID(t) for t in paused["awaiting"]]
    assert waiting
    with as_member(organizations, "lead") as (connection, _):
        states = dict(
            connection.execute(
                select(Task.id, Task.state).where(Task.run_id == run)
            ).all()
        )
        types = dict(
            connection.execute(
                select(Task.id, Task.task_type).where(Task.run_id == run)
            ).all()
        )
        approvals = {task: approval_of(connection, task) for task in waiting}
    assert {types[t] for t in waiting} == {"review_inventory"}
    assert {s for t, s in states.items() if t not in waiting} == {"queued"}
    # Calling again without a resume leaves the run paused and changes nothing.
    assert coordinate_run(organizations, engagement, run) == paused
    # The pause is in the checkpoint as references only.
    assert "192.0.2.10" not in repr(checkpoint_dump(organizations, run))

    # Polling a paused run while approvals are pending never spends its step budget.
    for _ in range(30):
        polled = coordinate_run(organizations, engagement, run, resume_approvals=True)
        assert polled["phase"] == "awaiting_approval" and polled["stop_reason"] is None
    assert polled["steps"] == paused["steps"]

    assert len(waiting) >= 3
    rejected, cancelled, *granted = waiting
    assert decide_as(organizations, "reviewer", approvals[rejected], False)
    for task in (cancelled, *granted):
        assert decide_as(organizations, "reviewer", approvals[task], True)
    # A task cancelled while the run waits does not stop the others (review 3, A2).
    with as_member(organizations, "lead") as (connection, _):
        move_task(
            connection,
            org_id=organizations.org,
            actor=organizations.people["lead"],
            task_id=cancelled,
            to=TaskState.CANCELLED,
            reason="analyst cancelled",
            expected_version=connection.scalar(
                select(Task.version).where(Task.id == cancelled)
            ),
        )
    # A fresh call (as after a restart) resumes from the durable interrupt.
    final = coordinate_run(organizations, engagement, run, resume_approvals=True)
    assert final["stop_reason"] == "admitted" and final["awaiting"] == []
    with as_member(organizations, "lead") as (connection, _):
        after = dict(
            connection.execute(
                select(Task.id, Task.state).where(Task.id.in_(waiting))
            ).all()
        )
    assert after[rejected] == "rejected" and after[cancelled] == "cancelled"
    assert {after[t] for t in granted} == {"queued"}


def test_coordinator_resume_with_pending_approvals_stays_paused(
    upload_client, organizations, artifact_store, inventory_needs_approval
):
    engagement, plain = checks_engagement(upload_client, organizations, "graph-pending")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    paused = coordinate_run(organizations, engagement, run)
    again = coordinate_run(organizations, engagement, run, resume_approvals=True)
    assert again["phase"] == "awaiting_approval" and again["stop_reason"] is None
    assert again["awaiting"] == paused["awaiting"]
    # A new scope revision while waiting: granted approvals are not carried over.
    with as_member(organizations, "lead") as (connection, _):
        approvals = [approval_of(connection, UUID(t)) for t in again["awaiting"]]
    for approval in approvals:
        assert decide_as(organizations, "reviewer", approval, True)
    headers = draft_session(upload_client, organizations, "lead")
    revision = upload_client.post(
        f"/v1/engagements/{engagement}/scope-revisions",
        json={
            "authorization_reference": "SYNTHETIC-FIXTURE-ONLY",
            "emergency_contact": "Synthetic lead",
            "client_authorizer": "Synthetic client CISO",
            "authorization_signed_at": "2026-11-01T00:00:00Z",
            "starts_at": iso(datetime.now(UTC) - timedelta(hours=1)),
            "expires_at": iso(datetime.now(UTC) + timedelta(days=1)),
            "targets": list(SCOPE_TARGETS),
            "exclusions": list(SCOPE_EXCLUSIONS),
            "allowed_activities": ["evidence_import", "local_analysis"],
            "retention_days": 14,
        },
        headers={**headers, "Idempotency-Key": "graph-pending-revision-2"},
    )
    assert revision.status_code == 201, revision.text
    assert (
        decide(upload_client, headers, revision.json(), "approval").status_code == 200
    )
    final = coordinate_run(organizations, engagement, run, resume_approvals=True)
    # Blocked by the scope change: reported, not passed off as admitted (A4).
    assert final["stop_reason"] == "scope_changed"
    with as_member(organizations, "lead") as (connection, _):
        states = set(
            connection.execute(
                select(Task.state).where(
                    Task.id.in_([UUID(t) for t in again["awaiting"]])
                )
            ).scalars()
        )
    assert states == {"blocked"}


def test_database_policy_floor_refuses_out_of_scope_allows(organizations):
    """Finding 1 of review 2: code that skips the Python policy still cannot record an
    allow for work outside the approved scope; the SQL floor agrees with the policy."""
    engagement = plain_engagement(organizations, "policy-floor")
    approve_plain_scope(
        organizations,
        engagement,
        2,
        exclusions=["192.0.2.128/25", "https://192.0.2.7/admin"],
    )
    with organizations.admin.begin() as connection:
        assets = {
            address: connection.scalar(
                insert(Asset)
                .values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    asset_type="ip",
                    canonical_identifier=address,
                )
                .returning(Asset.id)
            )
            for address in ("192.0.2.5", "192.0.2.200", "192.0.2.7", "198.51.100.5")
        }
    expected = {
        "192.0.2.5": None,
        "192.0.2.200": "target_excluded",
        "192.0.2.7": "target_excluded",
        "198.51.100.5": "target_out_of_scope",
    }
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=organizations.people["lead"],
            purpose="floor",
        )

        def unchecked(task_input, task_type="review_inventory"):
            task = propose(
                connection, organizations, engagement, run, task_input, task_type
            )
            version = move_task(
                connection,
                org_id=organizations.org,
                actor=organizations.people["lead"],
                task_id=task,
                to=TaskState.POLICY_CHECK,
                reason="skip the python policy",
                expected_version=1,
            )
            return task, version

        tried = []
        for address, problem in expected.items():
            task, version = unchecked({"asset_ids": [str(assets[address])]})
            tried.append(task)
            refusal = record_allow(connection, task, version, 2)
            if problem is None:
                assert refusal is None
            else:
                assert f"policy_floor:{problem}" in refusal
            # The Python policy reaches the same verdict.
            python = propose(
                connection,
                organizations,
                engagement,
                run,
                {"asset_id": str(assets[address]), "k": "py"},
            )
            verdict = policy(connection, organizations, python)
            if problem is None:
                assert verdict.state is TaskState.QUEUED
            else:
                assert problem in verdict.reasons
        for task_input, problem in (
            ({"asset_id": str(uuid4())}, "unknown_asset"),
            ({"asset_ids": ["not-a-uuid"]}, "unknown_asset"),
            ({"asset_ids": [str(assets["192.0.2.5"]), str(uuid4())]}, "unknown_asset"),
        ):
            task, version = unchecked(task_input)
            assert f"policy_floor:{problem}" in record_allow(
                connection, task, version, 2
            )
        # A falsy asset reference is denied by the policy, not an error (B3).
        zero = propose(connection, organizations, engagement, run, {"asset_id": 0})
        assert "unknown_asset" in policy(connection, organizations, zero).reasons
        # The scope check is for definer functions only (it could reveal another
        # tenant's scope state).
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                text("SELECT sentinel.task_scope_valid(:org, :engagement, 1)"),
                {"org": organizations.org, "engagement": engagement},
            )
    # Outside the caller's tenant the function finds nothing.
    with tenant_transaction(
        organizations.runtime, organizations.foreign, organizations.unrelated
    ) as (connection, _):
        assert "task_unavailable" in record_allow(connection, tried[0], 2, 2)
    # A reviewer may not allow analyst work, even calling the function directly.
    with as_member(organizations, "reviewer") as (connection, _):
        assert "policy_floor:role_not_permitted" in record_allow(
            connection, tried[0], 2, 2
        )
    # A scope that does not allow local analysis refuses review work.
    approve_plain_scope(organizations, engagement, 3, activities=("evidence_import",))
    with as_member(organizations, "lead") as (connection, _):
        assert "policy_floor:activity_not_allowed" in record_allow(
            connection, tried[0], 2, 3
        )
    approve_plain_scope(organizations, engagement, 4)
    # A stopped engagement refuses everything.
    with organizations.admin.begin() as connection:
        connection.execute(
            update(Engagement)
            .where(Engagement.id == engagement)
            .values(
                status="stopped",
                stop_flag=True,
                stopped_by=organizations.people["lead"],
                stop_reason="client request",
                version=Engagement.version + 1,
            )
        )
    with as_member(organizations, "lead") as (connection, _):
        assert "policy_floor:engagement_stopped" in record_allow(
            connection, tried[0], 2, 4
        )


# --- M5-10 analysis job handlers ----------------------------------------------


def test_workers_handle_registered_tasks_from_scoped_evidence_only(
    upload_client, organizations, artifact_store, workers, monkeypatch
):
    engagement, plain = checks_engagement(upload_client, organizations, "handlers")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    generated = generate(organizations, engagement, run)
    with as_member(organizations, "lead") as (connection, _):
        for task in generated.created:
            check_task_policy(
                connection,
                org_id=organizations.org,
                actor=organizations.people["lead"],
                role=MembershipRole.LEAD,
                task_id=task,
            )
        rows = connection.execute(
            select(Task.id, Task.task_type, Task.input, Task.state).where(
                Task.run_id == run
            )
        ).all()
        foreign_observations = set(
            connection.execute(
                select(ObservationRow.id).where(
                    ObservationRow.engagement_id != UUID(str(engagement))
                )
            ).scalars()
        )
    queued = [row for row in rows if row.state == "queued"]
    assert queued
    with_asset = next(
        row
        for row in queued
        if row.input.get("asset_id") and not row.input.get("service_id")
    )
    alpha = workers["alpha"]
    # Without a lease there is no evidence; the API role cannot call the function.
    assert "lease_lost" in lease_error(
        alpha,
        lambda c: c.execute(
            text("SELECT * FROM sentinel.leased_evidence(:l)"), {"l": uuid4()}
        ).all(),
    )
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                text("SELECT * FROM sentinel.leased_evidence(:l)"), {"l": uuid4()}
            )
    assert worker_runner.process(alpha, with_asset.id) is worker_runner.Processed.STORED
    with as_member(organizations, "lead") as (connection, _):
        result = connection.scalar(
            select(TaskResult.result).where(TaskResult.task_id == with_asset.id)
        )
        state = connection.scalar(select(Task.state).where(Task.id == with_asset.id))
        own = {
            str(o)
            for o in connection.execute(
                select(ObservationRow.id).where(
                    ObservationRow.asset_id == UUID(with_asset.input["asset_id"])
                )
            ).scalars()
        }
    assert state == "evidence_collected"
    assert result["requires_analyst_review"] is True
    assert result["task_id"] == str(with_asset.id)
    cited = {
        item["observation_id"]
        for key in ("open_endpoints", "endpoints")
        for item in result.get(key, [])
    } | set(result.get("observations", []))
    assert cited and cited <= own
    assert not cited & {str(o) for o in foreign_observations}
    # A handler fault is reported as retryable, never raised into the worker.
    broken = next(row for row in queued if row.id != with_asset.id)

    def explode(work):
        raise RuntimeError("boom")

    monkeypatch.setattr(worker_runner, "handle", explode)
    assert (
        worker_runner.process(alpha, broken.id)
        is worker_runner.Processed.FAILED_RETRYABLE
    )
    monkeypatch.undo()
    # The dispatcher path: claim the outbox intents and process each task once.
    drained = worker_runner.drain(workers["beta"], limit=100)
    # Intents left by other tests' engagements may be blocked; this run's are stored.
    outcomes = {t: o for t, o in drained.items() if t in {row.id for row in rows}}
    assert outcomes and set(outcomes.values()) == {worker_runner.Processed.STORED}
    with as_member(organizations, "lead") as (connection, _):
        states = dict(
            connection.execute(
                select(Task.id, Task.state).where(Task.run_id == run)
            ).all()
        )
    assert states[broken.id] == "failed_retryable"
    assert {states[t] for t in outcomes} == {"evidence_collected"}


def test_one_tasks_approval_can_never_queue_another(
    organizations, report_needs_approval
):
    """Review 3, A1: approvals are bound to their task in the database."""
    engagement = plain_engagement(organizations, "approval-binding")
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=organizations.people["lead"],
            purpose="binding",
        )
        x, y = (
            propose(
                connection, organizations, engagement, run, {"k": k}, "draft_report"
            )
            for k in ("x", "y")
        )
        for task in (x, y):
            assert policy(connection, organizations, task).state is (
                TaskState.AWAITING_APPROVAL
            )
        approval_x, approval_y = approval_of(connection, x), approval_of(connection, y)
        assert (
            connection.scalar(select(Approval.task_id).where(Approval.id == approval_x))
            == x
        )
    assert decide_as(organizations, "reviewer", approval_x, True)
    with as_member(organizations, "lead") as (connection, _):
        # The runtime cannot point a task at another approval...
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                update(Task).where(Task.id == y).values(approval_id=approval_x)
            )
        # ...nor bind one through the function, nor change an approval's task.
        with pytest.raises(DBAPIError, match="task_not_in_policy_check"):
            with connection.begin_nested():
                connection.execute(
                    text("SELECT sentinel.await_task_approval(:t, :a, 1, 1, 'x')"),
                    {"t": y, "a": approval_x},
                )
        with pytest.raises(DBAPIError), connection.begin_nested():
            connection.execute(
                update(Approval).where(Approval.id == approval_x).values(task_id=y)
            )
        # Consuming X's approval and forging an allow for Y does not queue Y.
        connection.execute(
            update(Approval)
            .where(Approval.id == approval_x)
            .values(status="consumed", consumed_at=func.now())
        )
        version = connection.scalar(select(Task.version).where(Task.id == y))
        assert record_allow(connection, y, version, 1) is None
        with pytest.raises(TransitionRejected):
            move_task(
                connection,
                org_id=organizations.org,
                actor=organizations.people["lead"],
                task_id=y,
                to=TaskState.QUEUED,
                reason="borrow another task's approval",
                expected_version=version,
                scope_revision=1,
            )
        states = dict(
            connection.execute(
                select(Task.id, Task.state).where(Task.id.in_([x, y]))
            ).all()
        )
        assert states == {x: "awaiting_approval", y: "awaiting_approval"}
        assert approval_of(connection, y) == approval_y


# --- M5-11 retries, timeouts and dead letters -----------------------------------


def retry(organizations, run):
    with as_member(organizations, "lead") as (connection, _):
        return retry_failed(
            connection,
            org_id=organizations.org,
            actor=organizations.people["lead"],
            role=MembershipRole.LEAD,
            run_id=run,
        )


def end_backoff(organizations, task):
    with organizations.admin.begin() as connection:
        connection.execute(
            update(TaskLease)
            .where(TaskLease.task_id == task)
            .values(released_at=TaskLease.released_at - timedelta(hours=1))
        )


def task_state(organizations, task):
    with as_member(organizations, "lead") as (connection, _):
        return connection.execute(
            select(Task.state, Task.state_reason).where(Task.id == task)
        ).one()


def test_retries_back_off_dead_letter_and_never_retry_permission_failures(
    organizations, workers, monkeypatch
):
    engagement = plain_engagement(organizations, "retries")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="r"
        )
        flaky, denied, slow, revoked = (
            queued_task(connection, organizations, engagement, run, key)[0]
            for key in ("flaky", "denied", "slow", "revoked")
        )
    alpha = workers["alpha"]

    def explode(work):
        raise RuntimeError("transient")

    # A transient handler fault: retried after back-off, then dead-lettered after
    # MAX_ATTEMPTS leases.
    monkeypatch.setattr(worker_runner, "handle", explode)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        assert worker_runner.process(alpha, flaky) is Processed.FAILED_RETRYABLE
        report = retry(organizations, run)
        if attempt == MAX_ATTEMPTS:
            assert flaky in report.dead_lettered
            break
        assert flaky in report.waiting  # inside the back-off window
        end_backoff(organizations, flaky)
        assert flaky in retry(organizations, run).requeued
    monkeypatch.undo()
    state, reason = task_state(organizations, flaky)
    assert (
        state == "failed_final"
        and reason == f"dead_letter: {MAX_ATTEMPTS} attempts exhausted"
    )

    # A permission failure is dead-lettered at once and never requeued.
    with alpha.begin() as connection:
        lease = leases.acquire(connection, denied, ttl=60)
        leases.finish(connection, lease, "failed_retryable", "permission_denied: x")
    end_backoff(organizations, denied)
    assert denied in retry(organizations, run).dead_lettered
    assert task_state(organizations, denied)[0] == "failed_final"

    # A worker that outlives its lease (the task timeout) is recovered as retryable
    # and the task is retried through the policy check.
    with alpha.begin() as connection:
        stalled = leases.acquire(connection, slow, ttl=60)
    with organizations.admin.begin() as connection:
        connection.execute(
            update(TaskLease)
            .where(TaskLease.id == stalled)
            .values(expires_at=func.now() - timedelta(seconds=1))
        )
    with workers["beta"].begin() as connection:
        assert leases.recover_expired(connection) >= 1
    assert task_state(organizations, slow) == ("failed_retryable", "lease expired")
    end_backoff(organizations, slow)
    assert slow in retry(organizations, run).requeued

    # After the scope is revoked, a retry is refused by policy, not requeued.
    with alpha.begin() as connection:
        lease = leases.acquire(connection, revoked, ttl=60)
        leases.finish(connection, lease, "failed_retryable", "worker restarted")
    end_backoff(organizations, revoked)
    approve_plain_scope(organizations, engagement, 2, status="revoked")
    report = retry(organizations, run)
    assert revoked in report.refused and revoked not in report.requeued
    assert task_state(organizations, revoked)[0] == "failed_final"

    with organizations.admin.begin() as connection:
        lettered = set(
            connection.execute(
                text(
                    "SELECT object_id FROM sentinel.audit_events "
                    "WHERE action = 'task.dead_lettered'"
                )
            ).scalars()
        )
    assert {str(flaky), str(denied)} <= {str(t) for t in lettered}


def test_uncertain_result_delivery_is_reconciled_to_one_result(
    organizations, workers, monkeypatch
):
    engagement = plain_engagement(organizations, "reconcile")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="u"
        )
        task, _ = queued_task(connection, organizations, engagement, run, "uncertain")
    real = leases.submit_result
    calls = []

    def commit_then_drop(connection, lease, result, reason):
        calls.append(lease)
        if len(calls) == 1:
            # The result commits on another connection, then this one "drops".
            with workers["alpha"].begin() as other:
                real(other, lease, result, reason)
            raise OperationalError("SELECT 1", {}, Exception("connection lost"))
        return real(connection, lease, result, reason)

    monkeypatch.setattr(worker_runner.leases, "submit_result", commit_then_drop)
    assert worker_runner.process(workers["alpha"], task) is Processed.DUPLICATE
    assert len(calls) == 2
    with as_member(organizations, "lead") as (connection, _):
        assert (
            connection.scalar(select(func.count()).where(TaskResult.task_id == task))
            == 1
        )
        assert connection.scalar(select(Task.state).where(Task.id == task)) == (
            "evidence_collected"
        )


def test_permission_errors_while_reading_end_the_task_without_retry(
    organizations, workers, monkeypatch
):
    engagement = plain_engagement(organizations, "permission")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="p"
        )
        task, _ = queued_task(connection, organizations, engagement, run, "perm")

    class Denied(Exception):
        sqlstate = "42501"

    def refuse(connection, lease):
        raise ProgrammingError("SELECT", {}, Denied())

    monkeypatch.setattr(worker_runner, "_evidence", refuse)
    assert worker_runner.process(workers["alpha"], task) is Processed.FAILED_FINAL
    assert task_state(organizations, task) == ("failed_final", "permission_denied")


# --- M5-12 step/time/token/job limits --------------------------------------------


def limit_events(organizations, run):
    with organizations.admin.begin() as connection:
        return (
            connection.execute(
                text(
                    "SELECT reason FROM sentinel.audit_events "
                    "WHERE action = 'run.limit_reached' AND object_id = :run "
                    "ORDER BY id"
                ),
                {"run": str(run)},
            )
            .scalars()
            .all()
        )


def fill_run(organizations, engagement, run, count):
    """Bulk tasks straight into a run (admin), to bring it near the task cap."""
    with organizations.admin.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO sentinel.tasks (id, org_id, engagement_id, run_id, task_type, "
                "input, input_hash, state_reason, created_by) "
                "SELECT gen_random_uuid(), :org, :eng, :run, 'review_inventory', "
                "jsonb_build_object('n', n), md5(n::text) || md5(n::text), 'filler', "
                ":actor FROM generate_series(1, :count) AS n"
            ),
            {
                "org": str(organizations.org),
                "eng": str(engagement),
                "run": str(run),
                "actor": str(organizations.people["lead"]),
                "count": count,
            },
        )


def test_run_task_cap_is_enforced_by_the_database(upload_client, organizations):
    engagement, _ = checks_engagement(upload_client, organizations, "limit-db")
    run = new_run(organizations, engagement)
    fill_run(organizations, engagement, run, 500)
    with pytest.raises(DBAPIError, match="run_job_limit"):
        with as_member(organizations, "lead") as (connection, _):
            propose(connection, organizations, engagement, run, {"note": "one more"})
    # Another run of the same engagement is unaffected.
    other = new_run(organizations, engagement)
    with as_member(organizations, "lead") as (connection, _):
        assert propose(connection, organizations, engagement, other, {"note": "ok"})


def test_coordinator_stops_with_explicit_job_and_time_limits(
    upload_client, organizations, artifact_store
):
    engagement, plain = checks_engagement(upload_client, organizations, "limit-graph")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)

    capped = new_run(organizations, engagement)
    fill_run(organizations, engagement, capped, 499)
    result = coordinate_run(organizations, engagement, capped)
    assert result["stop_reason"] == "job_limit"
    assert limit_events(organizations, capped) == ["job_limit"]
    with as_member(organizations, "lead") as (connection, _):
        assert (
            connection.scalar(select(func.count()).where(Task.run_id == capped)) == 499
        )

    ticks = iter(range(0, 10_000, 100))
    slow = new_run(organizations, engagement)
    timed = coordinate_run(
        organizations, engagement, slow, max_duration=150, clock=lambda: next(ticks)
    )
    assert timed["stop_reason"] == "time_limit"
    assert timed["deadline"] == 150 and timed["steps"] >= 1
    assert limit_events(organizations, slow) == ["time_limit"]
    # The stop is final for that thread: calling again does not run more steps.
    again = coordinate_run(organizations, engagement, slow)
    assert again == timed

    stepped = new_run(organizations, engagement)
    assert (
        coordinate_run(organizations, engagement, stepped, max_steps=1)["stop_reason"]
        == "step_limit"
    )
    assert limit_events(organizations, stepped) == ["step_limit"]


def test_model_planning_stops_at_the_runs_token_budget(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "limit-tokens", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    assert decide(upload_client, headers, revise(1), "approval").status_code == 200
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    with organizations.admin.begin() as connection:
        observations = list(
            connection.execute(
                select(ObservationRow.id).where(
                    ObservationRow.engagement_id == engagement
                )
            ).scalars()
        )
    run = new_run(organizations, engagement)
    provider = MockProvider(["not json"] * 10)

    def plan(**options):
        with as_member(organizations, "lead") as (connection, _):
            return plan_with_model(
                connection,
                ModelRouter(provider),
                org_id=organizations.org,
                engagement_id=engagement,
                run_id=run,
                actor=organizations.people["lead"],
                observation_ids=observations,
                **options,
            )

    first = plan()
    assert first.outcome is PlanOutcome.REJECTED
    with as_member(organizations, "lead") as (connection, _):
        used = connection.execute(
            select(
                func.count(),
                func.sum(ModelUsage.input_tokens + ModelUsage.output_tokens),
            ).where(ModelUsage.run_id == run)
        ).one()
    assert used[0] >= 2 and used[1] > 0  # every attempt, repairs included
    calls = len(provider.requests)
    stopped = plan(max_tokens=int(used[1]))
    assert stopped.outcome is PlanOutcome.REFUSED
    assert stopped.problems == ("token_limit",) and stopped.triage is None
    assert len(provider.requests) == calls  # the model was not called


def test_a_slow_model_never_delays_a_global_stop_and_planning_rechecks_after(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "slow-model", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    assert decide(upload_client, headers, revise(1), "approval").status_code == 200
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    with organizations.admin.begin() as connection:
        evidence = connection.execute(
            select(ObservationRow.id, ObservationRow.asset_id)
            .join(Asset, Asset.id == ObservationRow.asset_id)
            .where(
                ObservationRow.engagement_id == engagement,
                Asset.canonical_identifier == "192.0.2.10",
            )
            .limit(1)
        ).one()
    run = new_run(organizations, engagement)
    calling = threading.Event()
    release = threading.Event()

    class SlowProvider(MockProvider):
        def complete(self, request):
            calling.set()
            assert release.wait(10)
            return super().complete(request)

    reply = {
        "task_type": "review_configuration_evidence",
        "engagement_id": str(engagement),
        "scope_revision": 1,
        "asset_ids": [str(evidence.asset_id)],
        "evidence_ids": [str(evidence.id)],
        "summary": "Review the service banner.",
        "uncertainty": "medium",
    }
    results = []

    def plan():
        with as_member(organizations, "lead") as (connection, _):
            results.append(
                plan_with_model(
                    connection,
                    ModelRouter(SlowProvider([json.dumps(reply)])),
                    org_id=organizations.org,
                    engagement_id=engagement,
                    run_id=run,
                    actor=organizations.people["lead"],
                    observation_ids=[evidence.id],
                )
            )

    planner = threading.Thread(target=plan)
    planner.start()
    try:
        assert calling.wait(10)
        stopped_at = time.monotonic()
        with organizations.admin.begin() as connection:
            set_global_stop(connection, stopped=True, operator="op", reason="drill")
        # The stop commits while the model is still answering.
        assert time.monotonic() - stopped_at < 3
        release.set()
        planner.join(10)
        assert not planner.is_alive()
    finally:
        release.set()
        with organizations.admin.begin() as connection:
            set_global_stop(connection, stopped=False, operator="op", reason="done")
    (result,) = results
    assert result.outcome is PlanOutcome.REFUSED and result.task_id is None
    assert result.problems == ("scope_denied:global_stop",)
    with as_member(organizations, "lead") as (connection, _):
        assert (
            connection.scalar(select(func.count()).where(ModelUsage.run_id == run)) == 1
        )  # the call was still accounted
        assert not connection.scalar(select(func.count()).where(Task.run_id == run))


def test_a_scope_approved_during_the_model_call_refuses_the_stale_proposal(
    upload_client, organizations, artifact_store
):
    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "scope-mid-call", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    assert decide(upload_client, headers, revise(1), "approval").status_code == 200
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    with organizations.admin.begin() as connection:
        evidence = connection.execute(
            select(ObservationRow.id, ObservationRow.asset_id)
            .join(Asset, Asset.id == ObservationRow.asset_id)
            .where(
                ObservationRow.engagement_id == engagement,
                Asset.canonical_identifier == "192.0.2.10",
            )
            .limit(1)
        ).one()
    run = new_run(organizations, engagement)
    decided = {}

    class ScopeChangesMidCall(MockProvider):
        def complete(self, request):
            started = time.monotonic()
            decided["status"] = decide(
                upload_client, headers, revise(2), "approval"
            ).status_code
            decided["took"] = time.monotonic() - started
            return super().complete(request)

    reply = {
        "task_type": "review_configuration_evidence",
        "engagement_id": str(engagement),
        "scope_revision": 1,
        "asset_ids": [str(evidence.asset_id)],
        "evidence_ids": [str(evidence.id)],
        "summary": "Review the service banner.",
        "uncertainty": "medium",
    }
    with as_member(organizations, "lead") as (connection, _):
        result = plan_with_model(
            connection,
            ModelRouter(ScopeChangesMidCall([json.dumps(reply)])),
            org_id=organizations.org,
            engagement_id=engagement,
            run_id=run,
            actor=organizations.people["lead"],
            observation_ids=[evidence.id],
        )
    # The scope decision did not wait for the model, and the proposal made against
    # revision 1 is not filed under revision 2.
    assert decided["status"] == 200 and decided["took"] < 3
    assert result.outcome is PlanOutcome.REFUSED and result.task_id is None
    assert result.problems == ("scope_changed",)


# --- M5-13 cancellation and emergency stop ----------------------------------------


def test_cancelling_a_run_revokes_active_work_and_refuses_new_leases(
    upload_client, organizations, artifact_store, workers, monkeypatch
):
    from packages.database.cancellation import halt_run

    engagement, plain = checks_engagement(upload_client, organizations, "cancel-run")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    coordinate_run(organizations, engagement, run)
    with as_member(organizations, "lead") as (connection, _):
        queued = list(
            connection.execute(
                select(Task.id)
                .where(Task.run_id == run, Task.state == "queued")
                .order_by(Task.id)
            ).scalars()
        )
    assert len(queued) >= 3
    in_flight, held, *rest = queued
    alpha = workers["alpha"]
    with alpha.begin() as connection:
        held_lease = leases.acquire(connection, held)
    assert held_lease is not None

    def halt(reason, to=RunState.CANCELLED, role="lead"):
        with as_member(organizations, role) as (connection, _):
            return halt_run(
                connection,
                org_id=organizations.org,
                actor=organizations.people[role],
                run_id=run,
                reason=reason,
                to=to,
            )

    # Only planners may halt a run.
    with pytest.raises(TransitionRejected):
        halt("not mine", role="reviewer")
    real = worker_runner.handle
    halted = []

    def handle_then_cancel(work):
        result = real(work)
        halted.append(halt("analyst cancelled the run"))  # while the worker holds it
        return result

    monkeypatch.setattr(worker_runner, "handle", handle_then_cancel)
    assert worker_runner.process(alpha, in_flight) is worker_runner.Processed.STOPPED
    monkeypatch.setattr(worker_runner, "handle", real)
    (report,) = halted
    assert set(report.cancelled) == set(queued) and report.leases_revoked == 2

    # The held lease is dead for every call; nothing was stored for either task.
    for call in (
        lambda c: leases.heartbeat(c, held_lease),
        lambda c: leases.leased_task(c, held_lease),
        lambda c: leases.submit_result(c, held_lease, {"x": 1}, "late"),
    ):
        assert "lease_lost" in lease_error(alpha, call)
    with organizations.admin.begin() as connection:
        outcomes = set(
            connection.execute(
                select(TaskLease.outcome).where(
                    TaskLease.task_id.in_([in_flight, held])
                )
            ).scalars()
        )
        stored = connection.scalar(
            select(func.count()).where(TaskResult.task_id.in_(queued))
        )
        run_state = connection.scalar(select(Run.state).where(Run.id == run))
        states = set(
            connection.execute(select(Task.state).where(Task.run_id == run)).scalars()
        )
    assert outcomes == {"revoked"} and stored == 0 and run_state == "cancelled"
    assert "queued" not in states and "running" not in states
    # No new lease, task, queueing or coordinator step in the halted run.
    for task in rest[:1]:
        assert "task_not_queued" in lease_error(
            alpha, lambda c, task=task: leases.acquire(c, task)
        )
    with pytest.raises(DBAPIError, match="run_not_open"):
        with as_member(organizations, "lead") as (connection, _):
            propose(connection, organizations, engagement, run, {"note": "late"})
    with pytest.raises(TransitionRejected, match="run_not_open"):
        coordinate_run(organizations, engagement, run)
    # A halted run cannot be halted again.
    with pytest.raises(TransitionRejected):
        halt("twice", to=RunState.STOPPED)


def test_a_paused_run_gets_no_new_leases(
    upload_client, organizations, artifact_store, workers
):
    engagement, plain = checks_engagement(upload_client, organizations, "pause-run")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    coordinate_run(organizations, engagement, run)
    with as_member(organizations, "lead") as (connection, _):
        task = connection.scalar(
            select(Task.id).where(Task.run_id == run, Task.state == "queued").limit(1)
        )
        pending = propose(connection, organizations, engagement, run, {"note": "p"})
        version = connection.scalar(select(Run.version).where(Run.id == run))
        move_run(
            connection,
            org_id=organizations.org,
            actor=organizations.people["lead"],
            run_id=run,
            to=RunState.PAUSED,
            reason="analyst paused",
            expected_version=version,
        )
    assert "run_not_open" in lease_error(
        workers["alpha"], lambda c: leases.acquire(c, task)
    )
    # Nor does any task move towards the queue, whoever writes it.
    with organizations.admin.begin() as connection:
        with pytest.raises(DBAPIError, match="run_not_open"):
            connection.execute(
                update(Task)
                .where(Task.id == pending)
                .values(
                    state="policy_check",
                    state_reason="forced",
                    version=Task.version + 1,
                )
            )


# --- M5-14 pause/resume after scope validation -------------------------------------


def test_paused_runs_resume_only_under_the_same_scope_and_valid_approvals(
    upload_client, organizations, artifact_store, inventory_needs_approval
):
    from packages.database.run_control import pause_run, resume_run

    headers = draft_session(upload_client, organizations, "lead")
    engagement, revise = engagement_with_scope(
        upload_client, headers, "pause-resume", SCOPE_TARGETS, SCOPE_EXCLUSIONS
    )
    assert decide(upload_client, headers, revise(1), "approval").status_code == 200
    xml = uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")
    assert run_import(upload_client, headers, xml, "nmap_xml").status_code == 200
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)

    def control(action, run, role="lead"):
        with as_member(organizations, role) as (connection, member):
            options = {"role": member.role} if action is resume_run else {}
            return action(
                connection,
                org_id=organizations.org,
                actor=organizations.people[role],
                run_id=run,
                reason="analyst control",
                **options,
            )

    def run_state(run):
        with organizations.admin.begin() as connection:
            return connection.execute(
                select(Run.state, Run.scope_revision).where(Run.id == run)
            ).one()

    first = new_run(organizations, engagement)
    paused = coordinate_run(organizations, engagement, first)
    assert paused["phase"] == "awaiting_approval"
    assert tuple(run_state(first)) == ("running", 1)  # bound when it started
    waiting = [UUID(t) for t in paused["awaiting"]]
    assert len(waiting) >= 3
    control(pause_run, first)
    with pytest.raises(TransitionRejected, match="run_not_open"):
        coordinate_run(organizations, engagement, first, resume_approvals=True)
    with pytest.raises(TransitionRejected, match="run_not_paused"):
        control(resume_run, new_run(organizations, engagement))
    with as_member(organizations, "lead") as (connection, _):
        approvals = {task: approval_of(connection, task) for task in waiting}
    granted, rejected, pending, *others = waiting
    assert decide_as(organizations, "reviewer", approvals[granted], True)
    assert decide_as(organizations, "reviewer", approvals[rejected], False)
    resumed = control(resume_run, first)
    assert resumed.queued == [granted]
    assert resumed.not_queued[rejected] == "rejected"
    assert resumed.not_queued[pending] == "awaiting_approval"
    assert run_state(first).state == "running"
    with as_member(organizations, "lead") as (connection, _):
        states = dict(
            connection.execute(
                select(Task.id, Task.state).where(Task.id.in_(waiting))
            ).all()
        )
    assert states[granted] == "queued" and states[rejected] == "rejected"
    assert states[pending] == "awaiting_approval"

    # A new scope revision while paused: the run cannot resume under it.
    second = new_run(organizations, engagement)
    assert coordinate_run(organizations, engagement, second)["phase"] == (
        "awaiting_approval"
    )
    control(pause_run, second)
    assert decide(upload_client, headers, revise(2), "approval").status_code == 200
    with pytest.raises(TransitionRejected, match="scope_changed"):
        control(resume_run, second)
    assert run_state(second).state == "paused"
    # The first run, bound to revision 1, cannot resume either once paused.
    control(pause_run, first)
    with pytest.raises(TransitionRejected, match="scope_changed"):
        control(resume_run, first)

    # A stopped engagement refuses any resume before scope is even compared.
    with organizations.admin.begin() as connection:
        connection.execute(
            update(Engagement)
            .where(Engagement.id == UUID(str(engagement)))
            .values(
                status="stopped",
                stop_flag=True,
                stopped_by=organizations.people["lead"],
                stop_reason="client request",
                version=Engagement.version + 1,
            )
        )
    with pytest.raises(TransitionRejected, match="scope_denied"):
        control(resume_run, second)
    # A caller that keeps its transaction after a refusal keeps the audit row.
    with as_member(organizations, "lead") as (connection, member):
        with pytest.raises(TransitionRejected):
            resume_run(
                connection,
                org_id=organizations.org,
                actor=organizations.people["lead"],
                role=member.role,
                run_id=second,
                reason="try again",
            )
    with organizations.admin.begin() as connection:
        denied = (
            connection.execute(
                text(
                    "SELECT reason FROM sentinel.audit_events "
                    "WHERE action = 'run.resume_denied' AND object_id = :run"
                ),
                {"run": str(second)},
            )
            .scalars()
            .all()
        )
    assert denied == ["scope_denied:engagement_stopped"]


# --- M5-15 event persistence and SSE cursor ----------------------------------------


def sse_events(body):
    """Parse an SSE body into (id, event, data) triples."""
    events = []
    for block in body.split("\n\n"):
        fields = dict(
            line.split(": ", 1) for line in block.splitlines() if ": " in line
        )
        if "id" in fields:
            events.append((fields["id"], fields["event"], json.loads(fields["data"])))
    return events


def test_run_event_stream_resumes_without_duplicates_and_filters_tenants(
    upload_client, organizations, artifact_store
):
    from packages.database.events import Cursor, run_events

    engagement, plain = checks_engagement(upload_client, organizations, "events")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    coordinate_run(organizations, engagement, run)
    route = f"/v1/runs/{run}/events"

    first = upload_client.get(route, headers=plain)
    assert first.status_code == 200, first.text
    assert first.headers["content-type"].startswith("text/event-stream")
    assert first.headers["cache-control"] == "no-store"
    assert first.text.startswith("retry: ")
    everything = sse_events(first.text)
    with as_member(organizations, "lead") as (connection, _):
        tasks = connection.scalar(select(func.count()).where(Task.run_id == run))
        transitions = connection.scalar(
            select(func.count()).where(LifecycleEvent.run_id == run)
        )
    assert len(everything) == transitions and tasks >= 3
    kinds = {kind for _, kind, _ in everything}
    assert kinds == {"run", "task"}
    assert everything[0][2]["to_state"] == "created"
    cursors = [Cursor.parse(event_id) for event_id, _, _ in everything]
    assert cursors == sorted(cursors, key=lambda c: (c.txid, c.id))
    assert len(set(cursors)) == len(cursors)
    assert "192.0.2" not in first.text  # identifiers and states only

    # A reconnect resumes exactly after the last event the client saw.
    middle = everything[2][0]
    resumed = upload_client.get(route, headers={**plain, "Last-Event-ID": middle})
    assert sse_events(resumed.text) == everything[3:]
    paged = upload_client.get(
        route, params={"after": middle, "limit": 2}, headers=plain
    )
    assert sse_events(paged.text) == everything[3:5]
    last = everything[-1][0]
    caught_up = upload_client.get(route, headers={**plain, "Last-Event-ID": last})
    assert sse_events(caught_up.text) == []
    # New transitions appear after the cursor, once.
    with as_member(organizations, "lead") as (connection, _):
        version = connection.scalar(select(Run.version).where(Run.id == run))
        move_run(
            connection,
            org_id=organizations.org,
            actor=organizations.people["lead"],
            run_id=run,
            to=RunState.PAUSED,
            reason="analyst paused",
            expected_version=version,
        )
    (paused,) = sse_events(
        upload_client.get(route, headers={**plain, "Last-Event-ID": last}).text
    )
    assert paused[1] == "run" and paused[2]["to_state"] == "paused"

    for bad in ("1", "x.1", "1.-1", "01.2", "1.2.3", "99999999999999999999999.1"):
        response = upload_client.get(route, headers={**plain, "Last-Event-ID": bad})
        assert response.status_code == 400, bad
    assert upload_client.get(
        f"/v1/runs/{uuid4()}/events", headers=plain
    ).status_code == (404)
    other_org = {**plain, "X-Organization-ID": str(organizations.unrelated)}
    assert upload_client.get(route, headers=other_org).status_code == 404
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        assert upload_client.get(route, headers=reviewer).status_code == 403
    # Row security filters the stream itself, not only the route.
    with tenant_transaction(
        organizations.runtime, organizations.foreign, organizations.unrelated
    ) as (connection, _):
        with pytest.raises(TransitionRejected, match="run_unavailable"):
            run_events(connection, run)
        assert (
            connection.scalar(select(func.count()).where(LifecycleEvent.run_id == run))
            == 0
        )


def test_run_events_are_delivered_in_commit_order_without_gaps(
    upload_client, organizations, artifact_store
):
    from packages.database.events import run_events

    engagement, _ = checks_engagement(upload_client, organizations, "events-order")
    run = new_run(organizations, engagement)
    with as_member(organizations, "lead") as (connection, _):
        late = propose(connection, organizations, engagement, run, {"note": "late"})
    with as_member(organizations, "lead") as (connection, _):
        seen = run_events(connection, run)
    cursor = seen[-1].cursor
    # The first writer takes its event id, then a second writer commits first.
    slow = organizations.runtime.connect()
    try:
        with slow.begin():
            slow.execute(
                text("SELECT set_config('sentinel.org_id', :o, true)"),
                {"o": str(organizations.org)},
            )
            slow.execute(
                text("SELECT set_config('sentinel.user_id', :u, true)"),
                {"u": str(organizations.people["lead"])},
            )
            early = propose(slow, organizations, engagement, run, {"note": "slow"})
            # A task transition: it takes neither the run's locks nor the
            # organization's audit-chain lock, so it commits while `slow` is open.
            with organizations.admin.begin() as connection:
                connection.execute(
                    update(Task)
                    .where(Task.id == late)
                    .values(
                        state="cancelled",
                        state_reason="operator cancelled",
                        version=Task.version + 1,
                    )
                )
            with as_member(organizations, "lead") as (connection, _):
                # The committed later event is held back while the earlier
                # transaction is still open, so the cursor cannot pass it.
                assert run_events(connection, run, cursor) == []
    finally:
        slow.close()
    with as_member(organizations, "lead") as (connection, _):
        after = run_events(connection, run, cursor)
    assert [(event.object_id, event.to_state) for event in after] == [
        (early, "proposed"),
        (late, "cancelled"),  # committed first, delivered second
    ]
    assert after[0].cursor.id < after[1].cursor.id


# --- Review 4 fixes ----------------------------------------------------------------


def queued_tasks(organizations, run):
    with as_member(organizations, "lead") as (connection, _):
        return list(
            connection.execute(
                select(Task.id).where(Task.run_id == run, Task.state == "queued")
            ).scalars()
        )


def test_tasks_dispatched_while_halted_are_dispatched_again_on_resume(
    upload_client, organizations, artifact_store, workers
):
    from packages.database.run_control import pause_run, resume_run

    engagement, plain = checks_engagement(upload_client, organizations, "redispatch")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    coordinate_run(organizations, engagement, run)
    waiting = queued_tasks(organizations, run)
    assert waiting
    alpha = workers["alpha"]

    def drain_all():
        outcomes = {}
        for _ in range(20):
            batch = worker_runner.drain(alpha, 100)
            if not batch and not pending():
                break
            outcomes.update(batch)
        return outcomes

    def pending():
        with organizations.admin.begin() as connection:
            return connection.scalar(
                select(func.count()).where(
                    JobOutbox.run_id == run, JobOutbox.dispatched_at.is_(None)
                )
            )

    with as_member(organizations, "lead") as (connection, _):
        pause_run(
            connection,
            org_id=organizations.org,
            actor=organizations.people["lead"],
            run_id=run,
            reason="analyst paused",
        )
    drain_all()  # every lease is refused while paused; the intents are used up
    assert pending() == 0 and set(queued_tasks(organizations, run)) == set(waiting)
    # Only a lead may re-dispatch, and only through the definer function.
    with as_member(organizations, "reviewer") as (connection, _):
        with pytest.raises(DBAPIError, match="permission_denied"):
            connection.execute(
                text("SELECT sentinel.redispatch_queued(:e, :r)"),
                {"e": str(engagement), "r": str(run)},
            )
    with pytest.raises(DBAPIError, match="dispatched once"):
        with alpha.begin() as connection:
            connection.execute(
                update(JobOutbox)
                .where(JobOutbox.run_id == run)
                .values(dispatched_at=None)
            )
    with as_member(organizations, "lead") as (connection, member):
        resumed = resume_run(
            connection,
            org_id=organizations.org,
            actor=organizations.people["lead"],
            role=member.role,
            run_id=run,
            reason="analyst resumed",
        )
    assert resumed.redispatched == len(waiting)
    outcomes = drain_all()
    assert {outcomes[task] for task in waiting} == {worker_runner.Processed.STORED}
    assert queued_tasks(organizations, run) == []


def test_global_resume_dispatches_refused_intents_again(
    upload_client, organizations, artifact_store, workers
):
    engagement, plain = checks_engagement(upload_client, organizations, "redispatch-g")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    coordinate_run(organizations, engagement, run)
    waiting = queued_tasks(organizations, run)
    assert waiting
    alpha = workers["alpha"]
    with organizations.admin.begin() as connection:
        set_global_stop(connection, stopped=True, operator="op", reason="drill")
    try:
        for _ in range(10):
            if not worker_runner.drain(alpha, 100):
                break
    finally:
        with organizations.admin.begin() as connection:
            set_global_stop(connection, stopped=False, operator="op", reason="done")
    assert set(queued_tasks(organizations, run)) == set(waiting)
    outcomes = {}
    for _ in range(10):
        batch = worker_runner.drain(alpha, 100)
        if not batch:
            break
        outcomes.update(batch)
    assert {outcomes[task] for task in waiting} == {worker_runner.Processed.STORED}


def test_model_usage_survives_a_run_halted_during_planning(
    upload_client, organizations, artifact_store
):
    engagement, _ = checks_engagement(upload_client, organizations, "usage-halt")
    with organizations.admin.begin() as connection:
        observations = list(
            connection.execute(
                select(ObservationRow.id).where(
                    ObservationRow.engagement_id == engagement
                )
            ).scalars()
        )
        inside = connection.execute(
            select(ObservationRow.id, ObservationRow.asset_id)
            .join(Asset, Asset.id == ObservationRow.asset_id)
            .where(
                ObservationRow.engagement_id == engagement,
                Asset.canonical_identifier == "192.0.2.10",
            )
            .limit(1)
        ).one()
    run = new_run(organizations, engagement)
    reply = json.dumps(
        {
            "task_type": "review_configuration_evidence",
            "engagement_id": str(engagement),
            "scope_revision": 1,
            "asset_ids": [str(inside.asset_id)],
            "evidence_ids": [str(inside.id)],
            "summary": "Review the service banner.",
            "uncertainty": "medium",
        }
    )

    class HaltingProvider(MockProvider):
        def complete(self, request):
            response = super().complete(request)
            # Another session cancels the run while the model is answering.
            with organizations.admin.begin() as connection:
                connection.execute(
                    update(Run)
                    .where(Run.id == run)
                    .values(
                        state="cancelled",
                        state_reason="operator cancelled",
                        version=Run.version + 1,
                    )
                )
            return response

    with as_member(organizations, "lead") as (connection, _):
        result = plan_with_model(
            connection,
            ModelRouter(HaltingProvider([reply])),
            org_id=organizations.org,
            engagement_id=engagement,
            run_id=run,
            actor=organizations.people["lead"],
            observation_ids=observations,
        )
    assert result.outcome is PlanOutcome.REFUSED
    assert result.problems == ("run_not_open",)
    with organizations.admin.begin() as connection:
        spent = connection.scalar(
            select(func.sum(ModelUsage.input_tokens + ModelUsage.output_tokens)).where(
                ModelUsage.run_id == run
            )
        )
        tasks = connection.scalar(select(func.count()).where(Task.run_id == run))
    assert spent and spent > 0 and tasks == 0


def test_run_scope_binding_is_write_once(upload_client, organizations, artifact_store):
    engagement, plain = checks_engagement(upload_client, organizations, "scope-once")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    coordinate_run(organizations, engagement, run)
    with organizations.admin.begin() as connection:
        assert connection.scalar(select(Run.scope_revision).where(Run.id == run)) == 1
        with pytest.raises(DBAPIError, match="write-once"):
            with connection.begin_nested():
                connection.execute(
                    update(Run)
                    .where(Run.id == run)
                    .values(
                        state="paused",
                        state_reason="rebind",
                        scope_revision=2,
                        version=Run.version + 1,
                    )
                )


# --- M5-16 fault injection (G5) ----------------------------------------------------


@pytest.mark.parametrize("method", ["put", "put_writes"])
def test_g5_coordinator_crash_at_every_checkpoint_yields_one_logical_job_each(
    upload_client, organizations, artifact_store, monkeypatch, method
):
    """Crash the coordinator at every checkpoint write in turn.

    `put_writes` saves a finished step's output: crashing there is the replay window
    (the step's database transaction committed, its output was not saved, so resume
    runs the step again). `put` saves the checkpoint after those writes: crashing
    there exercises the recovery of saved writes without routing."""
    from langgraph.checkpoint.postgres import PostgresSaver

    engagement, plain = checks_engagement(
        upload_client, organizations, f"g5-crash-{method}"
    )
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    monkeypatch.setattr("packages.agent.coordinator.BATCH", 5)
    real_put = getattr(PostgresSaver, method)

    class Crash(Exception):
        pass

    def summary(run):
        with as_member(organizations, "lead") as (connection, _):
            tasks = connection.execute(
                select(Task.task_type, Task.input_hash, Task.state).where(
                    Task.run_id == run
                )
            ).all()
            intents = connection.execute(
                select(JobOutbox.task_id, func.count())
                .where(JobOutbox.run_id == run)
                .group_by(JobOutbox.task_id)
            ).all()
            started = connection.scalar(
                select(func.count()).where(
                    LifecycleEvent.object_id == run,
                    LifecycleEvent.reason == "coordinator started",
                )
            )
        return tasks, intents, started

    from packages.database.cancellation import halt_run

    def retire(run):
        # Live tasks in an engagement are never planned twice; cancel this run's
        # so the next run plans the same checks again.
        with as_member(organizations, "lead") as (connection, _):
            halt_run(
                connection,
                org_id=organizations.org,
                actor=organizations.people["lead"],
                run_id=run,
                reason="next fault injection",
            )

    reference = new_run(organizations, engagement)
    clean = coordinate_run(organizations, engagement, reference)
    assert clean["stop_reason"] == "admitted"
    ref_tasks, _, _ = summary(reference)
    expected = sorted((t.task_type, t.input_hash, t.state) for t in ref_tasks)
    assert len(expected) >= 10
    retire(reference)

    crashed_at = 0
    for point in range(1, 30):
        calls = []

        def put(self, *args, **kwargs):
            calls.append(1)
            if len(calls) == point:
                raise Crash(point)
            return real_put(self, *args, **kwargs)

        run = new_run(organizations, engagement)
        monkeypatch.setattr(PostgresSaver, method, put)
        try:
            coordinate_run(organizations, engagement, run)
        except Crash:
            crashed_at += 1
        else:
            monkeypatch.setattr(PostgresSaver, method, real_put)
            retire(run)
            break  # past the last checkpoint: nothing left to crash
        monkeypatch.setattr(PostgresSaver, method, real_put)
        final = coordinate_run(organizations, engagement, run)
        assert final["stop_reason"] == "admitted", (
            point,
            {
                k: v
                for k, v in final.items()
                if k
                not in (
                    "org_id",
                    "engagement_id",
                    "run_id",
                    "actor_id",
                    "catalog_sha256",
                    "task_ids",
                )
            },
        )
        tasks, intents, started = summary(run)
        # The same logical jobs as an uninterrupted run, once each.
        assert sorted((t.task_type, t.input_hash, t.state) for t in tasks) == (
            expected
        ), point
        assert all(count == 1 for _, count in intents), point
        assert started == 1, point
        retire(run)
    assert crashed_at >= 6  # every step boundary was exercised


def test_g5_worker_crash_mid_task_is_recovered_with_exactly_one_result(
    upload_client, organizations, artifact_store, workers
):
    engagement, plain = checks_engagement(upload_client, organizations, "g5-worker")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    coordinate_run(organizations, engagement, run)
    task = queued_tasks(organizations, run)[0]
    alpha, beta = workers["alpha"], workers["beta"]
    # Worker alpha leases the task, reads it and dies without reporting.
    with alpha.begin() as connection:
        crashed = leases.acquire(connection, task, ttl=60)
    with alpha.begin() as connection:
        leases.leased_task(connection, crashed)
    with organizations.admin.begin() as connection:
        connection.execute(
            update(TaskLease)
            .where(TaskLease.id == crashed)
            .values(expires_at=func.now() - timedelta(seconds=1))
        )
    with beta.begin() as connection:
        assert leases.recover_expired(connection) >= 1
    end_backoff(organizations, task)
    assert task in retry(organizations, run).requeued
    assert worker_runner.process(beta, task) is worker_runner.Processed.STORED
    # The crashed worker comes back and tries to report: refused, nothing changes.
    assert "lease_lost" in lease_error(
        alpha, lambda c: leases.submit_result(c, crashed, {"late": True}, "late")
    )
    with organizations.admin.begin() as connection:
        results = connection.scalar(
            select(func.count()).where(TaskResult.task_id == task)
        )
        outcomes = sorted(
            connection.execute(
                select(TaskLease.outcome).where(TaskLease.task_id == task)
            ).scalars()
        )
        state = connection.scalar(select(Task.state).where(Task.id == task))
    assert results == 1 and state == "evidence_collected"
    assert outcomes == ["evidence_collected", "expired"]


# --- Re-review of the review 4 fixes -----------------------------------------------


def test_any_planner_may_redispatch_and_engagement_resume_redispatches(
    upload_client, organizations, artifact_store, workers
):
    engagement, plain = checks_engagement(upload_client, organizations, "redispatch-e")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    coordinate_run(organizations, engagement, run)
    waiting = queued_tasks(organizations, run)
    assert waiting
    with as_member(organizations, "analyst") as (connection, _):
        assert (
            connection.scalar(
                text("SELECT sentinel.redispatch_queued(:e, :r)"),
                {"e": str(engagement), "r": str(run)},
            )
            == 0  # nothing dispatched yet, and no permission error
        )
    route = f"/v1/engagements/{engagement}"
    stopped = upload_client.post(
        route + "/stop", json={"reason": "drill"}, headers=plain
    )
    assert stopped.status_code == 200, stopped.text
    alpha = workers["alpha"]
    for _ in range(10):
        if not worker_runner.drain(alpha, 100):
            break
    assert set(queued_tasks(organizations, run)) == set(waiting)
    resumed = upload_client.post(
        route + "/resume", json={"reason": "cleared"}, headers=plain
    )
    assert resumed.status_code == 200, resumed.text
    # Resume revoked the scope, so each re-dispatched task is moved to blocked by the
    # lease boundary instead of sitting queued for ever.
    for _ in range(10):
        if not worker_runner.drain(alpha, 100):
            break
    assert queued_tasks(organizations, run) == []
    with as_member(organizations, "lead") as (connection, _):
        states = set(
            connection.execute(select(Task.state).where(Task.id.in_(waiting))).scalars()
        )
    assert states == {"blocked"}


def test_a_task_insert_racing_a_halt_is_refused(
    upload_client, organizations, artifact_store
):
    import threading

    from packages.database.cancellation import halt_run

    engagement, _ = checks_engagement(upload_client, organizations, "halt-race")
    run = new_run(organizations, engagement)
    outcome = {}
    halting = organizations.runtime.connect()
    try:
        with halting.begin():
            halting.execute(
                text("SELECT set_config('sentinel.org_id', :o, true)"),
                {"o": str(organizations.org)},
            )
            halting.execute(
                text("SELECT set_config('sentinel.user_id', :u, true)"),
                {"u": str(organizations.people["lead"])},
            )
            halt_run(
                halting,
                org_id=organizations.org,
                actor=organizations.people["lead"],
                run_id=run,
                reason="analyst cancelled",
            )

            def insert():
                try:
                    with organizations.runtime.connect() as other, other.begin():
                        other.execute(
                            text("SELECT set_config('sentinel.org_id', :o, true)"),
                            {"o": str(organizations.org)},
                        )
                        other.execute(
                            text("SELECT set_config('sentinel.user_id', :u, true)"),
                            {"u": str(organizations.people["lead"])},
                        )
                        other.execute(text("SET LOCAL lock_timeout = '20s'"))
                        propose(other, organizations, engagement, run, {"race": 1})
                    outcome["result"] = "inserted"
                except DBAPIError as error:
                    outcome["result"] = str(error.orig)

            racer = threading.Thread(target=insert)
            racer.start()
            racer.join(1.0)
            assert racer.is_alive()  # waiting on the halt's run lock
        racer.join(30)
    finally:
        halting.close()
    assert "run_not_open" in outcome["result"]
    with organizations.admin.begin() as connection:
        assert connection.scalar(select(func.count()).where(Task.run_id == run)) == 0


# --- Review 5 fixes ----------------------------------------------------------------


def test_budget_reservations_go_through_the_database_and_never_settle_late(
    organizations,
):
    set_budget(organizations, Decimal("1.00"))
    late = reserve_as_lead(organizations, "1.00", lifetime=timedelta(seconds=1))
    time.sleep(1.5)
    # The expired reservation no longer counts, so a new one fits...
    fresh = reserve_as_lead(organizations, "1.00")
    with as_member(organizations, "lead") as (connection, _):
        # ...and the late one can only be released, never committed.
        with pytest.raises(BudgetRefused, match="reservation_expired"):
            settle(connection, reservation_id=late, actual_inr=Decimal("1.00"))
        settle(connection, reservation_id=late, actual_inr=None)
        settle(connection, reservation_id=fresh, actual_inr=Decimal("1.00"))
        state = budget_state(connection, organizations.org)
    assert state.committed_inr == Decimal("1.00") and state.available_inr == 0
    # The API role cannot write a reservation row past the limit itself.
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(ProgrammingError), connection.begin_nested():
            connection.execute(
                insert(BudgetReservation).values(
                    id=uuid4(),
                    org_id=organizations.org,
                    amount_inr=Decimal("500.00"),
                    purpose="model:triage",
                    created_by=organizations.people["lead"],
                    expires_at=func.now() + timedelta(minutes=5),
                )
            )
        with pytest.raises(BudgetRefused, match="budget_exhausted"):
            reserve(
                connection,
                org_id=organizations.org,
                actor=organizations.people["lead"],
                amount_inr=Decimal("0.01"),
                purpose="model:triage",
            )


# --- M6-03 run state, tasks and controls -------------------------------------------


def test_run_state_and_controls_are_server_authoritative(
    upload_client, organizations, artifact_store
):
    engagement, plain = checks_engagement(upload_client, organizations, "m6-03")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    coordinate_run(organizations, engagement, run)

    listed = upload_client.get(f"/v1/engagements/{engagement}/runs", headers=plain)
    assert listed.status_code == 200, listed.text
    (item,) = [r for r in listed.json() if r["id"] == str(run)]
    assert item["state"] == "running" and sum(item["tasks"].values()) >= 3

    route = f"/v1/runs/{run}"
    detail = upload_client.get(route, headers=plain).json()
    assert detail["blocked"] == [] and detail["tasks"] == item["tasks"]
    tasks = upload_client.get(route + "/tasks", headers=plain)
    assert tasks.status_code == 200
    assert len(tasks.json()) == sum(item["tasks"].values())
    assert all("input" not in task for task in tasks.json())
    assert "192.0.2" not in tasks.text  # Task inputs are never returned.

    def act(action, version, headers=plain, reason="analyst decision"):
        return upload_client.post(
            f"{route}/{action}",
            json={"reason": reason, "expected_version": version},
            headers=headers,
        )

    # A stale view is refused, audited, and changes nothing.
    stale = act("pause", detail["version"] - 1)
    assert stale.status_code == 409
    assert stale.json()["detail"] == "stale_run_version"
    assert stale.json()["run"]["state"] == "running"
    no_csrf = {k: v for k, v in plain.items() if k != "X-CSRF-Token"}
    assert act("pause", detail["version"], headers=no_csrf).status_code == 403
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        assert upload_client.get(route, headers=reviewer).status_code == 403
        assert act("pause", detail["version"], headers=reviewer).status_code == 403
    other_org = {**plain, "X-Organization-ID": str(organizations.unrelated)}
    assert upload_client.get(route, headers=other_org).status_code == 404
    assert (
        upload_client.get(
            f"/v1/engagements/{engagement}/runs", headers=other_org
        ).status_code
        == 404
    )
    assert upload_client.get(f"/v1/runs/{uuid4()}", headers=plain).status_code == 404

    paused = act("pause", detail["version"])
    assert paused.status_code == 200, paused.text
    assert paused.json()["state"] == "paused"
    assert paused.json()["blocked"] == ["run_paused"]
    resumed = act("resume", paused.json()["version"])
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["state"] == "running" and resumed.json()["blocked"] == []

    # An engagement stop shows as the reason; resume is refused and the run stays.
    paused = act("pause", resumed.json()["version"]).json()
    stop = upload_client.post(
        f"/v1/engagements/{engagement}/stop",
        json={"reason": "client asked"},
        headers=plain,
    )
    assert stop.status_code == 200, stop.text
    shown = upload_client.get(route, headers=plain).json()
    assert shown["blocked"] == ["run_paused", "engagement_stopped"]
    refused = act("resume", paused["version"])
    assert refused.status_code == 409
    assert refused.json()["detail"] == "scope_denied"
    assert refused.json()["run"]["state"] == "paused"

    cancelled = act("cancel", paused["version"], reason="engagement stopped")
    assert cancelled.status_code == 200, cancelled.text
    body = cancelled.json()
    assert body["state"] == "cancelled" and "run_cancelled" in body["blocked"]
    live = {"proposed", "awaiting_approval", "blocked", "queued", "running"}
    assert not live & set(body["tasks"])
    again = act("cancel", body["version"])
    assert again.status_code == 409
    assert again.json()["detail"] == "invalid_run_transition"

    with organizations.admin.begin() as connection:
        denied = connection.execute(
            text(
                "SELECT action, reason FROM sentinel.audit_events "
                "WHERE object_id = :run AND outcome = 'denied' ORDER BY sequence"
            ),
            {"run": str(run)},
        ).all()
    assert [tuple(row) for row in denied] == [
        ("run.pause_denied", "stale_run_version"),
        ("run.resume_denied", "scope_denied"),
        ("run.cancel_denied", "invalid_run_transition"),
    ]


# --- M6-04 approval inbox ----------------------------------------------------------


def test_approval_inbox_shows_the_exact_scope_input_and_expiry(client, organizations):
    engagement, _, _ = approved_scope(client, organizations, "inbox")
    lasting = request_export(organizations, engagement, "inbox-1")
    brief = request_export(
        organizations, engagement, "inbox-2", lifetime=timedelta(seconds=1)
    )
    time.sleep(1.2)

    reviewer = draft_session(client, organizations, "reviewer")
    listed = client.get("/v1/approvals", headers=reviewer)
    assert listed.status_code == 200, listed.text
    items = {item["id"]: item for item in listed.json()}
    assert set(items) >= {str(lasting.id), str(brief.id)}
    first = items[str(lasting.id)]
    assert first["engagement_name"] == "Synthetic inbox"
    assert first["input_summary"] == "Export synthetic report snapshot 1"
    assert first["input_hash"] == lasting.input_hash
    assert first["scope"]["revision"] == 1 and first["scope"]["status"] == "approved"
    assert first["scope"]["targets"] == ["192.0.2.1"]
    assert first["scope"]["authorization_reference"] == "SYNTHETIC-FIXTURE-ONLY"
    assert first["expired"] is False and items[str(brief.id)]["expired"] is True
    # Pending first, soonest expiry first.
    order = [item["id"] for item in listed.json()]
    # Decidable requests come before expired ones, which can no longer be decided.
    assert order.index(str(lasting.id)) < order.index(str(brief.id))

    route = f"/v1/approvals/{lasting.id}/decision"
    rejected = client.post(
        route,
        json={"decision": "reject", "reason": "Destination not in the contract"},
        headers=reviewer,
    )
    assert rejected.status_code == 200, rejected.text
    shown = client.get(f"/v1/approvals/{lasting.id}", headers=reviewer).json()
    assert shown["status"] == "rejected"
    assert shown["reason"] == "Destination not in the contract"
    pending = client.get(
        "/v1/approvals", params={"status": "pending"}, headers=reviewer
    ).json()
    assert str(lasting.id) not in {item["id"] for item in pending}
    expired = client.post(
        f"/v1/approvals/{brief.id}/decision",
        json={"decision": "grant", "reason": "late"},
        headers=reviewer,
    )
    assert expired.status_code == 409 and "expired" in expired.text

    other_org = {**reviewer, "X-Organization-ID": str(organizations.unrelated)}
    assert client.get("/v1/approvals", headers=other_org).status_code == 404
    assert client.get(f"/v1/approvals/{uuid4()}", headers=reviewer).status_code == 404
    lead_headers = draft_session(client, organizations, "lead")
    assert client.get("/v1/approvals", headers=lead_headers).status_code == 403

    # No tenant read is widened: the reviewer still sees no engagement or scope row,
    # so no policy that means "you lead this engagement" starts to pass for them.
    with as_member(organizations, "reviewer") as (connection, _):
        assert connection.scalar(select(func.count()).select_from(Engagement)) == 0
        assert connection.scalar(select(func.count()).select_from(ScopeRevision)) == 0
        # The context function answers only for approvals the caller may read.
        foreign = connection.execute(
            text("SELECT count(*) FROM sentinel.approval_context(:id)"),
            {"id": str(lasting.id)},
        ).scalar_one()
        assert foreign == 1
    with as_member(organizations, "analyst") as (connection, _):
        assert (
            connection.execute(
                text("SELECT count(*) FROM sentinel.approval_context(:id)"),
                {"id": str(lasting.id)},
            ).scalar_one()
            == 0
        )
    with tenant_transaction(
        organizations.runtime, organizations.foreign, organizations.unrelated
    ) as (connection, _):
        assert (
            connection.execute(
                text("SELECT count(*) FROM sentinel.approval_context(:id)"),
                {"id": str(lasting.id)},
            ).scalar_one()
            == 0
        )
    # The function's own organization check, not only the membership join: the
    # reviewer gets nothing without the approval's organization set as context.
    reviewer_id = str(organizations.people["reviewer"])
    for org_setting in (None, "", str(organizations.unrelated)):
        with organizations.runtime.begin() as connection:
            connection.execute(
                text("SELECT set_config('sentinel.user_id', :user, true)"),
                {"user": reviewer_id},
            )
            if org_setting is not None:
                connection.execute(
                    text("SELECT set_config('sentinel.org_id', :org, true)"),
                    {"org": org_setting},
                )
            assert (
                connection.execute(
                    text("SELECT count(*) FROM sentinel.approval_context(:id)"),
                    {"id": str(lasting.id)},
                ).scalar_one()
                == 0
            ), org_setting


def test_run_control_checks_the_version_under_the_row_lock(
    upload_client, organizations, artifact_store
):
    """A change committed while the request waits must still make its view stale."""
    from packages.database.run_control import pause_run

    engagement, plain = checks_engagement(upload_client, organizations, "run-race")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    coordinate_run(organizations, engagement, run)
    route = f"/v1/runs/{run}"
    seen = upload_client.get(route, headers=plain).json()
    assert seen["state"] == "running"
    holding, release, result = threading.Event(), threading.Event(), {}

    def other_lead():
        with as_member(organizations, "lead") as (connection, _):
            pause_run(
                connection,
                org_id=organizations.org,
                actor=organizations.people["lead"],
                run_id=run,
                reason="paused by another lead",
            )
            holding.set()
            release.wait(10)

    def stale_cancel():
        result["response"] = upload_client.post(
            f"{route}/cancel",
            json={"reason": "stale view", "expected_version": seen["version"]},
            headers=plain,
        )

    first = threading.Thread(target=other_lead)
    first.start()
    assert holding.wait(10)
    second = threading.Thread(target=stale_cancel)
    second.start()
    time.sleep(1.5)  # The request is now waiting on the other lead's row lock.
    release.set()
    first.join(15)
    second.join(15)
    response = result["response"]
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "stale_run_version"
    assert response.json()["run"]["state"] == "paused"


def test_run_blocked_reasons_match_what_resume_refuses(
    upload_client, organizations, artifact_store
):
    """A live task bound to another revision, or an unbound run, is reported."""
    engagement, plain = checks_engagement(upload_client, organizations, "run-bound")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    run = new_run(organizations, engagement)
    coordinate_run(organizations, engagement, run)
    route = f"/v1/runs/{run}"
    assert upload_client.get(route, headers=plain).json()["blocked"] == []
    with organizations.admin.begin() as connection:
        bound = connection.scalar(select(Run.scope_revision).where(Run.id == run))
        task = connection.scalar(
            select(Task.id).where(Task.run_id == run).order_by(Task.id).limit(1)
        )
        connection.execute(text("ALTER TABLE sentinel.tasks DISABLE TRIGGER USER"))
        connection.execute(
            update(Task)
            .where(Task.id == task)
            .values(state="queued", scope_revision=bound + 1)
        )
        connection.execute(text("ALTER TABLE sentinel.tasks ENABLE TRIGGER USER"))
    assert upload_client.get(route, headers=plain).json()["blocked"] == [
        "scope_changed"
    ]
    with organizations.admin.begin() as connection:
        connection.execute(text("ALTER TABLE sentinel.runs DISABLE TRIGGER USER"))
        connection.execute(update(Run).where(Run.id == run).values(scope_revision=None))
        connection.execute(text("ALTER TABLE sentinel.runs ENABLE TRIGGER USER"))
    assert upload_client.get(route, headers=plain).json()["blocked"] == [
        "scope_unbound"
    ]


def test_approval_inbox_puts_decidable_requests_before_expired_ones(
    client, organizations
):
    """Expired requests stay "pending"; they must not push live ones off the page."""
    engagement, _, _ = approved_scope(client, organizations, "inbox-order")
    expired = [
        request_export(
            organizations, engagement, f"inbox-old-{n}", lifetime=timedelta(seconds=1)
        )
        for n in range(3)
    ]
    time.sleep(1.5)
    later = request_export(organizations, engagement, "inbox-later")
    sooner = request_export(
        organizations, engagement, "inbox-sooner", lifetime=timedelta(minutes=5)
    )
    reviewer = draft_session(client, organizations, "reviewer")
    route = f"/v1/approvals?engagement_id={engagement}"
    first = client.get(route + "&limit=2", headers=reviewer).json()
    assert [item["id"] for item in first] == [str(sooner.id), str(later.id)]
    assert not any(item["expired"] for item in first)
    rest = client.get(route + "&limit=10&offset=2", headers=reviewer).json()
    assert {item["id"] for item in rest} == {str(a.id) for a in expired}
    assert all(item["expired"] for item in rest)
    for bad in ("limit=0", "limit=201", "offset=-1"):
        assert client.get(f"{route}&{bad}", headers=reviewer).status_code == 422


# --- M6-05 evidence library -----------------------------------------------------


def test_evidence_library_lists_originals_with_redaction_status_only(
    upload_client, organizations, artifact_store, monkeypatch
):
    from packages.database.redactions import list_evidence
    from tests.test_redaction import GITHUB

    engagement, _, headers = approved_scope(upload_client, organizations, "library")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    route = f"/v1/engagements/{engagement}/artifacts"
    secret = upload_client.post(
        f"/v1/engagements/{engagement}/notes",
        json={"title": "tokens", "text": f"token: {GITHUB}\nseen on 192.0.2.10"},
        headers=plain,
    ).json()
    plainnote = upload_client.post(
        f"/v1/engagements/{engagement}/notes",
        json={"text": "Gateway banner only"},
        headers=plain,
    ).json()

    listed = upload_client.get(route, headers=plain)
    assert listed.status_code == 200, listed.text
    assert listed.headers["cache-control"] == "no-store"
    items = listed.json()
    assert {item["id"] for item in items} == {secret["id"], plainnote["id"]}
    assert all(item["redaction"] is None for item in items)
    assert "object_key" not in listed.text and GITHUB not in listed.text

    redacted = upload_client.post(
        f"/v1/artifacts/{secret['id']}/redactions", headers=plain
    ).json()
    items = {
        item["id"]: item for item in upload_client.get(route, headers=plain).json()
    }
    # The redacted copy is an artifact too, but the library lists originals only.
    assert set(items) == {secret["id"], plainnote["id"]}
    assert items[secret["id"]]["redaction"] == {
        "redacted_id": redacted["derived_id"],
        "masked": 1,
        "flagged": 0,
        "ambiguous": False,
    }
    assert items[plainnote["id"]]["redaction"] is None
    assert GITHUB not in upload_client.get(route, headers=plain).text

    # Paging and bounds.
    first = upload_client.get(route + "?limit=1", headers=plain).json()
    second = upload_client.get(route + "?limit=1&offset=1", headers=plain).json()
    assert len(first) == 1 and len(second) == 1 and first[0]["id"] != second[0]["id"]
    for bad in ("limit=0", "limit=201", "offset=-1"):
        assert upload_client.get(f"{route}?{bad}", headers=plain).status_code == 422

    # A redaction by an older redactor is not the current copy, as for the preview.
    monkeypatch.setattr("packages.database.redactions.VERSION", "older")
    stale = upload_client.get(route, headers=plain).json()
    assert all(item["redaction"] is None for item in stale)
    monkeypatch.undo()

    # Reviewers read the library; analysts and other tenants do not.
    with other_session(upload_client, organizations, "reviewer") as reviewer:
        seen = upload_client.get(route, headers=reviewer)
        assert seen.status_code == 200 and len(seen.json()) == 2
    with other_session(upload_client, organizations, "analyst") as analyst:
        assert upload_client.get(route, headers=analyst).status_code == 403
    other_org = {**plain, "X-Organization-ID": str(organizations.unrelated)}
    assert upload_client.get(route, headers=other_org).status_code in (403, 404)
    # Q-04: an unknown or foreign engagement is refused, not answered with [].
    assert (
        upload_client.get(
            f"/v1/engagements/{uuid4()}/artifacts", headers=plain
        ).status_code
        == 404
    )
    with tenant_transaction(
        organizations.runtime, organizations.foreign, organizations.unrelated
    ) as (connection, _):
        assert list_evidence(connection, engagement, limit=10, offset=0) == []


def test_r_m7_provisioning_is_idempotent_and_reports_role_changes(organizations):
    from apps.api.admin import provision

    issuer = "https://id.provision.example/"
    name = f"Provisioned {uuid4()}"
    member = {"issuer": issuer, "subject": str(uuid4()), "name": "P Lead"}
    first = provision({"organization": name, "members": [{**member, "role": "lead"}]})
    assert first == {
        "organizations": 1,
        "users": 1,
        "memberships": 1,
        "roles_changed": 0,
    }
    same = provision({"organization": name, "members": [{**member, "role": "lead"}]})
    assert same == {
        "organizations": 0,
        "users": 0,
        "memberships": 0,
        "roles_changed": 0,
    }
    changed = provision(
        {"organization": name, "members": [{**member, "role": "reviewer"}]}
    )
    assert changed["roles_changed"] == 1 and changed["memberships"] == 0


def test_m7_08_monitor_reads_every_metric_and_alerts_on_a_stuck_job(
    organizations, workers
):
    from packages.observability import monitor

    engagement = plain_engagement(organizations, "monitor-stuck")
    lead, org = organizations.people["lead"], organizations.org
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection, org_id=org, engagement_id=engagement, actor=lead, purpose="m"
        )
        task, _ = queued_task(connection, organizations, engagement, run, "stuck")
    with organizations.admin.connect() as connection:
        before = monitor.database_metrics(connection)
    assert set(monitor.DATABASE_METRICS) <= set(before)
    assert before["audit_chains_broken"] == 0
    with workers["alpha"].begin() as connection:
        lease = leases.acquire(connection, task, ttl=60)
    # The worker dies: its lease passes its expiry without a heartbeat or release.
    # Simulated by moving the expiry back, bypassing triggers (superuser, test only).
    with organizations.admin.begin() as connection:
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(
            text(
                "UPDATE sentinel.task_leases SET expires_at = now() - interval '1 min'"
                " WHERE id = :id"
            ),
            {"id": lease},
        )
    with organizations.admin.connect() as connection:
        report = monitor.run_check(connection, [], None)
    assert (
        report.metrics["leases_expired_unreleased"]
        == before["leases_expired_unreleased"] + 1
    )
    assert ("stuck_jobs", "critical") in {(a.name, a.severity) for a in report.alerts}
    assert report.exit_code == 2
    # Recovery clears it: the expired lease is reclaimed and the alert stops.
    with workers["beta"].begin() as connection:
        leases.recover_expired(connection)
    with organizations.admin.connect() as connection:
        after = monitor.database_metrics(connection)
    assert after["leases_expired_unreleased"] == 0


# --- M7-09 retention, legal holds and two-person deletion ----------------------


def engagement_rows(organizations, engagement):
    """Rows in every engagement-scoped table, counted as the superuser."""
    with organizations.admin.connect() as connection:
        tables = (
            connection.execute(
                text("""
                SELECT c.relname FROM pg_class c
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'sentinel' AND c.relkind = 'r'
                  AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid
                              AND a.attname = 'engagement_id' AND NOT a.attisdropped)
            """)
            )
            .scalars()
            .all()
        )
        counts = {
            table: connection.execute(
                text(f"SELECT count(*) FROM sentinel.{table} WHERE engagement_id = :e"),
                {"e": engagement},
            ).scalar_one()
            for table in tables
        }
        counts["engagements"] = connection.execute(
            text("SELECT count(*) FROM sentinel.engagements WHERE id = :e"),
            {"e": engagement},
        ).scalar_one()
    return {table: n for table, n in counts.items() if n}


UNFORCED = """
    SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'sentinel' AND c.relkind = 'r'
      AND c.relrowsecurity AND NOT c.relforcerowsecurity ORDER BY 1
"""


def test_m7_09_two_person_deletion_purges_every_row_and_file_and_keeps_a_tombstone(
    upload_client, organizations, artifact_store
):
    from packages.database import retention

    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "purge-me"
    )
    made = client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    )
    assert made.status_code == 201, made.text
    clean_snapshot(organizations, engagement, 2, "Legacy TLS")
    # Checks across several assets (unique per asset and service) and a run with
    # tasks: the shapes a real engagement has, which a purge must still remove.
    synced = client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    assert synced.status_code == 200, synced.text
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=organizations.people["lead"],
            purpose="purge",
        )
        queued_task(connection, organizations, engagement, run, "purge-a")
        queued_task(connection, organizations, engagement, run, "purge-b")
    # A second engagement must not lose a single row.
    other, other_plain, *_ = finding_setup(client, organizations, "keep-me")
    plain = other_plain  # The same lead, in the newer session it just signed in.
    other_before = engagement_rows(organizations, other)
    before = engagement_rows(organizations, engagement)
    assert {
        "artifacts",
        "observations",
        "findings",
        "report_snapshots",
        "runs",
        "tasks",
    } <= set(before)
    with organizations.admin.connect() as connection:
        checked_assets = connection.execute(
            text(
                "SELECT count(DISTINCT asset_id) FROM sentinel.methodology_checks "
                "WHERE engagement_id = :e"
            ),
            {"e": engagement},
        ).scalar_one()
    assert checked_assets >= 2
    with organizations.admin.connect() as connection:
        keys = (
            connection.execute(
                select(Artifact.object_key).where(Artifact.engagement_id == engagement)
            )
            .scalars()
            .all()
        )
    assert keys and all(artifact_store._path(k).exists() for k in keys)
    with organizations.admin.connect() as connection:
        unforced_before = connection.execute(text(UNFORCED)).scalars().all()

    reason = {"reason": "Contract retention period ended"}
    # Only a closed engagement can be deleted.
    early = client.post(
        f"/v1/engagements/{engagement}/deletion-requests", json=reason, headers=plain
    )
    assert early.status_code == 409, early.text
    assert early.json()["detail"]["code"] == "engagement_not_closed"
    closed = client.post(
        f"/v1/engagements/{engagement}/close", json=reason, headers=plain
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed" and closed.json()["closed_at"]
    # Closed is terminal: no more evidence.
    assert (
        client.post(
            f"/v1/engagements/{engagement}/stop", json=reason, headers=plain
        ).status_code
        == 409
    )
    requested = client.post(
        f"/v1/engagements/{engagement}/deletion-requests", json=reason, headers=plain
    )
    assert requested.status_code == 201, requested.text
    request_id = requested.json()["id"]
    # Another lead of the same organization cannot ask to delete it.
    with organizations.admin.begin() as connection:
        second = connection.scalar(
            insert(User)
            .values(
                oidc_issuer=ISSUER, oidc_subject=f"lead-{uuid4()}", display_name="L2"
            )
            .returning(User.id)
        )
        connection.execute(
            insert(Membership).values(
                org_id=organizations.org, user_id=second, role=MembershipRole.LEAD
            )
        )
    with organizations.runtime.begin() as connection:
        connection.execute(
            text(
                "SELECT set_config('sentinel.user_id', :u, true), "
                "set_config('sentinel.org_id', :o, true)"
            ),
            {"u": str(second), "o": str(organizations.org)},
        )
        with pytest.raises(DBAPIError, match="engagement_not_found"):
            connection.execute(
                text("SELECT sentinel.request_deletion(:e, 'not mine')"),
                {"e": engagement},
            )
    again = client.post(
        f"/v1/engagements/{engagement}/deletion-requests", json=reason, headers=plain
    )
    assert again.json()["detail"]["code"] == "deletion_already_requested"
    # The lead cannot approve their own request; reviewers and analysts cannot either.
    decision = {"decision": "approve", "reason": "Confirmed with the client"}
    route = f"/v1/deletion-requests/{request_id}/decision"
    assert client.post(route, json=decision, headers=plain).status_code == 403
    for role in ("reviewer", "analyst"):
        with other_session(client, organizations, role) as someone:
            assert client.post(route, json=decision, headers=someone).status_code == 403

    with other_session(client, organizations, "owner") as owner:
        # The owner sees the request, not the engagement.
        listed = client.get("/v1/deletion-requests", headers=owner).json()
        assert request_id in {r["id"] for r in listed}
        assert client.get(
            f"/v1/engagements/{engagement}", headers=owner
        ).status_code in (
            403,
            404,
        )
        # A legal hold blocks approval.
        hold = client.post(
            "/v1/legal-holds",
            json={"engagement_id": str(engagement), "reason": "Litigation notice"},
            headers=owner,
        )
        assert hold.status_code == 201, hold.text
        held = client.post(route, json=decision, headers=owner)
        assert held.json()["detail"]["code"] == "legal_hold_active"
        released = client.post(
            f"/v1/legal-holds/{hold.json()['id']}/release",
            json={"reason": "Matter settled"},
            headers=owner,
        )
        assert released.status_code == 200 and released.json()["released_at"]
        approved = client.post(route, json=decision, headers=owner)
        assert approved.status_code == 200, approved.text
        assert approved.json()["decision"] == "approved"

    # The runtime login cannot purge, whatever it is.
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(DBAPIError), connection.begin_nested():
            connection.execute(
                text("SELECT sentinel.purge_engagement(:r, interval '0')"),
                {"r": request_id},
            )
    # Cooling off: a request approved moments ago is not purged.
    outcomes, _ = retention.purge_all(
        organizations.admin, artifact_store, timedelta(hours=24)
    )
    assert [(str(o.request_id), o.purged) for o in outcomes] == [(request_id, False)]
    assert "deletion_cooling_off" in outcomes[0].detail
    waiting = engagement_rows(organizations, engagement)
    assert waiting == {**before, "deletion_requests": 1, "legal_holds": 1}, waiting

    # The database itself refuses a cooling-off shorter than an hour.
    outcomes, _ = retention.purge_all(organizations.admin, artifact_store, timedelta(0))
    assert "cooling_off_too_short" in outcomes[0].detail
    # Test only: the approval was two hours ago.
    with organizations.admin.begin() as connection:
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(
            text(
                "UPDATE sentinel.deletion_requests "
                "SET decided_at = now() - interval '2 hours' WHERE id = :r"
            ),
            {"r": request_id},
        )
    # A hold placed after approval still stops the purge.
    with other_session(client, organizations, "owner") as owner:
        late = client.post(
            "/v1/legal-holds",
            json={"engagement_id": str(engagement), "reason": "Late notice"},
            headers=owner,
        )
        assert late.status_code == 201, late.text
        outcomes, _ = retention.purge_all(
            organizations.admin, artifact_store, timedelta(hours=1)
        )
        assert "legal_hold_active" in outcomes[0].detail
        assert engagement_rows(organizations, engagement).get("artifacts")
        client.post(
            f"/v1/legal-holds/{late.json()['id']}/release",
            json={"reason": "Withdrawn"},
            headers=owner,
        )
    outcomes, removed = retention.purge_all(
        organizations.admin, artifact_store, timedelta(hours=1)
    )
    assert [(str(o.request_id), o.purged) for o in outcomes] == [(request_id, True)], (
        outcomes
    )
    assert removed == len(keys)
    # Only the request (with its tombstone) outlives the engagement.
    assert engagement_rows(organizations, engagement) == {"deletion_requests": 1}
    assert not any(artifact_store._path(k).exists() for k in keys)
    assert engagement_rows(organizations, other) == other_before
    with organizations.admin.connect() as connection:
        request = connection.execute(
            select(DeletionRequest).where(DeletionRequest.id == request_id)
        ).one()
        # Guards and forced row security are back on.
        restored = connection.execute(
            text("""
                SELECT count(*) FILTER (WHERE NOT t.tgenabled = 'O')
                FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'sentinel' AND NOT t.tgisinternal
            """)
        ).scalar_one()
        unforced = connection.execute(text(UNFORCED)).scalars().all()
        chain = verify_chain(connection, organizations.org)
    assert restored == 0 and unforced == unforced_before
    assert chain.intact
    tombstone = request.tombstone
    assert tombstone["objects"] == len(keys)
    assert tombstone["rows_deleted"]["observations"] == before["observations"]
    assert "name" not in json.dumps(tombstone).lower()
    actions = [e["action"] for e in audit_page(client, organizations)]
    for action in (
        "engagement.closed",
        "engagement.deletion_requested",
        "engagement.legal_hold_placed",
        "engagement.legal_hold_released",
        "engagement.deletion_approved",
        "engagement.purged",
    ):
        assert action in actions, action
    # Executed requests are final.
    rerun, _ = retention.purge_all(
        organizations.admin, artifact_store, timedelta(hours=1)
    )
    assert rerun == []


def test_m7_09_retention_policy_is_owner_only_and_reported_by_the_monitor(
    client, organizations
):
    from packages.observability import monitor

    lead = draft_session(client, organizations, "lead")
    days = {"retention_days": 30}
    assert (
        client.put("/v1/organizations/retention", json=days, headers=lead).status_code
        == 403
    )
    with other_session(client, organizations, "owner") as owner:
        set_ = client.put("/v1/organizations/retention", json=days, headers=owner)
        assert set_.status_code == 200 and set_.json() == days
        bad = client.put(
            "/v1/organizations/retention", json={"retention_days": 0}, headers=owner
        )
        assert bad.status_code == 422
    engagement = plain_engagement(organizations, "retention-due")
    with organizations.admin.begin() as connection:
        connection.execute(
            text("SET LOCAL session_replication_role = replica")
        )  # Test only: an engagement closed 40 days ago.
        connection.execute(
            text(
                "UPDATE sentinel.engagements SET status = 'closed', "
                "closed_at = now() - interval '40 days' "
                "WHERE id = :e"
            ),
            {"e": engagement},
        )
    with organizations.admin.connect() as connection:
        metrics = monitor.database_metrics(connection)
    assert metrics["engagements_past_retention"] >= 1
    assert "retention_due" in {
        a.name for a in monitor.evaluate(metrics, monitor.Thresholds())
    }
    with other_session(client, organizations, "owner") as owner:
        cleared = client.put(
            "/v1/organizations/retention", json={"retention_days": None}, headers=owner
        )
        assert cleared.json() == {"retention_days": None}


# --- H-02 outbox reconciliation ---------------------------------------------------


def test_h02_lost_dispatch_is_reoffered_but_live_or_recent_work_is_not(
    organizations, workers
):
    from packages.database.outbox import claim_jobs

    engagement = plain_engagement(organizations, "h02-lost")
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=organizations.people["lead"],
            purpose="h02",
        )
        task, _ = queued_task(connection, organizations, engagement, run, "h02")
    alpha = workers["alpha"]

    def claimed():
        with alpha.begin() as connection:
            return [i.task_id for i in claim_jobs(connection, 100) if i.task_id == task]

    def age_dispatch():
        # Test only: the dispatch happened ten minutes ago.
        with organizations.admin.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(
                text(
                    "UPDATE sentinel.job_outbox SET dispatched_at = "
                    "now() - interval '10 minutes' WHERE task_id = :t"
                ),
                {"t": task},
            )

    def reconcile(seconds=300):
        with alpha.begin() as connection:
            return leases.reconcile_outbox(connection, seconds)

    # A dispatcher claims the job and dies before any worker leases it.
    assert claimed() == [task]
    assert claimed() == []  # Nothing would ever offer it again...
    assert reconcile() == 0  # ...and a recent dispatch is left alone.
    age_dispatch()
    assert reconcile() == 1
    assert claimed() == [task]  # Re-offered once, exactly.
    assert claimed() == []

    # A worker that holds a live lease is slow, not lost: never re-offered.
    with alpha.begin() as connection:
        lease = leases.acquire(connection, task, ttl=60)
    assert lease is not None
    age_dispatch()
    assert reconcile() == 0
    with alpha.begin() as connection:
        leases.finish(connection, lease, "failed_final", "done")
    age_dispatch()
    assert reconcile() == 0  # No longer queued.

    # The window has a floor, and only registered workers may reconcile.
    with pytest.raises(DBAPIError, match="reconcile_window_too_short"):
        reconcile(10)
    with pytest.raises(DBAPIError, match="unregistered_worker"):
        with workers["unregistered"].begin() as connection:
            leases.reconcile_outbox(connection)
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(DBAPIError), connection.begin_nested():
            leases.reconcile_outbox(connection)


def test_h02_worker_maintenance_recovers_expired_leases_and_lost_dispatch(
    organizations, workers
):
    from packages.database.outbox import claim_jobs
    from packages.worker.runner import maintain

    engagement = plain_engagement(organizations, "h02-maintain")
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=organizations.people["lead"],
            purpose="h02m",
        )
        task, _ = queued_task(connection, organizations, engagement, run, "h02m")
    with workers["alpha"].begin() as connection:
        assert [i.task_id for i in claim_jobs(connection, 100)].count(task) == 1
    with organizations.admin.begin() as connection:
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(
            text(
                "UPDATE sentinel.job_outbox SET dispatched_at = "
                "now() - interval '10 minutes' WHERE task_id = :t"
            ),
            {"t": task},
        )
    expired, reoffered = maintain(workers["beta"])
    assert reoffered >= 1 and expired >= 0


# --- H-04 loop detection ----------------------------------------------------------


def test_h04_a_step_that_changes_nothing_stops_the_run_for_review(
    upload_client, organizations, artifact_store, monkeypatch
):
    """Admission that makes no progress (here: a policy check that leaves every task
    proposed) used to repeat until the step limit; now the second identical step
    stops the run with an audited reason a person can act on."""
    engagement, plain = checks_engagement(upload_client, organizations, "h04-loop")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    monkeypatch.setattr("packages.agent.coordinator.BATCH", 1)
    monkeypatch.setattr(coordinator_module, "check_task_policy", lambda *a, **k: None)
    run = new_run(organizations, engagement)
    stopped = coordinate_run(organizations, engagement, run)
    assert stopped["stop_reason"] == "repeated_state", stopped
    assert stopped["steps"] < coordinator_module.MAX_STEPS
    assert stopped["pending"] == len(stopped["task_ids"]) >= 2
    reasons = [
        e["reason"]
        for e in audit_page(upload_client, organizations)
        if e["action"] == "run.limit_reached"
    ]
    assert "repeated_state" in reasons
    # Resuming the same run does not spin either: it stops again at once.
    again = coordinate_run(organizations, engagement, run)
    assert again["stop_reason"] == "repeated_state"


def test_h02_each_reconcile_guard_holds_on_its_own(organizations, workers):
    """Review H-02: the queued-state and live-lease guards each cover the other in
    normal flows. Force the states apart (superuser, test only) so each is shown to
    hold by itself."""
    from packages.database.outbox import claim_jobs

    engagement = plain_engagement(organizations, "h02-guards")
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=organizations.people["lead"],
            purpose="h02g",
        )
        task, _ = queued_task(connection, organizations, engagement, run, "h02g")
    alpha = workers["alpha"]
    with alpha.begin() as connection:
        claim_jobs(connection, 100)
        lease = leases.acquire(connection, task, ttl=60)
    assert lease is not None

    def force(sql):
        with organizations.admin.begin() as connection:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(text(sql), {"t": task})

    def reconcile():
        with alpha.begin() as connection:
            return leases.reconcile_outbox(connection, 300)

    # Live lease, but the task looks queued at its current version: lease guard alone.
    force(
        "UPDATE sentinel.tasks SET state = 'queued', version = version - 1 "
        "WHERE id = :t"
    )
    force(
        "UPDATE sentinel.job_outbox SET dispatched_at = now() - interval '10 minutes' "
        "WHERE task_id = :t"
    )
    assert reconcile() == 0
    # No live lease, the intent current, but the task is not queued: state guard alone.
    force(
        "UPDATE sentinel.task_leases SET released_at = now(), outcome = 'expired' "
        "WHERE task_id = :t"
    )
    force("UPDATE sentinel.tasks SET state = 'blocked' WHERE id = :t")
    assert reconcile() == 0
    # Control: queued, current, no lease, old dispatch: re-offered.
    force("UPDATE sentinel.tasks SET state = 'queued' WHERE id = :t")
    assert reconcile() == 1


# --- H-05 stale approvals of queued work ----------------------------------------


def test_h05_a_queued_task_whose_approval_expired_is_not_leased(
    organizations, workers, report_needs_approval
):
    engagement = plain_engagement(organizations, "h05-approval")
    with as_member(organizations, "lead") as (connection, _):
        run = create_run(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=organizations.people["lead"],
            purpose="h05",
        )
        tasks = {
            key: propose(
                connection, organizations, engagement, run, {"k": key}, "draft_report"
            )
            for key in ("fresh", "stale")
        }
        for task in tasks.values():
            assert (
                policy(connection, organizations, task).state
                is TaskState.AWAITING_APPROVAL
            )
        approvals = {key: approval_of(connection, task) for key, task in tasks.items()}
    for approval in approvals.values():
        assert decide_as(organizations, "reviewer", approval, True) is not None
    with as_member(organizations, "lead") as (connection, _):
        for task in tasks.values():
            assert resume(connection, organizations, task).state is TaskState.QUEUED
    # The stale task's approval runs out while it waits in the queue (superuser,
    # test only: approvals are otherwise immutable).
    with organizations.admin.begin() as connection:
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(
            text(
                "UPDATE sentinel.approvals SET requested_at = now() - interval '3 hours',"
                " decided_at = now() - interval '2 hours',"
                " consumed_at = now() - interval '90 minutes',"
                " expires_at = now() - interval '1 minute' WHERE id = :a"
            ),
            {"a": approvals["stale"]},
        )
    alpha = workers["alpha"]
    with alpha.begin() as connection:
        assert leases.acquire(connection, tasks["stale"], ttl=60) is None
        fresh = leases.acquire(connection, tasks["fresh"], ttl=60)
    assert fresh is not None
    with organizations.admin.connect() as connection:
        state, reason = connection.execute(
            select(Task.state, Task.state_reason).where(Task.id == tasks["stale"])
        ).one()
    assert (state, reason) == ("blocked", "approval_expired_after_queue")
    with alpha.begin() as connection:
        leases.finish(connection, fresh, "failed_final", "done")


# --- H-07 disk pressure -----------------------------------------------------------


def test_h07_full_storage_refuses_new_evidence_and_imports_without_partial_state(
    upload_client, organizations, artifact_store, monkeypatch
):
    engagement, _, headers = approved_scope(upload_client, organizations, "h07-disk")
    queued = uploaded(
        upload_client, headers, engagement, NMAP_FIXTURE, "application/xml"
    )
    monkeypatch.setattr(artifact_store, "used_percent", lambda: 95.0)

    def artifact_count():
        with organizations.admin.connect() as connection:
            return connection.scalar(
                select(func.count()).where(Artifact.engagement_id == engagement)
            )

    before = artifact_count()
    refused = upload(upload_client, headers, engagement, b"<x/>", "application/xml")
    assert refused.status_code == 507, refused.text
    assert refused.json() == {
        "detail": "evidence storage is full",
        "code": "storage_full",
    }
    assert artifact_count() == before  # No record for evidence that was not stored.
    # An import is paused too, and its evidence stays quarantined for later.
    paused = run_import(upload_client, headers, queued, "nmap_xml")
    assert paused.status_code == 507
    assert (
        upload_client.get(f"/v1/artifacts/{queued}", headers=headers).json()["state"]
        == "quarantined"
    )
    # Space freed: both work again, with nothing left over from the refusals.
    monkeypatch.setattr(artifact_store, "used_percent", lambda: 50.0)
    assert run_import(upload_client, headers, queued, "nmap_xml").status_code == 200
    assert uploaded(upload_client, headers, engagement, NMAP_FIXTURE, "application/xml")


# --- H-09 evidence revocation -----------------------------------------------------


def test_h09_revoked_evidence_flags_findings_blocks_release_and_keeps_snapshots(
    upload_client, organizations, artifact_store
):
    client = upload_client
    engagement, plain, released_snapshot = review_path(client, organizations, "h09")
    with organizations.admin.connect() as connection:
        finding_id, artifact_id = connection.execute(
            select(EvidenceLink.finding_id, EvidenceLink.artifact_id)
            .join(Finding, Finding.id == EvidenceLink.finding_id)
            .where(Finding.engagement_id == engagement)
            .limit(1)
        ).one()
        release_id = connection.scalar(
            select(ReportRelease.id).where(
                ReportRelease.snapshot_id == UUID(released_snapshot["id"])
            )
        )
    preview_before = client.get(
        f"/v1/report-releases/{release_id}/export-preview", headers=plain
    ).json()
    assert preview_before["exportable"]
    reason = {"reason": "Client withdrew consent for this scan file"}
    route = f"/v1/artifacts/{artifact_id}/revocation"
    with other_session(client, organizations, "reviewer") as reviewer:
        assert client.post(route, json=reason, headers=reviewer).status_code == 403
    revoked = client.post(route, json=reason, headers=plain)
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["revoked"] >= 1
    again = client.post(route, json=reason, headers=plain)
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "artifact_already_revoked"

    # The finding is flagged, and says which evidence.
    detail = client.get(f"/v1/findings/{finding_id}", headers=plain).json()
    assert detail["evidence_revoked"] is True
    assert any(e["revoked"] for e in detail["evidence"])
    # A new snapshot that cites it cannot be released.
    snapshot = client.post(
        f"/v1/engagements/{engagement}/report-snapshots", headers=plain
    ).json()
    qa = client.get(f"/v1/report-snapshots/{snapshot['id']}/qa", headers=plain).json()
    assert not qa["passed"]
    assert "evidence_revoked" in {b["check"] for b in qa["blockers"]}
    with other_session(client, organizations, "reviewer") as reviewer:
        blocked = client.post(
            f"/v1/report-snapshots/{snapshot['id']}/releases",
            json={"reason": "Reviewed findings, evidence and checks"},
            headers=reviewer,
        )
        assert blocked.status_code == 409, blocked.text
        assert "evidence_revoked" in {
            b["check"] for b in blocked.json()["detail"]["blockers"]
        }
    # The released snapshot is frozen exactly as it was, but is no longer exportable.
    frozen = client.get(
        f"/v1/report-snapshots/{released_snapshot['id']}", headers=plain
    ).json()
    assert frozen["content_sha256"] == released_snapshot["content_sha256"]
    preview = client.get(
        f"/v1/report-releases/{release_id}/export-preview", headers=plain
    ).json()
    assert not preview["exportable"]
    assert any(
        "evidence_revoked" in problem
        for item in preview["findings"]
        for problem in item["problems"]
    )
    # Nothing new can cite it, whichever path tries: the API says why...
    current = client.get(f"/v1/findings/{finding_id}", headers=plain).json()
    cite = client.post(
        f"/v1/findings/{finding_id}/evidence",
        json={
            "artifact_id": str(artifact_id),
            "locator": "again",
            "relation": "supports",
            "revision": current["revision"],
        },
        headers=plain,
    )
    assert cite.status_code == 409, cite.text
    assert cite.json()["detail"]["code"] == "evidence_revoked"
    # ...and the database refuses a direct insert too.
    with as_member(organizations, "lead") as (connection, _):
        with (
            pytest.raises(DBAPIError, match="evidence_revoked"),
            connection.begin_nested(),
        ):
            connection.execute(
                insert(EvidenceLink).values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    finding_id=finding_id,
                    artifact_id=artifact_id,
                    locator="again",
                    relation="supports",
                    created_by=organizations.people["lead"],
                )
            )
    actions = [e["action"] for e in audit_page(client, organizations)]
    assert "artifact.revoked" in actions


EARLIER_443 = b"""<?xml version="1.0"?>
<nmaprun scanner="nmap" version="7.95" start="1767000000">
<host><status state="up"/><address addr="192.0.2.10" addrtype="ipv4"/>
<ports><port protocol="tcp" portid="443"><state state="open"/>
<service name="https" product="Example Gateway" version="0.9" method="probed" conf="10"/>
</port></ports></host>
</nmaprun>"""


def test_h09_revoked_content_is_not_served_and_leaves_the_inventory(
    upload_client, organizations, artifact_store
):
    """Review of H-09 (Major): after revocation, nothing serves the content, and what
    was imported from it no longer feeds the inventory."""
    client = upload_client
    engagement, plain, host_id, _, observation = finding_setup(
        client, organizations, "h09-inventory"
    )
    artifact = observation["artifact_id"]
    # An older, separate scan of the same HTTPS service: it must become current
    # again once the newer evidence is revoked.
    older = uploaded(client, plain, engagement, EARLIER_443, "application/xml")
    assert run_import(client, plain, older, "nmap_xml").status_code == 200
    csrf = {**plain}
    assert (
        client.post(f"/v1/artifacts/{artifact}/redactions", headers=csrf).status_code
        == 200
    )
    assert (
        client.get(f"/v1/artifacts/{artifact}/preview", headers=plain).status_code
        == 200
    )
    granted = client.post(f"/v1/artifacts/{artifact}/download-grants", headers=csrf)
    assert granted.status_code == 201, granted.text
    pending_download = granted.json()["url"]

    def seen(asset):
        detail = client.get(f"/v1/assets/{asset}", headers=plain).json()
        return {o["artifact_id"] for s in detail["services"] for o in s["observations"]}

    assert artifact in seen(host_id)
    revoked = client.post(
        f"/v1/artifacts/{artifact}/revocation",
        json={"reason": "Client withdrew consent for this scan file"},
        headers=csrf,
    )
    assert revoked.status_code == 200, revoked.text

    def refused(response):
        assert response.status_code == 409, response.text
        assert response.json()["detail"]["code"] == "evidence_revoked"

    refused(client.get(f"/v1/artifacts/{artifact}/preview", headers=plain))
    refused(client.post(f"/v1/artifacts/{artifact}/redactions", headers=csrf))
    refused(client.post(f"/v1/artifacts/{artifact}/download-grants", headers=csrf))
    refused(client.get(pending_download, headers=plain))
    # The inventory no longer shows or uses its observations...
    assert artifact not in seen(host_id)
    services = {
        s["port"]: s
        for s in client.get(f"/v1/assets/{host_id}", headers=plain).json()["services"]
    }
    https = services[443]
    assert https["usable_evidence"]
    assert [o["artifact_id"] for o in https["observations"]] == [older]
    assert https["current_observation_id"] == https["observations"][0]["id"]
    only_revoked = services[22]
    assert not only_revoked["usable_evidence"]
    assert only_revoked["current_observation_id"] is None
    with as_member(organizations, "lead") as (connection, _):
        visible = connection.scalar(
            select(func.count())
            .select_from(ObservationRow)
            .where(ObservationRow.artifact_id == UUID(artifact))
        )
    assert visible == 0
    # ...but they are kept for retention, not deleted.
    with organizations.admin.connect() as connection:
        kept = connection.scalar(
            select(func.count())
            .select_from(ObservationRow)
            .where(ObservationRow.artifact_id == UUID(artifact))
        )
    assert kept > 0


IDENTITY = ROOT_DIR / "fixtures/identity/v1"


def test_p03_asset_identity_reconciliation(
    upload_client, organizations, artifact_store
):
    """P-03: fixtures/identity/v1/README.md, case by case."""
    client = upload_client
    first = (IDENTITY / "scan-first.xml").read_bytes()
    later = (IDENTITY / "scan-later.xml").read_bytes()
    # Each approved_scope opens a new session, so import before opening the next.
    for key, scans in (("p03-one", (first, later)), ("p03-two", (first,))):
        engagement, _, head = approved_scope(client, organizations, key)
        if key == "p03-one":
            one = engagement
        else:
            two, headers = engagement, head
        for data in scans:
            artifact = uploaded(client, head, engagement, data, "application/xml")
            imported = run_import(client, head, artifact, "nmap_xml")
            assert imported.status_code == 200, imported.text

    with as_member(organizations, "lead") as (connection, _):

        def assets(engagement):
            return {
                row.canonical_identifier: row.id
                for row in connection.execute(
                    select(Asset.canonical_identifier, Asset.id).where(
                        Asset.engagement_id == engagement
                    )
                )
            }

        mine, theirs = assets(one), assets(two)
        # Canonical forms only: no uppercase or uncompressed IPv6, no mapped IPv4.
        assert sorted(mine) == [
            "192.0.2.40",
            "192.0.2.41",
            "192.0.2.42",
            "2001:db8::40",
        ]
        assert sorted(theirs) == ["192.0.2.40", "192.0.2.41", "2001:db8::40"]
        # Same IP in two engagements: two assets, nothing shared or linked.
        assert set(mine.values()).isdisjoint(theirs.values())
        relations = {
            (
                frozenset({row.from_asset_id, row.to_asset_id}),
                row.relationship_type,
                row.confidence,
                row.engagement_id,
            )
            for row in connection.execute(select(Relationship))
            if row.engagement_id in (one, two)
        }
        assert relations == {
            # A changing address is linked, never merged.
            (
                frozenset({mine["192.0.2.40"], mine["192.0.2.42"]}),
                "shared_mac",
                "high",
                one,
            ),
            (
                frozenset({mine["192.0.2.40"], mine["2001:db8::40"]}),
                "shared_hostname",
                "medium",
                one,
            ),
            (
                frozenset({theirs["192.0.2.40"], theirs["2001:db8::40"]}),
                "shared_hostname",
                "medium",
                two,
            ),
        }
        aliases = connection.execute(
            select(AssetAlias.engagement_id, AssetAlias.asset_id).where(
                AssetAlias.engagement_id.in_([one, two])
            )
        ).all()
        owner = {**{v: one for v in mine.values()}, **{v: two for v in theirs.values()}}
        assert all(owner[asset] == engagement for engagement, asset in aliases)

    # Conflicting fingerprints: one service, both labels, shown as a conflict.
    detail = client.get(
        f"/v1/assets/{mine['192.0.2.40']}",
        headers={k: v for k, v in headers.items() if k != "Idempotency-Key"},
    ).json()
    https = next(s for s in detail["services"] if s["port"] == 443)
    assert {(label["product"], label["version"]) for label in https["labels"]} == {
        ("Example Web", "2.4"),
        ("Other Proxy", "1.9"),
    }
    assert len(https["observations"]) == 2


def test_p04_outcomes_are_distinct_and_nothing_unknown_is_a_pass(
    upload_client, organizations, artifact_store
):
    """P-04: pass, fail, partial, blocked, not applicable, inconclusive and not
    assessed stay distinct; missing or unreachable data never becomes a pass."""
    client = upload_client
    engagement, plain = checks_engagement(client, organizations, "p04-outcomes")
    route = f"/v1/engagements/{engagement}/coverage"
    assert client.post(
        f"/v1/engagements/{engagement}/checks/sync", headers=plain
    ).status_code in (200, 201)
    # The fixture has a down host and closed or filtered ports: planning alone
    # decides nothing, so every check is "not assessed" and none is a pass.
    checks = list_checks(client, plain, engagement)
    assert {c["status"] for c in checks} == {"pending"}
    assert client.get(route, headers=plain).json()["checks"]["assessed"] == 0

    first = checks[0]

    def set_status(check, status, version, rationale=None):
        body = {"status": status, "version": version}
        if rationale is not None:
            body["rationale"] = rationale
        return client.post(f"/v1/checks/{check['id']}/status", json=body, headers=plain)

    # Inconclusive needs a reason and cited evidence, like an assessed outcome.
    missing = set_status(first, "inconclusive", 1)
    assert missing.json()["detail"]["code"] == "rationale_required"
    reason = "Banner and configuration disagree on the TLS versions"
    uncited = set_status(first, "inconclusive", 1, reason)
    assert uncited.json()["detail"]["code"] == "evidence_required"
    # The database refuses it too, whatever the application does.
    with as_member(organizations, "lead") as (connection, _):
        with (
            pytest.raises(DBAPIError, match="needs cited evidence"),
            connection.begin_nested(),
        ):
            connection.execute(
                update(MethodologyCheck)
                .where(MethodologyCheck.id == UUID(first["id"]))
                .values(
                    status="inconclusive",
                    rationale=reason,
                    decided_by=organizations.people["lead"],
                    version=2,
                )
            )
    cite(client, plain, engagement, first)
    decided = set_status(first, "inconclusive", 1, reason)
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "inconclusive"

    report = client.get(route, headers=plain).json()
    assert report["checks"]["assessed"] == 0
    assert report["checks"]["by_status"]["inconclusive"] == 1
    assert report["checks"]["by_status"]["pending"] == len(checks) - 1
    open_items = {(i["id"], i["status"]) for i in report["limits"]}
    assert (first["id"], "inconclusive") in open_items


LATER_443 = b"""<?xml version="1.0"?>
<nmaprun scanner="nmap" version="7.95" start="1769000000">
<host><status state="up"/><address addr="192.0.2.10" addrtype="ipv4"/>
<ports><port protocol="tcp" portid="443"><state state="open"/>
<service name="https" product="Other Proxy" version="1.9" method="probed" conf="10"/>
</port></ports></host>
</nmaprun>"""


def test_p05_newer_conflicting_evidence_sends_a_finding_back_to_review(
    upload_client, organizations, artifact_store
):
    """P-05: snapshots pin observation times and the freshness rule; a newer scan
    that disagrees after the review blocks release; old evidence is a warning."""
    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "p05-drift"
    )
    made = client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    decided = review(
        client, organizations, made, "confirm", "Export reviewed", made["revision"]
    )
    assert decided.status_code == 200, decided.text

    def snapshot():
        taken = client.post(
            f"/v1/engagements/{engagement}/report-snapshots", headers=plain
        ).json()
        content = client.get(
            f"/v1/report-snapshots/{taken['id']}", headers=plain
        ).json()["content"]
        qa = client.get(f"/v1/report-snapshots/{taken['id']}/qa", headers=plain)
        return content, qa.json()

    content, qa = snapshot()
    finding = content["findings"][0]
    assert content["freshness_policy"] == {"max_age_days": 90}
    assert finding["evidence"][0]["observed_at"]  # The scan's own time, pinned.
    assert finding["freshness"]["drift"] == []
    assert "evidence_drift" not in {b["check"] for b in qa["blockers"]}

    later = uploaded(client, plain, engagement, LATER_443, "application/xml")
    assert run_import(client, plain, later, "nmap_xml").status_code == 200
    content, qa = snapshot()
    drift = content["findings"][0]["freshness"]["drift"]
    assert len(drift) == 1
    assert drift[0]["now"][1:] == ["Other Proxy", "1.9"]
    assert "evidence_drift" in {b["check"] for b in qa["blockers"]}


def test_p07_a_model_finding_needs_an_independent_manual_validation(
    upload_client, organizations, artifact_store
):
    """P-07: the analyst records method, limitations and self-collected evidence;
    a reviewer other than the validator confirms; the model never approves itself."""
    from packages.database.findings import EvidenceInput, InstanceInput, draft_finding

    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "p07-validation"
    )
    # A model suggestion becomes a draft citing only what the model cited.
    with as_member(organizations, "lead") as (connection, _):
        finding_id = draft_finding(
            connection,
            org_id=organizations.org,
            engagement_id=engagement,
            actor=organizations.people["lead"],
            origin="model",
            title="Legacy TLS accepted (model suggestion)",
            category="model_suggestion",
            summary="The model read legacy TLS from the scan.",
            instances=[InstanceInput(asset_id, service_id)],
            evidence=[
                EvidenceInput(
                    observation["artifact_id"],
                    observation["locator"],
                    "supports",
                    observation["id"],
                )
            ],
        )
    route = f"/v1/findings/{finding_id}"
    detail = client.get(route, headers=plain).json()
    assert detail["provenance"] == "ai_inference" and detail["validations"] == []
    refused = review(
        client,
        organizations,
        detail,
        "confirm",
        "Looks right to me",
        detail["revision"],
    )
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "manual_validation_required"

    # The model's own citation is not independent evidence.
    scanned = detail["evidence"][0]["id"]
    body = {
        "evidence_link_id": scanned,
        "method": "manual_reproduction",
        "limitations": "Tested from the internal segment only",
    }
    own = client.post(route + "/validations", json=body, headers=plain)
    assert own.status_code == 422
    assert own.json()["detail"]["code"] == "independent_evidence_required"

    # Review probe: a second link to the model's own scanner file, by locator only,
    # is not independent either.
    relinked = client.post(
        route + "/evidence",
        json={
            "artifact_id": observation["artifact_id"],
            "locator": "whole file",
            "relation": "supports",
            "revision": detail["revision"],
        },
        headers=plain,
    ).json()
    same_file = next(e for e in relinked["evidence"] if e["observation_id"] is None)[
        "id"
    ]
    again = client.post(
        route + "/validations",
        json={**body, "evidence_link_id": same_file},
        headers=plain,
    )
    assert again.status_code == 422
    assert again.json()["detail"]["code"] == "independent_evidence_required"
    # And the database refuses it whatever the application does.
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(DBAPIError), connection.begin_nested():
            connection.execute(
                insert(FindingValidation).values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    finding_id=finding_id,
                    evidence_link_id=UUID(same_file),
                    method="manual_reproduction",
                    limitations="Not independent at all",
                    created_by=organizations.people["lead"],
                )
            )
    detail = client.get(route, headers=plain).json()

    # Review probe: the same bytes uploaded again after the draft are a copy of
    # the model's source, not independent evidence.
    with organizations.admin.connect() as connection:
        source_sha = connection.scalar(
            select(Artifact.sha256).where(
                Artifact.id == UUID(observation["artifact_id"])
            )
        )
    copy_bytes = NMAP_FIXTURE
    assert hashlib.sha256(copy_bytes).hexdigest() == source_sha
    copy_id = uploaded(client, plain, engagement, copy_bytes, "application/xml")
    copied = client.post(
        route + "/evidence",
        json={
            "artifact_id": copy_id,
            "locator": "re-upload",
            "relation": "supports",
            "revision": detail["revision"],
        },
        headers=plain,
    ).json()
    copy_link = next(e for e in copied["evidence"] if e["artifact_id"] == copy_id)
    refused_copy = client.post(
        route + "/validations",
        json={**body, "evidence_link_id": copy_link["id"]},
        headers=plain,
    )
    assert refused_copy.status_code == 422
    assert refused_copy.json()["detail"]["code"] == "independent_evidence_required"
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(DBAPIError), connection.begin_nested():
            connection.execute(
                insert(FindingValidation).values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    finding_id=finding_id,
                    evidence_link_id=UUID(copy_link["id"]),
                    method="manual_reproduction",
                    limitations="A copy of the model source",
                    created_by=organizations.people["lead"],
                )
            )
    detail = client.get(route, headers=plain).json()

    # The analyst checks by hand and records a note as evidence.
    note = client.post(
        f"/v1/engagements/{engagement}/notes",
        json={"title": "TLS check", "text": "openssl s_client -tls1 accepted"},
        headers=plain,
    )
    assert note.status_code == 201, note.text
    linked = client.post(
        route + "/evidence",
        json={
            "artifact_id": note.json()["id"],
            "locator": "note",
            "relation": "supports",
            "revision": detail["revision"],
        },
        headers=plain,
    ).json()
    link = next(e for e in linked["evidence"] if e["artifact_id"] == note.json()["id"])
    made = client.post(
        route + "/validations",
        json={**body, "evidence_link_id": link["id"]},
        headers=plain,
    )
    assert made.status_code == 201, made.text
    (validation,) = made.json()["validations"]
    assert validation["method"] == "manual_reproduction"
    assert validation["created_by"] == str(organizations.people["lead"])
    # Append-only, also for its author.
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(DBAPIError), connection.begin_nested():
            connection.execute(
                update(FindingValidation).values(limitations="No limits at all")
            )

    # The reviewer can read the validation (the confirm rule depends on it).
    with as_member(organizations, "reviewer") as (connection, _):
        assert connection.execute(select(FindingValidation.id)).all()
    current = client.get(route, headers=plain).json()
    confirmed = review(
        client,
        organizations,
        current,
        "confirm",
        "Manual check reproduced it",
        current["revision"],
    )
    assert confirmed.status_code == 200, confirmed.text

    content = client.get(
        "/v1/report-snapshots/"
        + client.post(
            f"/v1/engagements/{engagement}/report-snapshots", headers=plain
        ).json()["id"],
        headers=plain,
    ).json()["content"]
    reported = next(f for f in content["findings"] if f["id"] == str(finding_id))
    assert reported["provenance"] == "ai_inference"
    assert reported["validations"][0]["limitations"] == body["limitations"]
    assert reported["review"]["reviewed_by"] == str(organizations.people["reviewer"])


def test_p08_business_priority_is_separate_from_cvss_and_unknown_by_default(
    upload_client, organizations, artifact_store
):
    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "p08-business"
    )
    made = client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    route = f"/v1/findings/{made['id']}"
    detail = client.get(route, headers=plain).json()
    assert detail["business"]["priority"] == "unknown"
    assert detail["business"]["criticality"] == "unknown"
    scored = client.post(
        route + "/cvss",
        json={
            "vector": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:N",
            "revision": detail["revision"],
            "rationale": "Remote, no privileges, data exposure and tampering",
        },
        headers=plain,
    ).json()
    assert scored["cvss_severity"] == "critical"
    # A severity alone still gives no business priority.
    assert scored["business"]["priority"] == "unknown"
    reason = "Payment gateway reachable from the internet"
    context = client.post(
        route + "/business-context",
        json={"criticality": "high", "exposure": "internet", "rationale": reason},
        headers=plain,
    )
    assert context.status_code == 201, context.text
    body = context.json()
    assert body["business"]["priority"] == "P1"
    assert body["business"]["rule"] == "pn-business-priority-1"
    # CVSS is untouched by business context.
    assert (body["cvss_score"], body["cvss_vector"]) == (
        scored["cvss_score"],
        scored["cvss_vector"],
    )
    # Later context replaces the current value; history is kept.
    lower = client.post(
        route + "/business-context",
        json={
            "criticality": "low",
            "exposure": "isolated",
            "rationale": "Lab replica only, no client data",
        },
        headers=plain,
    ).json()
    assert lower["business"]["priority"] == "P3"
    with organizations.admin.connect() as connection:
        history = connection.scalar(
            select(func.count())
            .select_from(FindingBusinessContext)
            .where(FindingBusinessContext.finding_id == UUID(made["id"]))
        )
    assert history == 2
    with as_member(organizations, "lead") as (connection, _):
        with pytest.raises(DBAPIError), connection.begin_nested():
            connection.execute(
                update(FindingBusinessContext).values(criticality="critical")
            )
    refused = client.post(
        route + "/business-context",
        json={"criticality": "extreme", "exposure": "internet", "rationale": reason},
        headers=plain,
    )
    assert refused.status_code == 422


def nmap_scan(version: str) -> bytes:
    return f"""<?xml version="1.0"?>
<nmaprun scanner="nmap" version="{version}" start="1768471200">
<host><status state="up"/><address addr="192.0.2.1" addrtype="ipv4"/>
<ports><port protocol="tcp" portid="22"><state state="open"/>
<service name="ssh" method="probed" conf="10"/></port></ports></host>
</nmaprun>""".encode()


def test_p09_import_compatibility_matrix(upload_client, organizations, artifact_store):
    """P-09: tested and untested versions import; out-of-range versions and other
    tools' formats stay quarantined; malformed and truncated files are rejected;
    duplicate exports add no new inventory; oversized uploads are refused."""
    client = upload_client
    engagement, _, headers = approved_scope(client, organizations, "p09-matrix")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}

    def attempt(data, adapter="nmap_xml", media="application/xml"):
        artifact = uploaded(client, plain, engagement, data, media)
        response = run_import(client, plain, artifact, adapter)
        assert response.status_code == 200, response.text
        return artifact, response.json()

    def last_attempt(artifact):
        with organizations.admin.connect() as connection:
            return connection.execute(
                select(ImportAttempt.outcome, ImportAttempt.detail)
                .where(ImportAttempt.artifact_id == UUID(artifact))
                .order_by(ImportAttempt.created_at.desc())
                .limit(1)
            ).one()

    tested, result = attempt(nmap_scan("7.95"))
    assert result["state"] == "accepted"
    assert "untested" not in (last_attempt(tested).detail or "")

    untested, result = attempt(nmap_scan("7.94"))
    assert result["state"] == "accepted"
    assert "untested: version 7.94" in last_attempt(untested).detail

    too_old, result = attempt(nmap_scan("6.40"))
    assert result["state"] == "quarantined"
    assert result["reason"].startswith("unsupported: version 6.40")
    assert last_attempt(too_old).outcome == "unsupported"

    # Another tool's export sent to the wrong adapter stays quarantined, and the
    # right adapter can still import it.
    nessus = (ROOT_DIR / "fixtures/nessus/v1/imports/nessus-scan.nessus").read_bytes()
    wrong, result = attempt(nessus)
    assert result["state"] == "quarantined"
    assert last_attempt(wrong).outcome == "unsupported"
    retried = run_import(client, plain, wrong, "nessus_v2")
    assert retried.status_code == 200 and retried.json()["state"] == "accepted"
    assert "untested" in last_attempt(wrong).detail  # Nessus states no version.

    # The evidence list says why each file is still quarantined.
    listed = {
        item["id"]: item
        for item in client.get(
            f"/v1/engagements/{engagement}/artifacts", headers=plain
        ).json()
    }
    assert listed[too_old]["last_import"]["outcome"] == "unsupported"
    assert listed[tested]["last_import"]["outcome"] in ("completed", "incomplete")
    # A file no adapter accepts is not retried for ever: rejected once every
    # adapter that takes XML has refused it. Repeating one adapter uses up nothing.
    other = uploaded(client, plain, engagement, b"<other/>", "application/xml")
    states = [
        run_import(client, plain, other, name).json()["state"]
        for name in (
            "nmap_xml",
            "nmap_xml",
            "nmap_xml",
            "greenbone_xml",
            "nessus_v2",
            "burp_xml",
        )
    ]
    assert states == ["quarantined"] * 5 + ["rejected"]
    # Review probe: a real Nmap export (with its DOCTYPE) sent to the Greenbone
    # adapter stays quarantined, and the Nmap adapter still imports it.
    real = uploaded(client, plain, engagement, NMAP_FIXTURE, "application/xml")
    first = run_import(client, plain, real, "greenbone_xml").json()
    assert first["state"] == "quarantined", first
    assert run_import(client, plain, real, "nmap_xml").json()["state"] == "accepted"

    # Broken files are rejected, never half-imported.
    malformed, result = attempt(b"<nmaprun scanner='nmap' version='7.95'><host>")
    assert result["state"] == "rejected"
    truncated, result = attempt(nmap_scan("7.95")[:-40])
    assert result["state"] == "rejected"

    # A duplicate export adds evidence, never new assets or services.
    def inventory_size():
        with organizations.admin.connect() as connection:
            return (
                connection.scalar(
                    select(func.count())
                    .select_from(Asset)
                    .where(Asset.engagement_id == engagement)
                ),
                connection.scalar(
                    select(func.count())
                    .select_from(Service)
                    .where(Service.engagement_id == engagement)
                ),
            )

    before = inventory_size()
    duplicate, result = attempt(nmap_scan("7.95") + b"\n")
    assert result["state"] == "accepted"
    assert inventory_size() == before

    # Oversized uploads never reach a parser.
    huge = upload(client, plain, engagement, b"x" * (4096 + 1), "application/xml")
    assert huge.status_code == 413


TENANT_TABLES = """
    SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'org_id' AND NOT a.attisdropped
    WHERE n.nspname = 'sentinel' AND c.relkind = 'r'
    ORDER BY 1
"""


def test_p10_every_tenant_table_is_isolated_from_another_organization(
    upload_client, organizations, artifact_store
):
    """P-10: every table that holds tenant data forces row security, and a lead of
    another organization sees none of a fully populated engagement's rows, in any
    table, including ones added after the original isolation tests."""
    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "p10-isolation"
    )
    made = client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    route = f"/v1/findings/{made['id']}"
    assert (
        client.post(
            route + "/business-context",
            json={
                "criticality": "high",
                "exposure": "internal",
                "rationale": "Hosts the client's file shares",
            },
            headers=plain,
        ).status_code
        == 201
    )
    note = client.post(
        f"/v1/engagements/{engagement}/notes",
        json={"title": "check", "text": "manual TLS check"},
        headers=plain,
    ).json()
    linked = client.post(
        route + "/evidence",
        json={
            "artifact_id": note["id"],
            "locator": "note",
            "relation": "supports",
            "revision": made["revision"],
        },
        headers=plain,
    ).json()
    link = next(e for e in linked["evidence"] if e["artifact_id"] == note["id"])
    assert (
        client.post(
            route + "/validations",
            json={
                "evidence_link_id": link["id"],
                "method": "configuration_review",
                "limitations": "Configuration export only, not live traffic",
            },
            headers=plain,
        ).status_code
        == 201
    )
    client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    client.post(f"/v1/engagements/{engagement}/report-snapshots", headers=plain)

    with organizations.admin.connect() as connection:
        tables = connection.execute(text(TENANT_TABLES)).all()
        populated = {
            name
            for name, _, _ in tables
            if connection.execute(
                text(f"SELECT count(*) FROM sentinel.{name} WHERE org_id = :o"),
                {"o": organizations.org},
            ).scalar_one()
        }
    assert tables, "no tenant tables found"
    # Row security binds every application role. "Forced" also binds the table
    # owner, which definer functions run as; these few are written only by such
    # functions and stay unforced by design. Any new exception must be listed here.
    unprotected = [name for name, rls, _ in tables if not rls]
    assert unprotected == [], f"tenant tables without row security: {unprotected}"
    unforced = {name for name, rls, forced in tables if rls and not forced}
    assert unforced == {
        "audit_chain_heads",
        "finding_revisions",
        "job_outbox",
        "lifecycle_events",
        "memberships",
        "task_leases",
    }, unforced
    # The new tables of this phase are among those exercised.
    assert {
        "finding_validations",
        "finding_business_contexts",
        "observations",
        "report_snapshots",
    } <= populated

    attacker = foreign_lead(organizations)
    with tenant_transaction(
        organizations.runtime, attacker, organizations.unrelated
    ) as (
        connection,
        _,
    ):
        leaked = {}
        for name, _, _ in tables:
            try:
                with connection.begin_nested():
                    seen = connection.execute(
                        text(f"SELECT count(*) FROM sentinel.{name} WHERE org_id = :o"),
                        {"o": organizations.org},
                    ).scalar_one()
            except ProgrammingError:
                continue  # No privilege at all: nothing can leak.
            if seen:
                leaked[name] = seen
    assert leaked == {}, f"rows visible to another organization: {leaked}"


def test_p10_only_a_lead_can_send_a_report_out(
    upload_client, organizations, artifact_store
):
    """P-10: export permission. Analysts, reviewers and other organizations are
    refused before anything is read; leads still need a released snapshot."""
    client = upload_client
    route = f"/v1/report-releases/{uuid4()}/exports"
    body = {"project_ref": "p1"}
    for role in ("analyst", "reviewer"):
        with other_session(client, organizations, role) as headers:
            assert client.post(route, json=body, headers=headers).status_code == 403
    with other_session(client, organizations, "lead") as headers:
        missing = client.post(route, json=body, headers=headers)
        assert missing.status_code in (404, 409, 422), missing.text


def test_p11_report_traces_findings_and_states_what_it_cannot_cover(
    upload_client, organizations, artifact_store
):
    """P-11: each confirmed finding resolves to stored evidence and its reviewer;
    the report lists exclusions, inaccessible and unassessed assets and open checks."""
    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "p11-trace"
    )
    made = client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    decided = review(
        client, organizations, made, "confirm", "Export reviewed", made["revision"]
    )
    assert decided.status_code == 200, decided.text
    client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    taken = client.post(
        f"/v1/engagements/{engagement}/report-snapshots", headers=plain
    ).json()
    content = client.get(f"/v1/report-snapshots/{taken['id']}", headers=plain).json()[
        "content"
    ]

    # Traceability: stored evidence (hash) and an identified reviewer.
    (finding,) = content["findings"]
    assert finding["review"]["reviewed_by"] == str(organizations.people["reviewer"])
    assert finding["review"]["reviewed_at"]
    with organizations.admin.connect() as connection:
        for item in finding["evidence"]:
            stored = connection.scalar(
                select(Artifact.sha256).where(Artifact.id == UUID(item["artifact_id"]))
            )
            assert stored == item["artifact_sha256"]

    # What the report cannot speak for.
    limits = content["limitations"]
    assets = {
        a["canonical_identifier"]: a
        for a in client.get(
            f"/v1/engagements/{engagement}/assets", headers=plain
        ).json()["items"]
    }
    in_scope = {name for name, a in assets.items() if a["scope_status"] == "in_scope"}
    assert (
        set(limits["unassessed_assets"]) == in_scope
    )  # No check passed or failed yet.
    assert "192.0.2.10" not in limits["inaccessible_assets"]  # 443 open.
    assert set(limits["inaccessible_assets"]) <= in_scope
    assert content["scope"]["exclusions"]
    # Coverage gaps: unstarted checks are counted as not assessed in coverage.
    assert content["coverage"]["checks"]["by_status"]["pending"] > 0

    report = client.get(
        f"/v1/report-snapshots/{taken['id']}/exports/report.md", headers=plain
    ).text
    assert "In scope with no check passed or failed" in report
    assert "not assessed" in report and "Exclusions: 192.0.2.11" in report
    assert finding["review"]["reviewer_name"]  # A name for the client, ID kept above.
    assert "Reviewed by " + finding["review"]["reviewer_name"] in report
    qa = client.get(f"/v1/report-snapshots/{taken['id']}/qa", headers=plain).json()
    assert "untraceable" not in {b["check"] for b in qa["blockers"]}


def test_q02_missing_blobs_duplicates_and_uncommitted_evidence_fail_safely(
    upload_client, organizations, artifact_store
):
    """Q-02 gaps (the rest is mapped in docs/release/Q-GATE.md): a blob missing on
    disk fails closed with nothing half-written; the same bytes uploaded twice are
    two artifacts with one hash; a finding cannot cite evidence that was never
    committed."""
    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "q02-evidence"
    )
    # Duplicate hashes: two records, same SHA-256, each verifiable on its own.
    first = uploaded(client, plain, engagement, b"same bytes", "text/plain")
    second = uploaded(client, plain, engagement, b"same bytes", "text/plain")
    assert first != second
    with organizations.admin.connect() as connection:
        rows = connection.execute(
            select(Artifact.sha256, Artifact.object_key).where(
                Artifact.id.in_([UUID(first), UUID(second)])
            )
        ).all()
    assert len({sha for sha, _ in rows}) == 1

    # A missing blob: preview, redaction, download and import all fail closed.
    missing = uploaded(
        client, plain, engagement, NMAP_FIXTURE + b"\n", "application/xml"
    )
    with organizations.admin.connect() as connection:
        key = connection.scalar(
            select(Artifact.object_key).where(Artifact.id == UUID(missing))
        )
    artifact_store.delete(key)
    assert (
        client.post(f"/v1/artifacts/{missing}/redactions", headers=plain).status_code
        == 409
    )
    grant = client.post(
        f"/v1/artifacts/{missing}/download-grants", headers=plain
    ).json()
    assert client.get(grant["url"], headers=plain).status_code == 409
    before = client.get(f"/v1/engagements/{engagement}/assets", headers=plain).json()
    refused = run_import(client, plain, missing, "nmap_xml")
    assert refused.status_code == 409, refused.text
    assert refused.json()["detail"]["code"] == "artifact_integrity_failure"
    after = client.get(f"/v1/engagements/{engagement}/assets", headers=plain).json()
    assert after == before  # Nothing half-imported.

    # Uncommitted evidence: an artifact ID that no committed row has.
    made = client.post(
        f"/v1/engagements/{engagement}/findings",
        json={
            **draft_body(asset_id, service_id, observation),
            "evidence": [
                {
                    "artifact_id": str(uuid4()),
                    "locator": "nowhere",
                    "relation": "supports",
                }
            ],
        },
        headers=plain,
    )
    assert made.status_code == 422, made.text


def test_q06_a_citation_must_point_where_the_observation_is(
    upload_client, organizations, artifact_store
):
    """Q-06 gap (the rest is mapped in docs/release/Q-GATE.md): a link that cites
    an observation must carry that observation's own locator."""
    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "q06-locator"
    )
    wrong = {**observation, "locator": observation["locator"] + "/elsewhere"}
    refused = client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, wrong),
        headers=plain,
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == "locator_mismatch"
    made = client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    )
    assert made.status_code == 201, made.text
    with as_member(organizations, "lead") as (connection, _):
        with (
            pytest.raises(DBAPIError, match="evidence_locator_mismatch"),
            connection.begin_nested(),
        ):
            connection.execute(
                insert(EvidenceLink).values(
                    org_id=organizations.org,
                    engagement_id=engagement,
                    finding_id=UUID(made.json()["id"]),
                    artifact_id=UUID(observation["artifact_id"]),
                    observation_id=UUID(observation["id"]),
                    locator="/somewhere/else",
                    relation="supports",
                    created_by=organizations.people["lead"],
                )
            )
    # Check evidence follows the same rule.
    client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    check = list_checks(client, plain, engagement)[0]
    cited = client.post(
        f"/v1/checks/{check['id']}/evidence",
        json={
            "artifact_id": observation["artifact_id"],
            "observation_id": observation["id"],
            "locator": "/not/the/observation",
        },
        headers=plain,
    )
    assert cited.status_code == 422, cited.text


def test_q04_every_identified_route_refuses_another_organization(
    upload_client, organizations, artifact_store
):
    """Q-04: generated from the application's own route table, so routes added
    later are covered. Every route with an identifier in its path is called by a
    foreign owner and a foreign lead, with their own and the victim's organization
    header, using real identifiers of the victim's objects. None may succeed, and
    no response may carry the victim's data."""
    from fastapi.routing import APIRoute

    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "q04-victim"
    )
    made = client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    review(client, organizations, made, "confirm", "Export reviewed", made["revision"])
    client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    snapshot = client.post(
        f"/v1/engagements/{engagement}/report-snapshots", headers=plain
    ).json()
    note = client.post(
        f"/v1/engagements/{engagement}/notes",
        json={"title": "victim note", "text": "victim-only text"},
        headers=plain,
    ).json()
    check = list_checks(client, plain, engagement)[0]
    scope = client.get(
        f"/v1/engagements/{engagement}/authorization", headers=plain
    ).json()["scope_revision_id"]
    ids = {
        "engagement_id": str(engagement),
        "finding_id": made["id"],
        "artifact_id": note["id"],
        "asset_id": str(asset_id),
        "check_id": check["id"],
        "snapshot_id": snapshot["id"],
        "scope_id": scope,
        "revision_id": scope,
        "org_id": str(organizations.org),
        "organization_id": str(organizations.org),
    }
    secrets_to_hide = {
        "Synthetic q04-victim",
        "victim-only text",
        "192.0.2.10",
        made["id"],
        note["id"],
    }

    def flatten(items):
        # FastAPI 0.165 keeps included routers as nodes; ours carry full paths.
        for item in items:
            nested = getattr(item, "original_router", None)
            if nested is not None:
                yield from flatten(nested.routes)
            else:
                yield item

    routes = [
        route
        for route in flatten(client.app.routes)
        if isinstance(route, APIRoute)
        and route.path.startswith("/v1/")
        and "{" in route.path
    ]
    assert len(routes) > 30, "route table not found"
    foreign_lead(organizations)
    called = 0
    for attacker in ("foreign-owner", "foreign-lead"):
        with other_session(client, organizations, attacker) as headers:
            for org_header in (organizations.org, organizations.unrelated):
                attack = {
                    **headers,
                    "X-Organization-ID": str(org_header),
                    "Idempotency-Key": f"q04-{attacker}",
                }
                for route in routes:
                    path = route.path
                    for name in route.param_convertors:
                        path = path.replace(
                            "{" + name + "}", ids.get(name, str(uuid4()))
                        )
                    for method in sorted(route.methods - {"HEAD"}):
                        body = None if method in ("GET", "DELETE") else {}
                        response = client.request(
                            method, path, json=body, headers=attack
                        )
                        called += 1
                        label = (
                            attacker,
                            org_header == organizations.org,
                            method,
                            route.path,
                        )
                        assert not 200 <= response.status_code < 300, label
                        for value in secrets_to_hide:
                            assert value not in response.text, (label, value)
    assert called > 100


def test_q06_locator_rule_covers_every_evidence_table_and_reveals_nothing(
    upload_client, organizations, artifact_store
):
    """Q-06 review: the rule is on all three evidence tables, and a caller who may
    not cite an observation gets the same refusal whatever locator they guess."""
    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "q06-oracle"
    )
    made = client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    with organizations.admin.connect() as connection:
        tables = set(
            connection.execute(
                text(
                    "SELECT c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                    "JOIN pg_proc p ON p.oid = t.tgfoid "
                    "WHERE p.proname = 'check_evidence_locator' AND NOT t.tgisinternal"
                )
            ).scalars()
        )
    assert tables == {"evidence_links", "check_evidence", "retest_evidence"}

    attacker = foreign_lead(organizations)

    def attempt(locator):
        with tenant_transaction(
            organizations.runtime, attacker, organizations.unrelated
        ) as (connection, _):
            try:
                with connection.begin_nested():
                    connection.execute(
                        insert(EvidenceLink).values(
                            org_id=organizations.unrelated,
                            engagement_id=engagement,
                            finding_id=UUID(made["id"]),
                            artifact_id=UUID(observation["artifact_id"]),
                            observation_id=UUID(observation["id"]),
                            locator=locator,
                            relation="supports",
                            created_by=attacker,
                        )
                    )
            except DBAPIError as error:
                return error.orig.sqlstate
        return "accepted"

    right, wrong = attempt(observation["locator"]), attempt("/guess")
    assert right == wrong != "accepted"

    # Re-review: the same when the row names the victim's organization and
    # engagement (a compromised runtime connection could write that).
    def spoofed(locator):
        with tenant_transaction(
            organizations.runtime, attacker, organizations.unrelated
        ) as (connection, _):
            try:
                with connection.begin_nested():
                    connection.execute(
                        insert(EvidenceLink).values(
                            org_id=organizations.org,
                            engagement_id=engagement,
                            finding_id=UUID(made["id"]),
                            artifact_id=UUID(observation["artifact_id"]),
                            observation_id=UUID(observation["id"]),
                            locator=locator,
                            relation="supports",
                            created_by=attacker,
                        )
                    )
            except DBAPIError as error:
                return error.orig.sqlstate
        return "accepted"

    right, wrong = spoofed(observation["locator"]), spoofed("/guess")
    assert right == wrong != "accepted"


def test_reviewer_names_are_only_for_roles_that_see_findings(
    upload_client, organizations, artifact_store
):
    """0073 review note: leads and reviewers get the reviewer's name; owners,
    analysts and clients, who cannot read findings, get nothing."""
    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "reviewer-name-roles"
    )
    made = client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    ).json()
    review(client, organizations, made, "confirm", "Export reviewed", made["revision"])
    query = select(func.sentinel.finding_reviewer_name(UUID(made["id"])))
    seen = {}
    for role in ("lead", "reviewer", "owner", "analyst"):
        with as_member(organizations, role) as (connection, _):
            seen[role] = connection.scalar(query)
    assert seen["lead"] and seen["lead"] == seen["reviewer"]
    assert seen["owner"] is None and seen["analyst"] is None


def test_import_adapters_are_listed_for_the_interface(
    upload_client, organizations, artifact_store
):
    """The evidence page offers only enabled importers that accept a file's type."""
    client = upload_client
    _, _, headers = approved_scope(client, organizations, "adapters-list")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    listed = client.get("/v1/import-adapters", headers=plain)
    assert listed.status_code == 200, listed.text
    by_name = {a["name"]: a for a in listed.json()}
    assert {"nmap_xml", "nessus_v2", "greenbone_xml", "scanrunner"} <= set(by_name)
    assert "application/xml" in by_name["nmap_xml"]["media_types"]
    assert by_name["nmap_xml"]["tested_versions"] == ["7.95"]
    with other_session(client, organizations, "analyst") as analyst:
        assert client.get("/v1/import-adapters", headers=analyst).status_code == 403


def test_check_listing_names_the_check_and_its_asset(
    upload_client, organizations, artifact_store
):
    """The checks screen shows a readable title, the target and N/A approval."""
    engagement, plain = checks_engagement(upload_client, organizations, "checks-names")
    upload_client.post(f"/v1/engagements/{engagement}/checks/sync", headers=plain)
    checks = list_checks(upload_client, plain, engagement)
    assert all(c["title"] and c["category"] and c["limitations"] for c in checks)
    targeted = {c["asset"] for c in checks if c["asset_id"]}
    assert targeted == {"192.0.2.10", "2001:db8::20"}
    assert all(c["asset"] is None for c in checks if c["asset_id"] is None)
    assert all(c["na_approved_by"] is None for c in checks)


def test_reports_download_as_pdf_and_word(upload_client, organizations, artifact_store):
    """PDF and Word are built from the same snapshot as report.md, marked draft or
    released, and are byte-identical on a second download."""
    engagement, _, headers = approved_scope(upload_client, organizations, "documents")
    plain = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    snapshot, _ = clean_snapshot(organizations, engagement, 2, "Legacy TLS")
    for name, media, magic in (
        ("report.pdf", "application/pdf", b"%PDF-"),
        (
            "report.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            b"PK",
        ),
    ):
        route = f"/v1/report-snapshots/{snapshot}/exports/{name}"
        first = upload_client.get(route, headers=plain)
        assert first.status_code == 200, first.text
        assert first.headers["content-type"].startswith(media)
        assert first.content.startswith(magic)
        assert first.headers["x-report-status"] == "draft"
        assert "-draft." in first.headers["content-disposition"]
        assert upload_client.get(route, headers=plain).content == first.content
    refused = upload_client.get(
        f"/v1/report-snapshots/{snapshot}/exports/report.exe", headers=plain
    )
    assert refused.status_code == 422


def test_search_finds_only_what_the_caller_may_see(
    upload_client, organizations, artifact_store
):
    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "search-target"
    )
    client.post(
        f"/v1/engagements/{engagement}/findings",
        # A title of its own: other tests draft "legacy TLS" findings in this org.
        json={
            **draft_body(asset_id, service_id, observation),
            "title": "Legacy TLS searchable-marker",
        },
        headers=plain,
    )

    def mine(found):
        return [h for h in found if h["engagement_id"] == str(engagement)]

    hits = client.get(
        "/v1/search", params={"q": "searchable-marker"}, headers=plain
    ).json()
    assert [h["kind"] for h in mine(hits)] == ["finding"]
    by_ip = client.get("/v1/search", params={"q": "192.0.2.10"}, headers=plain).json()
    assert {h["kind"] for h in mine(by_ip)} == {"asset"}
    named = client.get(
        "/v1/search", params={"q": "search-target"}, headers=plain
    ).json()
    assert [h["kind"] for h in named] == ["engagement"]
    # Wildcards are plain text, never "match everything".
    assert client.get("/v1/search", params={"q": "%%"}, headers=plain).json() == []
    assert client.get("/v1/search", params={"q": "__"}, headers=plain).json() == []
    assert client.get("/v1/search", params={"q": "x"}, headers=plain).status_code == 422
    # A role without finding or inventory access gets neither.
    with other_session(client, organizations, "analyst") as analyst:
        seen = client.get(
            "/v1/search", params={"q": "searchable-marker"}, headers=analyst
        )
        assert seen.status_code == 200 and seen.json() == []
    # Another organization sees nothing.
    foreign_lead(organizations)
    with other_session(client, organizations, "foreign-lead") as attacker:
        own = {**attacker, "X-Organization-ID": str(organizations.unrelated)}
        assert (
            client.get("/v1/search", params={"q": "legacy"}, headers=own).json() == []
        )


def test_dashboard_counts_follow_role_and_tenant(
    upload_client, organizations, artifact_store
):
    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "dashboard-target"
    )
    client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    )
    body = client.get("/v1/dashboard", headers=plain)
    assert body.status_code == 200
    data = body.json()
    assert data["findings_by_status"].get("candidate", 0) >= 1
    row = next(e for e in data["engagements"] if e["engagement_id"] == str(engagement))
    assert row["open_findings"] == 1 and row["confirmed_findings"] == 0
    assert row["applicable_checks"] is not None
    # Counts only: no finding text leaves through this endpoint.
    assert "legacy" not in body.text.lower()
    # A role without finding access sees no finding numbers.
    with other_session(client, organizations, "analyst") as analyst:
        seen = client.get("/v1/dashboard", headers=analyst).json()
        assert seen["findings_by_status"] is None
        assert all(e["open_findings"] is None for e in seen["engagements"])
    # Another organization sees none of this one's engagements.
    foreign_lead(organizations)
    with other_session(client, organizations, "foreign-lead") as attacker:
        own = {**attacker, "X-Organization-ID": str(organizations.unrelated)}
        other = client.get("/v1/dashboard", headers=own).json()
        assert str(engagement) not in {e["engagement_id"] for e in other["engagements"]}


def test_inbox_lists_only_decisions_the_role_can_make(
    upload_client, organizations, artifact_store
):
    client = upload_client
    engagement, plain, asset_id, service_id, observation = finding_setup(
        client, organizations, "inbox-target"
    )
    client.post(
        f"/v1/engagements/{engagement}/findings",
        json=draft_body(asset_id, service_id, observation),
        headers=plain,
    )

    def mine(body):
        return {
            item["kind"]: item["count"]
            for item in body["items"]
            if item["engagement_id"] == str(engagement)
        }

    lead = client.get("/v1/inbox", headers=plain)
    assert lead.status_code == 200
    # The lead reviews scope; finding review belongs to reviewers.
    assert mine(lead.json()).get("scope_review", 0) >= 1
    assert "finding_review" not in mine(lead.json())
    with other_session(client, organizations, "reviewer") as reviewer:
        seen = client.get("/v1/inbox", headers=reviewer)
        assert mine(seen.json()).get("finding_review") == 1
        assert "legacy" not in seen.text.lower()
    with other_session(client, organizations, "analyst") as analyst:
        assert "finding_review" not in mine(
            client.get("/v1/inbox", headers=analyst).json()
        )
    foreign_lead(organizations)
    with other_session(client, organizations, "foreign-lead") as attacker:
        own = {**attacker, "X-Organization-ID": str(organizations.unrelated)}
        assert mine(client.get("/v1/inbox", headers=own).json()) == {}
    # The lead's own approval request is not theirs to decide.
    request_export(organizations, engagement, "inbox-own-approval")
    assert "approval" not in mine(client.get("/v1/inbox", headers=plain).json())
    # A closed engagement leaves every role's inbox, the reviewer's included,
    # though reviewers cannot read engagement rows (review 2026-12-06).
    closed = client.post(
        f"/v1/engagements/{engagement}/close",
        json={"reason": "Synthetic engagement finished"},
        headers=plain,
    )
    assert closed.status_code == 200, closed.text
    with other_session(client, organizations, "reviewer") as reviewer:
        assert mine(client.get("/v1/inbox", headers=reviewer).json()) == {}
    assert mine(client.get("/v1/inbox", headers=plain).json()) == {}
    # The ID list is for staff with an inbox: the client role learns nothing.
    query = text("SELECT * FROM sentinel.closed_engagement_ids()")
    with as_member(organizations, "reviewer") as (connection, _):
        assert engagement in set(connection.execute(query).scalars())
    with as_member(organizations, "client") as (connection, _):
        assert list(connection.execute(query).scalars()) == []


def test_finding_templates_are_lead_only_wording_without_secrets(
    upload_client, organizations, artifact_store
):
    client = upload_client
    _, plain, *_ = finding_setup(client, organizations, "template-target")
    body = {
        "title": "Weak TLS configuration",
        "category": "crypto_weakness",
        "summary": "The service accepts legacy protocol versions and weak ciphers.",
        "cwe": "CWE-326",
    }
    saved = client.post("/v1/finding-templates", json=body, headers=plain)
    assert saved.status_code == 201, saved.text
    template = saved.json()["id"]
    listed = client.get("/v1/finding-templates", headers=plain).json()
    assert template in {t["id"] for t in listed}
    # Reused across clients: no secrets and no addresses, and the refusal does not
    # repeat the text.
    key = "AKIA" + "Q" * 16
    secret = client.post(
        "/v1/finding-templates",
        json={**body, "summary": f"Found key {key} in config."},
        headers=plain,
    )
    assert secret.status_code == 422
    assert secret.json()["detail"]["code"] == "contains_secret"
    assert key not in secret.text
    address = client.post(
        "/v1/finding-templates",
        json={**body, "summary": "Host 192.0.2.10 accepts SSLv3."},
        headers=plain,
    )
    assert address.json()["detail"]["code"] == "contains_address"
    for role in ("analyst", "reviewer"):
        with other_session(client, organizations, role) as other:
            assert client.get("/v1/finding-templates", headers=other).status_code == 403
    foreign_lead(organizations)
    with other_session(client, organizations, "foreign-lead") as attacker:
        own = {**attacker, "X-Organization-ID": str(organizations.unrelated)}
        theirs = client.get("/v1/finding-templates", headers=own).json()
        assert template not in {t["id"] for t in theirs}
        assert (
            client.delete(f"/v1/finding-templates/{template}", headers=own).status_code
            == 404
        )
    assert (
        client.delete(f"/v1/finding-templates/{template}", headers=plain).status_code
        == 204
    )
    assert (
        client.delete(f"/v1/finding-templates/{template}", headers=plain).status_code
        == 404
    )


def test_background_import_queues_then_records_the_outcome(
    upload_client, organizations, artifact_store
):
    from packages.database.imports import record_attempt

    client = upload_client
    engagement, _, headers = approved_scope(client, organizations, "import-background")
    sent = {k: v for k, v in headers.items() if k != "Idempotency-Key"}
    artifact = uploaded(client, headers, engagement, NMAP_FIXTURE, "application/xml")
    queued = client.post(
        f"/v1/artifacts/{artifact}/imports/background",
        json={"adapter": "nmap_xml"},
        headers=sent,
    )
    assert queued.status_code == 202, queued.text
    assert queued.json() == {"status": "queued", "artifact_id": artifact}
    # The test client runs the background task before returning.
    listed = client.get(f"/v1/engagements/{engagement}/artifacts", headers=sent).json()
    row = next(item for item in listed if item["id"] == artifact)
    assert row["state"] == "accepted"
    assert row["last_import"]["outcome"] == "completed"
    assets, _, _ = inventory(organizations, engagement)
    assert len(assets) == 4

    # A queued attempt left behind (the server stopped mid-parse) reads as queued,
    # and never blocks importing the file again (review 2026-12-06).
    second = uploaded(
        client, headers, engagement, NMAP_FIXTURE + b"\n", "application/xml"
    )
    with as_member(organizations, "lead") as (connection, _):
        record_attempt(
            connection,
            artifact=SimpleNamespace(
                id=UUID(second), org_id=organizations.org, engagement_id=engagement
            ),
            adapter=SimpleNamespace(name="nmap_xml"),
            outcome="queued",
            actor=organizations.people["lead"],
        )
    latest = client.get(f"/v1/artifacts/{second}/imports/latest", headers=sent).json()
    assert latest["state"] == "quarantined"
    assert latest["last_import"]["outcome"] == "queued"
    again = client.post(
        f"/v1/artifacts/{second}/imports/background",
        json={"adapter": "nmap_xml"},
        headers=sent,
    )
    assert again.status_code == 202, again.text
    latest = client.get(f"/v1/artifacts/{second}/imports/latest", headers=sent).json()
    assert latest["state"] == "accepted"
    assert latest["last_import"]["outcome"] == "completed"
    done = client.get(f"/v1/artifacts/{artifact}/imports/latest", headers=sent).json()
    assert done["state"] == "accepted"
    assert done["last_import"]["outcome"] == "completed"
    with other_session(client, organizations, "analyst") as analyst:
        denied = client.post(
            f"/v1/artifacts/{second}/imports/background",
            json={"adapter": "nmap_xml"},
            headers=analyst,
        )
        assert denied.status_code == 403


BURP_FIXTURE = (ROOT_DIR / "fixtures/burp/v1/imports/burp-issues.xml").read_bytes()


def test_burp_import_records_issues_without_request_content(
    organizations, artifact_store
):
    with make_client(organizations, artifact_store, sandbox_runner) as client:
        engagement, _, headers = approved_scope(client, organizations, "import-burp")
        artifact = uploaded(client, headers, engagement, BURP_FIXTURE, "text/xml")
        response = run_import(client, headers, artifact, "burp_xml")
        assert response.status_code == 200, response.text
        body = response.json()
        assert (body["state"], body["assets"], body["observations"]) == (
            "accepted",
            2,
            5,
        )
        assets, observations, _ = inventory(organizations, engagement)
        assert set(assets) == {"192.0.2.10", "198.51.100.20"}
        stored = repr([row.attributes for row in observations])
        assert "CANARY" not in stored and "burp" in stored
        # Sent first to every other XML importer, a Burp file stays quarantined
        # (another tool's format), and Burp then imports it (review 2026-12-06).
        again = uploaded(client, headers, engagement, BURP_FIXTURE + b"\n", "text/xml")
        for name in ("nmap_xml", "greenbone_xml", "nessus_v2"):
            tried = run_import(client, headers, again, name)
            assert tried.status_code == 200, tried.text
            assert tried.json()["state"] == "quarantined", name
        final = run_import(client, headers, again, "burp_xml")
        assert final.json()["state"] == "accepted", final.text
