"""Checks for a realistic evaluation dataset (P-12).

    python -m packages.ai.dataset fixtures/eval-dataset/example-v1

A dataset is a directory with `manifest.json`. It may hold only evidence that a
client consented to for evaluation, de-identified, and labelled by people other
than the evidence's author. The check refuses the dataset when:

* the dataset is empty;
* an item's source has no consent record for evaluation, or the consent expired;
* an item is not marked de-identified, or any of its text still holds a secret or
  an identifier (email, domain account, non-documentation IP address, real host
  name, or a client name listed in `client_terms`);
* its `content_sha256` does not match its excerpt;
* it has no author, fewer than two labels from distinct labellers, its author among
  them (compared case- and space-insensitively), or a label other than finding /
  not_finding, or a missing stratum;
* development and test share content, an asset family or the same text apart
  from case and spacing (closer paraphrases are not detected);
* a stratum value (platform, severity, evidence quality) seen in development is
  missing from test, so results could not be reported per stratum.

It reports counts per split and stratum and the labellers' agreement (Cohen's
kappa), which P-13 reports next to precision and recall. The real dataset comes
from the owner (consented client evidence); `example-v1` is synthetic.
"""

import hashlib
import ipaddress
import json
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.domain.redaction import redact_text

STRATA = ("platform", "severity", "evidence_quality")
SPLITS = ("development", "test")
LABELS = frozenset({"finding", "not_finding"})
# Identifiers that must not survive de-identification (review of P-12). The
# redactor only finds secrets; these find people, hosts and networks. Reserved
# documentation names and addresses are allowed.
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
DOMAIN_USER = re.compile(r"\b[A-Za-z0-9-]+\\[A-Za-z0-9._-]+")
HOSTNAME = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b", re.IGNORECASE)
IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b[0-9a-f:]*:[0-9a-f:]+\b", re.I)
RESERVED_SUFFIXES = (
    ".test",
    ".example",
    ".invalid",
    ".localhost",
    "example.com",
    "example.org",
    "example.net",
)
# Dotted words that are file names or code, not hosts (fewer false refusals).
NOT_HOSTS = re.compile(
    r"\.(conf|config|cfg|ini|html?|xml|json|ya?ml|txt|log|js|ts|py|php|aspx?|jsp|"
    r"sh|ps1|exe|dll|so|jar|class|lang|java|io|util)(\.|$)|^asp\.net$",
    re.IGNORECASE,
)
DOCUMENTATION = [
    ipaddress.ip_network(n)
    for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")
]


def _normal(text: str) -> str:
    return " ".join(text.casefold().split())


def _identifiers(text: str, client_terms: list[str]) -> list[str]:
    """Names of the kinds of identifier found, never the values themselves."""
    kinds = []
    if EMAIL.search(text):
        kinds.append("email address")
    if DOMAIN_USER.search(text):
        kinds.append("domain account")
    for match in IP.finditer(text):
        try:
            address = ipaddress.ip_address(match.group(0))
        except ValueError:
            continue
        if address.is_loopback or address.is_unspecified:
            continue
        if not any(address in network for network in DOCUMENTATION):
            kinds.append("IP address")
            break
    for match in HOSTNAME.finditer(text):
        name = match.group(0).casefold()
        if (
            not name.endswith(RESERVED_SUFFIXES)
            and not re.fullmatch(r"[\d.]+", name)
            and not NOT_HOSTS.search(name)
        ):
            kinds.append("host name")
            break
    lowered = _normal(text)
    if any(_normal(term) and _normal(term) in lowered for term in client_terms):
        kinds.append("client name")
    return kinds


def _strings(value: Any) -> list[str]:
    """Every string in a value, however nested (re-review: nested fields count)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def labels_by_two(item: dict[str, Any]) -> tuple[str, str, str, str] | None:
    """The first two labels from distinct labellers: (labeller, label, labeller,
    label). Labels from the same labeller never count as agreement."""
    seen: dict[str, str] = {}
    for label in item.get("labels", []):
        who = str(label.get("labeller", "")).strip().casefold()
        if who and who not in seen:
            seen[who] = str(label.get("label"))
        if len(seen) == 2:
            (a, la), (b, lb) = seen.items()
            return a, la, b, lb
    return None


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's kappa for two labellers; None when undefined."""
    if not pairs:
        return None
    total = len(pairs)
    observed = sum(1 for a, b in pairs if a == b) / total
    first = Counter(a for a, _ in pairs)
    second = Counter(b for _, b in pairs)
    expected = sum(first[k] * second[k] for k in set(first) | set(second)) / (
        total * total
    )
    if expected == 1:
        return None
    return round((observed - expected) / (1 - expected), 3)


