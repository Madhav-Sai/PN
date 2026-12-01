from uuid import UUID, uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from packages.domain.identity import (
    EngagementId,
    EngagementStatus,
    MembershipRole,
    OrganizationId,
    OrganizationStatus,
    ScopeRevisionId,
    ScopeRevisionStatus,
    UserId,
    UserStatus,
)


@pytest.mark.parametrize(
    "id_type", [OrganizationId, UserId, EngagementId, ScopeRevisionId]
)
def test_id_schema_round_trips_uuid(id_type):
    identifier = uuid4()
    adapter = TypeAdapter(id_type)

    assert adapter.validate_python(identifier) == identifier
    assert adapter.validate_python(str(identifier).upper()) == identifier
    assert adapter.validate_json(adapter.dump_json(identifier)) == identifier
    assert adapter.json_schema() == {"type": "string", "format": "uuid"}


@pytest.mark.parametrize(
    "invalid",
    ["", "bad-id", uuid4().hex, f"{{{uuid4()}}}", UUID(int=0), b"not-a-uuid", 42],
)
def test_id_schema_rejects_invalid_input(invalid):
    with pytest.raises(ValidationError):
        TypeAdapter(EngagementId).validate_python(invalid)


@pytest.mark.parametrize(
    ("enum", "valid", "invalid"),
    [
        (OrganizationStatus, "active", "approved"),
        (UserStatus, "disabled", "revoked"),
        (MembershipRole, "reviewer", "model"),
        (EngagementStatus, "draft", "authorized"),
        (ScopeRevisionStatus, "approved", "active"),
    ],
)
def test_status_schema_accepts_only_registered_values(enum, valid, invalid):
    adapter = TypeAdapter(enum)
    assert adapter.validate_python(valid) is enum(valid)
    with pytest.raises(ValidationError):
        adapter.validate_python(invalid)
