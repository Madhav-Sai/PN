from pathlib import Path

import pytest

from packages.domain.advisories import Basis, assess, load_advisories, parse_version

ADVISORIES = load_advisories(
    Path(__file__).resolve().parents[1] / "fixtures/advisories/v1/advisories.json"
)
TLS = ADVISORIES["PNSA-2026-0001"]
OLD = ADVISORIES["PNSA-2026-0002"]


@pytest.mark.parametrize(
    ("advisory", "product", "version", "configuration", "basis"),
    [
        (TLS, "Example Gateway", "1.0", {}, Basis.VERSION_ONLY),
        (TLS, "Example Gateway", "Example Gateway 1.0", {}, Basis.VERSION_ONLY),
        (
            TLS,
            "example gateway",
            "1.1.9",
            {"legacy_tls_enabled": True},
            Basis.CONFIGURATION,
        ),
        (
            TLS,
            "Example Gateway",
            "1.0",
            {"legacy_tls_enabled": False},
            Basis.NOT_AFFECTED,
        ),
        (
            TLS,
            "Example Gateway",
            "1.2",
            {"legacy_tls_enabled": True},
            Basis.NOT_AFFECTED,
        ),
        (TLS, "Example Gateway", "0.9", {}, Basis.NOT_AFFECTED),
        (TLS, "Other Product", "1.0", {"legacy_tls_enabled": True}, Basis.NOT_AFFECTED),
        (
            TLS,
            "Example Gateway",
            None,
            {"legacy_tls_enabled": True},
            Basis.UNKNOWN_VERSION,
        ),
        (TLS, None, "1.0", {}, Basis.UNKNOWN_VERSION),
        (TLS, "Example Gateway", "1.0-beta+custom", {}, Basis.UNKNOWN_VERSION),
        (OLD, "Example Gateway", "0.5", {}, Basis.VERSION_ONLY),
        (OLD, "Example Gateway", "1.0", {}, Basis.NOT_AFFECTED),
    ],
)
def test_assessment_is_conservative(advisory, product, version, configuration, basis):
    assert (
        assess(advisory, product=product, version=version, configuration=configuration)
        is basis
    )


def test_version_parsing():
    assert parse_version("1.0") == (1, 0, 0, 0)
    assert parse_version("Example Gateway 1.2.3") == (1, 2, 3, 0)
    assert parse_version("1.0rc1") is None
    assert parse_version("") is None


@pytest.mark.parametrize(
    "banner",
    [
        "1.0 build 5",  # Two numbers: which one is the version?
        "1.0.2k-fips",  # Vendor build.
        "7.4p1 Debian-10+deb9u7",  # Distribution backport.
        "2.4.6-97.el7",  # Enterprise Linux backport.
        "1.0-3ubuntu0.2",
        "1.0 (backport)",
        "1.0~rc1",
        "2.4.57 (Debian)",  # Distribution builds may carry backported fixes.
        "2.4.6 (Red Hat Enterprise Linux)",
        "7.4 (CentOS)",
    ],
)
def test_backported_and_ambiguous_versions_are_unknown(banner):
    """P-06: a number that may not mean what it says never decides an advisory."""
    assert parse_version(banner) is None
    assert (
        assess(
            TLS,
            product="Example Gateway",
            version=banner,
            configuration={"legacy_tls_enabled": True},
        )
        is Basis.UNKNOWN_VERSION
    )


@pytest.mark.parametrize(
    ("observed", "basis"),
    [
        ("true", Basis.CONFIGURATION),
        ("Enabled", Basis.CONFIGURATION),
        ("off", Basis.NOT_AFFECTED),  # The feature is disabled: not affected.
        (False, Basis.NOT_AFFECTED),
        ("partially", Basis.VERSION_ONLY),  # Unclear: never a contradiction.
        (None, Basis.VERSION_ONLY),
    ],
)
def test_disabled_features_and_unclear_configuration(observed, basis):
    """P-06: a stated "true" is not a contradiction of True, and an unreadable value
    keeps the match version-only (never confirmable, never dismissed)."""
    assert (
        assess(
            TLS,
            product="Example Gateway",
            version="1.0",
            configuration={"legacy_tls_enabled": observed},
        )
        is basis
    )


def test_a_version_only_match_is_never_confirmable():
    from packages.domain.advisories import CONFIRMABLE

    assert CONFIRMABLE == {Basis.CONFIGURATION}
    assert Basis.VERSION_ONLY not in CONFIRMABLE
    assert Basis.UNKNOWN_VERSION not in CONFIRMABLE