def check(manifest: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    problems: list[str] = []
    consent = {c.get("source_id"): c for c in manifest.get("consent", [])}
    client_terms = [str(t) for t in manifest.get("client_terms", [])]
    items = manifest.get("items", [])
    if not items:
        problems.append("the dataset has no items")
    if not client_terms and manifest.get("synthetic") is not True:
        problems.append(
            "client_terms must list the client names to look for (real datasets)"
        )
    for record in manifest.get("consent", []):
        for kind in _identifiers(" ".join(_strings(record)), client_terms):
            problems.append(f"consent {record.get('source_id')}: contains a {kind}")
    seen: dict[str, dict[str, set[str]]] = {
        split: {"sha": set(), "family": set(), "text": set()} for split in SPLITS
    }
    strata: dict[str, dict[str, Counter[str]]] = {
        split: {name: Counter() for name in STRATA} for split in SPLITS
    }
    pairs: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for item in items:
        where = f"item {item.get('id')}"
        split = item.get("split")
        if split not in SPLITS:
            problems.append(f"{where}: split must be development or test")
            continue
        record = consent.get(item.get("source_id"))
        if record is None:
            problems.append(f"{where}: no consent for source {item.get('source_id')}")
        else:
            try:
                expires = datetime.fromisoformat(str(record.get("expires_at")))
                if expires.tzinfo is None:
                    raise ValueError
            except ValueError:
                problems.append(f"{where}: consent expiry is not a time with a zone")
            else:
                if expires <= now:
                    problems.append(
                        f"{where}: consent for {item['source_id']} has expired"
                    )
            if not re.fullmatch(
                r"evaluation( only)?", str(record.get("scope", "")).strip().casefold()
            ):
                problems.append(f"{where}: consent does not cover evaluation")
        if item.get("deidentified") is not True:
            problems.append(f"{where}: not marked de-identified")
        excerpt = str(item.get("excerpt", ""))
        texts = " ".join(
            _strings({k: v for k, v in item.items() if k != "content_sha256"})
        )
        if redact_text(texts).hits:
            problems.append(f"{where}: still contains a secret")
        for kind in _identifiers(texts, client_terms):
            problems.append(f"{where}: still contains a {kind}")
        if item.get("content_sha256") != hashlib.sha256(excerpt.encode()).hexdigest():
            problems.append(f"{where}: content_sha256 does not match the excerpt")
        author = str(item.get("authored_by", "")).strip().casefold()
        if not author:
            problems.append(f"{where}: no author recorded")
        labellers = {
            str(label.get("labeller", "")).strip().casefold()
            for label in item.get("labels", [])
        } - {""}
        if len(labellers) < 2:
            problems.append(f"{where}: needs two labels from different labellers")
        if author and author in labellers:
            problems.append(f"{where}: labelled by its own author")
        if any(label.get("label") not in LABELS for label in item.get("labels", [])):
            problems.append(f"{where}: labels must be finding or not_finding")
        two = labels_by_two(item)
        if two:
            a, la, b, lb = two
            first, second = sorted((a, b))
            ordered = (la, lb) if a == first else (lb, la)
            pairs.setdefault((first, second), []).append(ordered)
        seen[split]["sha"].add(str(item.get("content_sha256", "")))
        seen[split]["family"].add(str(item.get("family", "")))
        seen[split]["text"].add(_normal(excerpt))
        for name in STRATA:
            if not item.get(name):
                problems.append(f"{where}: missing stratum {name}")
            strata[split][name][str(item.get(name))] += 1
    for field, what in (
        ("sha", "content"),
        ("family", "family"),
        ("text", "near-duplicate text"),
    ):
        shared = seen["development"][field] & seen["test"][field]
        if shared:
            problems.append(f"train/test overlap by {what}: {len(shared)} item(s)")
    for name in STRATA:
        missing = set(strata["development"][name]) - set(strata["test"][name])
        if missing:
            problems.append(f"test split lacks {name}: {sorted(missing)}")
    return {
        "dataset": manifest.get("dataset"),
        "version": manifest.get("version"),
        # Self-declared: it waives client_terms, so the report always shows it.
        "synthetic": manifest.get("synthetic") is True,
        "items": {split: sum(strata[split]["platform"].values()) for split in SPLITS},
        "strata": {
            split: {name: dict(counter) for name, counter in strata[split].items()}
            for split in SPLITS
        },
        # Cohen's kappa per pair of labellers; pairs are never pooled.
        "labeller_agreement_kappa": {
            f"{a} / {b}": kappa(values) for (a, b), values in sorted(pairs.items())
        },
        "problems": problems,
        "passed": not problems,
    }


def main(argv: list[str]) -> int:
    directory = Path(argv[0])
    result = check(json.loads((directory / "manifest.json").read_text()))
    print(json.dumps(result, indent=1, sort_keys=True))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
