"""The interface an external reporting tool must offer for draft exports (M6-16).

A real SysReptor client implements this once its API and template are verified
against a deployment (M6-14, blocked on the owner). `MemoryRemote` is an in-process
stand-in for tests and dry environments; it can lose responses and accept analyst
edits, which is what the reconciliation logic must survive.
"""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class RemoteFinding:
    id: str
    payload: dict[str, Any]


def payload_hash(payload: dict[str, Any]) -> str:
    text = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class RemoteError(Exception):
    """The remote did not answer; nothing is assumed about what it did."""


class RemoteReports(Protocol):
    def find_by_marker(self, project: str, finding_id: str) -> RemoteFinding | None: ...

    def create(self, project: str, payload: dict[str, Any]) -> RemoteFinding: ...

    def get(self, project: str, remote_id: str) -> RemoteFinding | None: ...

    def update(
        self, project: str, remote_id: str, payload: dict[str, Any]
    ) -> RemoteFinding: ...


@dataclass
class MemoryRemote:
    """Draft findings per project, looked up by their `pn_finding_id` field."""

    projects: dict[str, dict[str, RemoteFinding]] = field(default_factory=dict)
    # Lose the response of the next N creates (the remote still creates them).
    lose_next_create: int = 0
    # Time out the next N creates after committing them, as a raw transport error
    # (TimeoutError) rather than RemoteError: what a real HTTP client may raise.
    timeout_next_create: int = 0
    calls: list[str] = field(default_factory=list)

    def find_by_marker(self, project: str, finding_id: str) -> RemoteFinding | None:
        self.calls.append("find")
        for item in self.projects.get(project, {}).values():
            if item.payload.get("pn_finding_id") == finding_id:
                return item
        return None

    def create(self, project: str, payload: dict[str, Any]) -> RemoteFinding:
        self.calls.append("create")
        items = self.projects.setdefault(project, {})
        made = RemoteFinding(f"r{len(items) + 1}", dict(payload))
        items[made.id] = made
        if self.lose_next_create:
            self.lose_next_create -= 1
            raise RemoteError("response lost")
        if self.timeout_next_create:
            self.timeout_next_create -= 1
            raise TimeoutError("read timed out")
        return made

    def get(self, project: str, remote_id: str) -> RemoteFinding | None:
        self.calls.append("get")
        return self.projects.get(project, {}).get(remote_id)

    def update(
        self, project: str, remote_id: str, payload: dict[str, Any]
    ) -> RemoteFinding:
        self.calls.append("update")
        made = RemoteFinding(remote_id, dict(payload))
        self.projects[project][remote_id] = made
        return made

    def edit(self, project: str, remote_id: str, **changes: Any) -> None:
        """An analyst's change on the remote side."""
        item = self.projects[project][remote_id]
        self.projects[project][remote_id] = RemoteFinding(
            remote_id, {**item.payload, **changes}
        )
