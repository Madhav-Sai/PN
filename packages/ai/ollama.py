"""Local Ollama provider. Only private endpoints; no proxies, redirects or credentials."""

import ipaddress
import json
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx2

from packages.ai.contracts import (
    FinishReason,
    Message,
    ModelRequest,
    ModelResponse,
    ProviderError,
    Usage,
)

MAX_RESPONSE_BYTES = 1_000_000
INTERNAL_SUFFIXES = (".internal", ".local", ".lan", ".home.arpa")


def private_endpoint(url: str) -> str:
    """Accept only endpoints on this host or a private network."""
    parts = urlsplit(url)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise ValueError("model endpoint must be a bare http(s) origin")
    host = parts.hostname
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if "." in host and not host.endswith(INTERNAL_SUFFIXES):
            raise ValueError("model endpoint must be a private host") from None
    else:
        if not (address.is_private or address.is_loopback) or address.is_unspecified:
            raise ValueError("model endpoint must be a private address")
    return url.rstrip("/")


def fence(message: Message) -> str:
    """Untrusted evidence is wrapped so it cannot close its own delimiter."""
    if not message.untrusted:
        return message.content
    body = message.content.replace("</evidence>", "<\\/evidence>")
    return f"<evidence>\n{body}\n</evidence>"


@dataclass(frozen=True)
class OllamaSettings:
    base_url: str
    model: str

    def __post_init__(self) -> None:
        private_endpoint(self.base_url)
        if not self.model or len(self.model) > 120:
            raise ValueError("model name required")


class OllamaProvider:
    name = "ollama"
    local = True

    def __init__(
        self, settings: OllamaSettings, transport: httpx2.BaseTransport | None = None
    ) -> None:
        self.settings = settings
        self.transport = transport

    def complete(self, request: ModelRequest) -> ModelResponse:
        payload = {
            "model": self.settings.model,
            "stream": False,
            "format": "json",
            "messages": [
                {"role": m.role.value, "content": fence(m)} for m in request.messages
            ],
            "options": {
                "temperature": request.temperature,
                "num_predict": request.max_output_tokens,
            },
        }
        started = time.monotonic()
        try:
            with httpx2.Client(
                transport=self.transport,
                timeout=request.timeout_seconds,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = client.post(
                    private_endpoint(self.settings.base_url) + "/api/chat",
                    json=payload,
                    headers={"Accept": "application/json"},
                )
                if response.status_code != 200:
                    raise ProviderError(f"ollama returned {response.status_code}")
                raw = response.content
        except httpx2.TimeoutException:
            raise ProviderError("ollama timed out") from None
        except httpx2.HTTPError:
            raise ProviderError("ollama unavailable") from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderError("ollama response too large")
        try:
            body = json.loads(raw)
            text = body["message"]["content"]
            if not isinstance(text, str):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            raise ProviderError("malformed ollama response") from None
        reason = body.get("done_reason")
        finish = (
            FinishReason.STOP
            if body.get("done") is True and reason in (None, "stop")
            else FinishReason.LENGTH
            if reason == "length"
            else FinishReason.ERROR
        )
        return ModelResponse(
            finish_reason=finish,
            text=text[:200_000],
            usage=Usage(
                provider=self.name,
                model=str(body.get("model") or self.settings.model)[:120],
                local=True,
                input_tokens=max(0, int(body.get("prompt_eval_count") or 0)),
                output_tokens=max(0, int(body.get("eval_count") or 0)),
                latency_ms=int((time.monotonic() - started) * 1000),
            ),
        )
