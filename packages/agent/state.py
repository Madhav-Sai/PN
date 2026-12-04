"""The coordinator's checkpointed state: domain references only.

Everything a checkpoint holds is an identifier, a hash, a counter or a short fixed
reason code. Evidence, artifacts, model text and scope rules stay in their own
tables and are re-read (and re-authorized) by each step.
"""

from collections.abc import Mapping
from typing import Annotated, Any, TypedDict, cast

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_TASK_REFS = 2_000

type Ref = Annotated[
    str,
    StringConstraints(
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
    ),
]
type Code = Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}(:[a-z_]{1,40})?$")]


class GraphState(TypedDict, total=False):
    org_id: str
    engagement_id: str
    run_id: str
    actor_id: str
    catalog_sha256: str
    scope_revision: int | None
    task_ids: list[str]
    awaiting: list[str]
    steps: int
    deadline: int
    phase: str
    stop_reason: str | None
    # H-04: tasks still waiting for admission, and a digest of the last step's
    # outcome, so a step that changes nothing is recognised as a loop.
    pending: int
    fingerprint: str


class CheckedState(BaseModel):
    """Validation of GraphState; anything else (raw text, blobs, rules) is refused."""

    model_config = ConfigDict(extra="forbid", strict=True)

    org_id: Ref
    engagement_id: Ref
    run_id: Ref
    actor_id: Ref
    catalog_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    scope_revision: Annotated[int, Field(ge=1)] | None = None
    task_ids: Annotated[list[Ref], Field(max_length=MAX_TASK_REFS)] = []
    awaiting: Annotated[list[Ref], Field(max_length=MAX_TASK_REFS)] = []
    steps: Annotated[int, Field(ge=0, le=1_000)] = 0
    # Wall-clock limit for the run's own work, epoch seconds; 0 means not started.
    deadline: Annotated[int, Field(ge=0)] = 0
    phase: Code = "load"
    stop_reason: Code | None = None
    pending: Annotated[int, Field(ge=0, le=MAX_TASK_REFS)] = 0
    fingerprint: Annotated[str, StringConstraints(pattern=r"^([0-9a-f]{64})?$")] = ""


def checked(state: Mapping[str, Any]) -> GraphState:
    return cast(GraphState, CheckedState.model_validate(dict(state)).model_dump())
