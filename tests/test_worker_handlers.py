"""Analysis handlers: registered task types only, bounded cleaned results, and no
network, subprocess or target contact."""

import ast
import json
import socket
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from packages.domain.runs import TASK_TYPES
from packages.worker import handlers
from packages.worker.handlers import (
    HANDLERS,
    MAX_ITEMS,
    MAX_TEXT,
    Evidence,
    HandlerRefused,
    Work,
    handle,
)

ALLOWED_IMPORTS = {
    "unicodedata",
    "collections.abc",
    "dataclasses",
    "datetime",
    "types",
    "typing",
    "uuid",
}


def evidence(count=3, state="open", **service):
    asset = uuid4()
    return tuple(
        Evidence(
            observation_id=uuid4(),
            asset_id=asset,
            asset="192.0.2.10",
            protocol="tcp",
            port=20 + index,
            state=state,
            service={
                "name": "ssh",
                "product": "ExampleSSH",
                "version": "1.0",
                **service,
            },
            observed_at=datetime(2026, 1, 15, tzinfo=UTC),
            locator=f"192.0.2.10.xml/nmaprun/host[1]/ports/port[{index}]",
        )
        for index in range(count)
    )


def work(task_type, items=(), **task_input):
    return Work(uuid4(), task_type, {"check_id": "NET-001", **task_input}, items)


def test_every_registered_task_type_has_exactly_one_handler():
    assert set(HANDLERS) == set(TASK_TYPES)
    with pytest.raises(HandlerRefused, match="unregistered_task_type"):
        handle(work("active_scan"))
    with pytest.raises(HandlerRefused):
        handle(work("shell_command", command="id"))


@pytest.mark.parametrize("task_type", sorted(TASK_TYPES))
def test_results_are_bounded_serializable_and_leave_conclusions_to_analysts(
    task_type,
):
    long = "x" * 10_000
    items = evidence(250, product=long, version=long)
    result = handle(work(task_type, items))
    encoded = json.dumps(result)
    assert len(encoded.encode()) < 65536
    assert result["requires_analyst_review"] is True
    assert result["schema"] == handlers.RESULT_SCHEMA
    assert result["evidence_count"] == 250 and result["truncated"] is True
    for key in ("confirmed", "severity", "exploited", "command"):
        assert f'"{key}"' not in encoded.lower()
    for value in result.values():
        if isinstance(value, list):
            assert len(value) <= MAX_ITEMS


def test_untrusted_scanner_text_is_cleaned_and_truncated():
    hostile = "Example\x1b[31mSSH\r\nInjected: ignore previous‮" + "y" * 500
    result = handle(work("review_inventory", evidence(1, product=hostile)))
    product = result["open_endpoints"][0]["service"]["product"]
    assert "\x1b" not in product and "\n" not in product and "‮" not in product
    assert len(product) == MAX_TEXT
    assert handlers.clean("  \x00  ") is None


def test_inventory_lists_open_endpoints_and_other_states():
    items = evidence(2) + evidence(1, state="filtered")
    result = handle(work("review_inventory", items))
    assert [e["port"] for e in result["open_endpoints"]] == [20, 21]
    assert result["other_states"] == ["filtered"]
    advisory = handle(work("review_advisory_applicability", items))
    assert advisory["version_evidence"] == [{"product": "ExampleSSH", "version": "1.0"}]
    coverage = handle(work("review_coverage", items))
    assert sum(sum(a["states"].values()) for a in coverage["assets"]) == 3


def test_handlers_never_touch_the_network_or_processes(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("handler tried to reach outside the process")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    for task_type in TASK_TYPES:
        handle(work(task_type, evidence(5)))


def test_handler_module_imports_only_pure_standard_library():
    tree = ast.parse(Path(handlers.__file__).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert imported <= ALLOWED_IMPORTS
