"""Advisory applicability. A version match alone never makes an advisory applicable.

basis:
  version_only      version is in an affected range, configuration not shown
  configuration     version in range and every required configuration value observed
  not_affected      version outside every affected range, or configuration contradicts
  unknown_version   no usable version evidence
"""

import json
import re
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

VERSION = re.compile(r"^\d+(?:\.\d+){0,3}$")


class Basis(StrEnum):
    VERSION_ONLY = "version_only"
    CONFIGURATION = "configuration"
    NOT_AFFECTED = "not_affected"
    UNKNOWN_VERSION = "unknown_version"


CONFIRMABLE = frozenset({Basis.CONFIGURATION})


class Range(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    introduced: Annotated[str, StringConstraints(pattern=VERSION.pattern)]
    fixed: Annotated[str, StringConstraints(pattern=VERSION.pattern)] | None = None


class Advisory(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,8}-\d{4}-\d{4,7}$")]
    version: Annotated[str, StringConstraints(min_length=1, max_length=16)]
    title: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    product: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    affected: Annotated[tuple[Range, ...], Field(min_length=1)]
    requires_configuration: dict[str, bool | str | int]
    cwe: Annotated[str, StringConstraints(pattern=r"^CWE-\d{1,5}$")] | None = None


# Distribution and vendor builds that may carry backported fixes: the upstream
# number no longer says whether the fix is in (P-06).
BACKPORT = re.compile(
    r"(deb\d|debian|ubuntu|red ?hat|rhel|centos|rocky|almalinux|oracle linux|"
    r"alpine|el\d|\.el|fc\d|fedora|amzn|amazon linux|suse|sles|fips|backport|"
    r"\+|~|p\d|-\d)",
    re.IGNORECASE,
)
NUMBERED = re.compile(r"\d")


def parse_version(value: str | None) -> tuple[int, ...] | None:
    """The single upstream version a banner states, or None when that is unclear.

    Conservative (P-06): a backport marker, more than one numbered token ("1.0 build
    5") or any token that is not a plain version makes the version unknown, so the
    advisory is never decided from a number that may not mean what it says.
    """
    if value is None:
        return None
    if BACKPORT.search(value):
        return None
    numbered = [token for token in value.split() if NUMBERED.search(token)]
    if len(numbered) != 1 or not VERSION.fullmatch(numbered[0]):
        return None
    parts = tuple(int(part) for part in numbered[0].split("."))
    return parts + (0,) * (4 - len(parts))


TRUE_WORDS = frozenset({"true", "yes", "on", "enabled", "1"})
FALSE_WORDS = frozenset({"false", "no", "off", "disabled", "0"})


def _same(observed: Any, required: bool | str | int) -> bool | None:
    """Whether an observed configuration value equals the required one; None when
    the observed value cannot be compared (unknown, never a contradiction)."""
    if isinstance(required, bool):
        if isinstance(observed, bool):
            return observed is required
        word = str(observed).strip().casefold()
        if word in TRUE_WORDS:
            return required is True
        if word in FALSE_WORDS:
            return required is False
        return None
    if isinstance(observed, bool):
        return None
    if isinstance(required, int):
        try:
            return int(str(observed).strip()) == required
        except ValueError:
            return None
    return str(observed).strip().casefold() == str(required).strip().casefold()


def _in_range(version: tuple[int, ...], item: Range) -> bool:
    low = parse_version(item.introduced)
    high = parse_version(item.fixed) if item.fixed else None
    assert low is not None
    return version >= low and (high is None or version < high)


def assess(
    advisory: Advisory,
    *,
    product: str | None,
    version: str | None,
    configuration: dict[str, Any],
) -> Basis:
    """Decide the basis from normalized evidence only. Deterministic and conservative."""
    parsed = parse_version(version)
    if product is None or parsed is None:
        return Basis.UNKNOWN_VERSION
    if product.strip().casefold() != advisory.product.casefold():
        return Basis.NOT_AFFECTED
    if not any(_in_range(parsed, item) for item in advisory.affected):
        return Basis.NOT_AFFECTED
    required = advisory.requires_configuration
    if not required:
        # Nothing beyond the version can be checked: still only a version match.
        return Basis.VERSION_ONLY
    verdicts = [
        _same(configuration[key], value) if key in configuration else None
        for key, value in required.items()
    ]
    if any(verdict is False for verdict in verdicts):
        return Basis.NOT_AFFECTED  # A required feature is observed disabled.
    if all(verdict is True for verdict in verdicts):
        return Basis.CONFIGURATION
    return Basis.VERSION_ONLY  # Some required configuration is not shown.


def load_advisories(path: Path) -> dict[str, Advisory]:
    document = json.loads(path.read_text())
    advisories = [Advisory.model_validate(item) for item in document["advisories"]]
    return {advisory.id: advisory for advisory in advisories}
