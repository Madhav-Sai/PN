"""Choose a provider for a request, or fall back to rule-only operation.

The system must work with no model at all. A local failure never triggers a cloud
request: cloud use needs an enabled cloud provider, approval for this request and
non-restricted data, and is only considered when no local provider is configured.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from packages.ai.contracts import (
    FinishReason,
    ModelRequest,
    ModelResponse,
    Provider,
    ProviderError,
    Usage,
)
from packages.ai.outbound import OutboundPolicy, prepare_outbound


class Mode(StrEnum):
    MODEL = "model"
    RULE_ONLY = "rule_only"


@dataclass(frozen=True)
class Routed:
    mode: Mode
    reason: str
    provider: str | None = None
    response: ModelResponse | None = None
    # What the provider reported spending, kept even when its answer was not used
    # (cut off, timed out, errored), so usage and cost are never under-recorded.
    usage: Usage | None = None

    @property
    def degraded(self) -> bool:
        return self.mode is Mode.RULE_ONLY


class CircuitBreaker:
    """Stop calling a provider that keeps failing (H-01).

    After `threshold` consecutive failures the circuit opens: requests get rule-only
    at once instead of each waiting out the provider's timeout. After `cooldown`
    seconds one trial request goes through; success closes the circuit, failure
    reopens it for another cooldown.
    """

    def __init__(
        self,
        threshold: int = 3,
        cooldown: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.threshold = threshold
        self.cooldown = cooldown
        self.clock = clock
        self.failures = 0
        self.opened_at: float | None = None
        self.trial = False
        self.lock = threading.Lock()

    def allow(self) -> bool:
        with self.lock:
            if self.opened_at is None:
                return True
            if self.trial or self.clock() - self.opened_at < self.cooldown:
                return False
            self.trial = True  # Half-open: exactly one request tries the provider.
            return True

    def record(self, ok: bool) -> None:
        with self.lock:
            self.trial = False
            if ok:
                self.failures, self.opened_at = 0, None
                return
            self.failures += 1
            if self.opened_at is not None or self.failures >= self.threshold:
                self.opened_at = self.clock()

    @property
    def open(self) -> bool:
        with self.lock:
            return self.opened_at is not None


class ModelRouter:
    @property
    def cloud(self) -> "Provider | None":
        return self._cloud

    @property
    def cloud_enabled(self) -> bool:
        return self._cloud_enabled

    def __init__(
        self,
        local: Provider | None = None,
        cloud: Provider | None = None,
        *,
        cloud_enabled: bool = False,
        breaker: CircuitBreaker | None = None,
    ) -> None:
        if local is not None and not local.local:
            raise ValueError("the local slot needs a local provider")
        if cloud is not None and cloud.local:
            raise ValueError("the cloud slot needs a remote provider")
        self.local = local
        # Fixed at construction (P-10 review): no later code can add a cloud slot.
        self._cloud = cloud
        self._cloud_enabled = cloud_enabled and cloud is not None
        self.breaker = breaker or CircuitBreaker()

    def run(
        self,
        request: ModelRequest,
        *,
        cloud_approved: bool = False,
        policy: OutboundPolicy | None = None,
        approved_digest: str | None = None,
    ) -> Routed:
        if self.local is not None:
            return self._attempt(self.local, request)
        if (
            self.cloud is not None
            and self.cloud_enabled
            and cloud_approved
            and request.classification != "restricted"
        ):
            decision = prepare_outbound(
                request, policy or OutboundPolicy(), approved_digest=approved_digest
            )
            if not decision.allowed or decision.request is None:
                return Routed(Mode.RULE_ONLY, decision.reasons[0])
            return self._attempt(self.cloud, decision.request)
        reason = "no_provider"
        if self.cloud is not None and request.classification == "restricted":
            reason = "restricted_data"
        elif self.cloud is not None and not cloud_approved:
            reason = "cloud_not_approved"
        return Routed(Mode.RULE_ONLY, reason)

    def _attempt(self, provider: Provider, request: ModelRequest) -> Routed:
        if not self.breaker.allow():
            return Routed(
                Mode.RULE_ONLY, f"{provider.name}_circuit_open", provider.name
            )
        try:
            response = provider.complete(request)
        except ProviderError:
            self.breaker.record(False)
            return Routed(Mode.RULE_ONLY, f"{provider.name}_unavailable", provider.name)
        except BaseException:
            self.breaker.record(False)  # Never leave a trial request outstanding.
            raise
        # A reachable provider that answered (even cut off) is not a failure.
        self.breaker.record(True)
        if response.finish_reason is not FinishReason.STOP:
            return Routed(
                Mode.RULE_ONLY,
                f"{provider.name}_{response.finish_reason.value}",
                provider.name,
                usage=response.usage,
            )
        return Routed(Mode.MODEL, "ok", provider.name, response, response.usage)
