from uuid import uuid4

import pytest
from pydantic import ValidationError

from packages.agent.coordinator import (
    TracingEnabled,
    refuse_external_tracing,
    thread_id,
)
from packages.agent.state import checked


def base(**changes):
    value = {
        "org_id": str(uuid4()),
        "engagement_id": str(uuid4()),
        "run_id": str(uuid4()),
        "actor_id": str(uuid4()),
        "catalog_sha256": "a" * 64,
    }
    value.update(changes)
    return value


def test_state_defaults_and_references():
    state = checked(base(task_ids=[str(uuid4())]))
    assert state["steps"] == 0 and state["phase"] == "load"
    assert state["stop_reason"] is None and len(state["task_ids"]) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"evidence": "220 ExampleSSH banner"},  # raw content has no field
        {"task_ids": ["not-a-uuid"]},
        {"task_ids": [str(uuid4()).upper()]},
        {"stop_reason": "Free text from a model"},
        {"phase": "x" * 41},
        {"catalog_sha256": "short"},
        {"scope_revision": 0},
        {"steps": "1"},
        {"task_ids": [str(uuid4())] * 2001},
    ],
)
def test_state_refuses_anything_but_references(changes):
    with pytest.raises(ValidationError):
        checked(base(**changes))


def test_thread_names_carry_the_tenant():
    org, run = uuid4(), uuid4()
    assert thread_id(org, run) == f"{org}:{run}"


@pytest.mark.parametrize("name", ["LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"])
def test_external_tracing_is_refused(monkeypatch, name):
    for other in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        monkeypatch.delenv(other, raising=False)
    refuse_external_tracing()
    monkeypatch.setenv(name, "false")
    refuse_external_tracing()
    monkeypatch.setenv(name, "true")
    with pytest.raises(TracingEnabled):
        refuse_external_tracing()
