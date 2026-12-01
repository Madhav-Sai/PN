"""A deterministic provider for CI and offline development. It never touches the network."""

import hashlib
import json
from collections import deque
from collections.abc import Iterable

from packages.ai.contracts import (
    FinishReason,
    ModelRequest,
    ModelResponse,
    ProviderError,
    Usage,
    estimate_tokens,
)


class MockProvider:
    """Answers from a script of responses, else a fixed, schema-shaped default per task.

    The same request always produces the same response, so tests are reproducible.
    """

    name = "mock"
    local = True

    def __init__(self, script: Iterable[str | Exception] = ()) -> None:
        self.script: deque[str | Exception] = deque(script)
        self.requests: list[ModelRequest] = []

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        if self.script:
            item = self.script.popleft()
            if isinstance(item, Exception):
                raise ProviderError(str(item)) from item
            text = item
        else:
            text = json.dumps(self.default(request), sort_keys=True)
        output_tokens = max(1, len(text) // 3)
        finish = FinishReason.STOP
        if output_tokens > request.max_output_tokens:
            text, finish = text[: request.max_output_tokens * 3], FinishReason.LENGTH
            output_tokens = request.max_output_tokens
        return ModelResponse(
            finish_reason=finish,
            text=text,
            usage=Usage(
                provider=self.name,
                model="mock-deterministic-1",
                local=True,
                input_tokens=estimate_tokens(request),
                output_tokens=output_tokens,
                latency_ms=0,
            ),
        )

    @staticmethod
    def default(request: ModelRequest) -> dict[str, object]:
        digest = hashlib.sha256(request.model_dump_json().encode()).hexdigest()[:12]
        return {
            "task": request.task.value,
            "summary": f"Deterministic mock response {digest}.",
            "proposals": [],
            "uncertainty": "unknown",
        }
