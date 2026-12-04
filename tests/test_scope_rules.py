from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from packages.domain.scope import RulesOfEngagement

VALID_RULES = {
    "authorization_reference": "SYNTHETIC-FIXTURE-ONLY",
    "emergency_contact": "Synthetic lead",
    "client_authorizer": "Synthetic client CISO",
    "authorization_signed_at": "2026-11-01T00:00:00Z",
    "starts_at": "2027-01-01T00:00:00Z",
    "expires_at": "2027-01-02T00:00:00Z",
    "targets": ["Review.Example.Test.", "192.0.2.0/24"],
    "exclusions": ["192.0.2.10"],
    "allowed_activities": ["local_analysis", "fixture_import"],
    "retention_days": 14,
}


def test_scope_digest_uses_canonical_identifiers_order_and_utc():
    rules = RulesOfEngagement.model_validate(VALID_RULES)
    equivalent = RulesOfEngagement.model_validate(
        {
            **VALID_RULES,
            "starts_at": "2027-01-01T02:00:00+02:00",
            "targets": ["192.0.2.0/24", "review.example.test", "review.example.test"],
            "allowed_activities": ["fixture_import", "local_analysis"],
        }
    )

    assert rules.snapshot() == equivalent.snapshot()
    assert rules.digest() == equivalent.digest()
    assert rules.snapshot()["exclusions"] == ["192.0.2.10"]
    assert rules.snapshot()["schema_version"] == 1
    changed = RulesOfEngagement.model_validate({**VALID_RULES, "exclusions": []})
    assert changed.digest() != rules.digest()


@pytest.mark.parametrize(
    "change",
    [
        {"authorization_reference": " "},
        {"starts_at": "2027-01-01T00:00:00"},
        {"expires_at": "2026-12-31T00:00:00Z"},
        {"targets": ["192.0.2.10/24"]},
        {"targets": []},
        {"allowed_activities": ["network_scan"]},
        {"retention_days": 0},
        {"status": "approved"},
    ],
)
def test_scope_rules_reject_invalid_input(change):
    with pytest.raises(ValidationError):
        RulesOfEngagement.model_validate({**VALID_RULES, **change})


@pytest.mark.parametrize(
    "change",
    [
        {"client_authorizer": " "},
        {"authorization_signed_at": "2027-01-02T00:00:00Z"},
        {"authorization_signed_at": "2026-11-01T00:00:00"},
        {"authorization_document_sha256": "AB" * 32},
        {"ai_processing": "cloud"},
    ],
)
def test_the_signed_authorization_record_is_validated(change):
    with pytest.raises(ValidationError):
        RulesOfEngagement.model_validate({**VALID_RULES, **change})


def test_the_signed_authorization_record_defaults_to_local_ai_only():
    rules = RulesOfEngagement.model_validate(
        {**VALID_RULES, "authorization_document_sha256": "ab" * 32}
    )
    assert rules.ai_processing == "local_only"
    assert rules.authorization_signed_at.tzinfo is not None
    missing = dict(VALID_RULES)
    del missing["client_authorizer"]
    with pytest.raises(ValidationError):
        RulesOfEngagement.model_validate(missing)


def test_an_authorization_cannot_be_signed_in_the_future():
    tomorrow = datetime.now(UTC) + timedelta(days=1)
    rules = {
        **VALID_RULES,
        "authorization_signed_at": tomorrow.isoformat(),
        "starts_at": tomorrow.isoformat(),
        "expires_at": (tomorrow + timedelta(days=2)).isoformat(),
    }
    with pytest.raises(ValidationError, match="signed in the future"):
        RulesOfEngagement.model_validate(rules)
