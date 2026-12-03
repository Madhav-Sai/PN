"""Choose a provider for a request, or fall back to rule-only operation.

The system must work with no model at all. A local failure never triggers a cloud
request: cloud use needs an enabled cloud provider, approval for this request and
non-restricted data, and is only considered when no local provider is configured.
"""

from dataclasses import dataclass
from enum import StrEnum

from packages.ai.contracts import (
    MAX_INPUT_TOKENS,
    MAX_MESSAGES,
    FinishReason,
    ModelRequest,
    ModelResponse,
    Provider,
    ProviderError,
    Usage,
    input_budget_bound,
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
    attempted_usage: Usage | None = None

    @property
    def usage(self) -> Usage | None:
        return (
            self.response.usage if self.response is not None else self.attempted_usage
        )

    @property
    def degraded(self) -> bool:
        return self.mode is Mode.RULE_ONLY


class ModelRouter:
    def __init__(
        self,
        local: Provider | None = None,
        cloud: Provider | None = None,
        *,
        cloud_enabled: bool = False,
    ) -> None:
        if local is not None and not local.local:
            raise ValueError("the local slot needs a local provider")
        if cloud is not None and cloud.local:
            raise ValueError("the cloud slot needs a remote provider")
        self.local = local
        self.cloud = cloud
        self.cloud_enabled = cloud_enabled and cloud is not None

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

    @staticmethod
    def _attempt(provider: Provider, request: ModelRequest) -> Routed:
        # A repair or redaction may have changed the messages since validation.
        if (
            input_budget_bound(request) > MAX_INPUT_TOKENS
            or len(request.messages) > MAX_MESSAGES
        ):
            return Routed(Mode.RULE_ONLY, "model_input_limit")
        try:
            response = provider.complete(request)
        except ProviderError:
            return Routed(Mode.RULE_ONLY, f"{provider.name}_unavailable", provider.name)
        if response.finish_reason is not FinishReason.STOP:
            return Routed(
                Mode.RULE_ONLY,
                f"{provider.name}_{response.finish_reason.value}",
                provider.name,
                attempted_usage=response.usage,
            )
        if response.usage.output_tokens > request.max_output_tokens:
            return Routed(
                Mode.RULE_ONLY,
                "model_output_limit",
                provider.name,
                attempted_usage=response.usage,
            )
        return Routed(Mode.MODEL, "ok", provider.name, response)
