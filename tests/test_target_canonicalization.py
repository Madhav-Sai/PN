import socket

import pytest

from packages.domain.targets import Target, TargetKind, canonicalize_target


@pytest.mark.parametrize(
    ("original", "kind", "expected"),
    [
        ("192.0.2.10", TargetKind.IP, "192.0.2.10"),
        ("2001:0DB8:0:0::10", TargetKind.IP, "2001:db8::10"),
        ("192.0.2.0/24", TargetKind.CIDR, "192.0.2.0/24"),
        ("2001:0DB8:0000::/48", TargetKind.CIDR, "2001:db8::/48"),
        ("Review.Example.Test.", TargetKind.HOSTNAME, "review.example.test"),
        ("bücher.example", TargetKind.HOSTNAME, "xn--bcher-kva.example"),
        (
            "HTTPS://Review.Example.Test:443",
            TargetKind.URL,
            "https://review.example.test/",
        ),
        ("http://192.0.2.10:8080/a", TargetKind.URL, "http://192.0.2.10:8080/a"),
        (
            "https://[2001:0DB8::10]:8443/path",
            TargetKind.URL,
            "https://[2001:db8::10]:8443/path",
        ),
        (
            "https://review.example.test/item%20name?q=b%2fa",
            TargetKind.URL,
            "https://review.example.test/item%20name?q=b%2Fa",
        ),
    ],
)
def test_target_normalization_is_idempotent(original, kind, expected):
    target = canonicalize_target(original)
    assert target == Target(kind, expected)
    assert canonicalize_target(target.value) == target


@pytest.mark.parametrize(
    "value",
    [
        "",
        " ",
        "192.0.2.10/24",
        "192.0.2.0/255.255.255.0",
        "2001:db8::/032",
        "0300.0.2.10",
        "0xc0.0x0.0x2.0xa",
        "3221225994",
        "::ffff:192.0.2.10",
        "::ffff:192.0.2.0/120",
        "fe80::1%eth0",
        "review",
        "review..example.test",
        "https://review.example.test:0/",
        "https://review.example.test:65536/",
        "https://review.example.test:/",
        "https://user:placeholder@review.example.test/",
        "https://[2001:db8::10]extra/",
        "https://review.example.test/path#part",
        "https://review.example.test/./item",
        "https://review.example.test/item%2fname",
        "https://review.example.test/invalid%zz",
        "https://review.example.test/item|name",
        "https://review.example.test/?",
        "https://review.example.test//item",
        "ssh://review.example.test/",
        "https://review.example.test/item\nname",
    ],
)
def test_invalid_or_ambiguous_target_is_rejected(value):
    with pytest.raises(ValueError):
        canonicalize_target(value)


def test_parsing_does_not_resolve_hostname(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("target parsing accessed DNS")

    monkeypatch.setattr(socket, "getaddrinfo", deny)
    assert canonicalize_target("review.example.test").kind == TargetKind.HOSTNAME
