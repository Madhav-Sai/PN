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


def parse_version(value: str | None) -> tuple[int, ...] | None:
    if value is None:
        return None
    token = value.strip().split()[-1] if value.strip() else ""
    if not VERSION.fullmatch(token):
        return None
    parts = tuple(int(part) for part in token.split("."))
    return parts + (0,) * (4 - len(parts))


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
    if any(
        key in configuration and configuration[key] != value
        for key, value in required.items()
    ):
        return Basis.NOT_AFFECTED
    if all(configuration.get(key) == value for key, value in required.items()):
        return Basis.CONFIGURATION
    return Basis.VERSION_ONLY


def load_advisories(path: Path) -> dict[str, Advisory]:
    document = json.loads(path.read_text())
    advisories = [Advisory.model_validate(item) for item in document["advisories"]]
    return {advisory.id: advisory for advisory in advisories}
