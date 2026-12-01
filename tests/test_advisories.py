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
