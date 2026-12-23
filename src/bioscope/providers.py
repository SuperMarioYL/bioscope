"""LLM provider adapters for single-turn planning.

Two drivers are supported:

``fixture``
    Replays the ``scripted_proposals`` list stored in the task YAML. No
    network access and no model call happen.

``openai_compatible``
    Sends exactly one ``/chat/completions`` request to a local OpenAI
    compatible endpoint (vLLM, Ollama, ...). The base URL is validated to be a
    loopback host before any request is made, so the local-only guarantee is
    enforced in code rather than by convention. There is no retry loop: a bad
    response fails the command.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import yaml

DRIVERS = frozenset({"fixture", "openai_compatible"})
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
DEFAULT_CONFIG_PATH = Path("config.yaml")
DEFAULT_TIMEOUT_S = 60.0


class ProviderError(RuntimeError):
    """Raised when configuration or a provider response is invalid."""


@dataclass(frozen=True)
class ProviderConfig:
    driver: str = "fixture"
    base_url: str | None = None
    model: str | None = None
    timeout_s: float = DEFAULT_TIMEOUT_S

    def with_driver(self, driver: str) -> "ProviderConfig":
        """Return a copy using *driver*, validating its required fields."""
        if driver not in DRIVERS:
            raise ProviderError(
                f"unknown provider driver {driver!r}; expected one of "
                + ", ".join(sorted(DRIVERS))
            )
        config = ProviderConfig(
            driver=driver,
            base_url=self.base_url,
            model=self.model,
            timeout_s=self.timeout_s,
        )
        config.validate()
        return config

    def validate(self) -> None:
        if self.driver not in DRIVERS:
            raise ProviderError(
                f"unknown provider driver {self.driver!r}; expected one of "
                + ", ".join(sorted(DRIVERS))
            )
        if self.base_url is not None:
            _validate_local_base_url(self.base_url)
        if self.timeout_s <= 0:
            raise ProviderError("provider.timeout_s must be a positive number")
        if self.driver == "openai_compatible":
            if not self.base_url:
                raise ProviderError(
                    "provider.base_url is required for the openai_compatible driver"
                )
            if not self.model:
                raise ProviderError(
                    "provider.model is required for the openai_compatible driver"
                )


def _validate_local_base_url(base_url: str) -> None:
    if not isinstance(base_url, str) or not base_url.strip():
        raise ProviderError("provider.base_url must be a non-empty URL")
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ProviderError(
            f"provider.base_url must be an http(s) URL, got {base_url!r}"
        )
    if parsed.hostname not in LOCAL_HOSTS:
        raise ProviderError(
            "provider.base_url must point to localhost (localhost, 127.0.0.1 or ::1); "
            f"got host {parsed.hostname!r}"
        )


def load_config(path: str | Path = DEFAULT_CONFIG_PATH) -> ProviderConfig:
    """Load and validate ``provider`` settings from a YAML config file."""
    config_path = Path(path)
    try:
        text = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProviderError(f"cannot read config {config_path}: {exc}") from exc
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ProviderError(f"invalid YAML in {config_path}: {exc}") from exc
    if not isinstance(document, dict):
        raise ProviderError(f"config {config_path} must contain a YAML mapping")

    section = document.get("provider")
    if not isinstance(section, dict):
        raise ProviderError(f"config {config_path} is missing the provider mapping")

    driver = section.get("driver")
    if not isinstance(driver, str) or driver not in DRIVERS:
        raise ProviderError(
            f"provider.driver: expected one of {', '.join(sorted(DRIVERS))}"
        )

    base_url = section.get("base_url")
    if base_url is not None and not isinstance(base_url, str):
        raise ProviderError("provider.base_url: expected a string")
    model = section.get("model")
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise ProviderError("provider.model: expected a non-empty string")

    timeout_s = section.get("timeout_s", DEFAULT_TIMEOUT_S)
    if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)):
        raise ProviderError("provider.timeout_s: expected a positive number")
    timeout_s = float(timeout_s)
    if timeout_s <= 0:
        raise ProviderError("provider.timeout_s must be a positive number")

    config = ProviderConfig(
        driver=driver,
        base_url=base_url,
        model=model,
        timeout_s=timeout_s,
    )
    config.validate()
    return config


class FixtureProvider:
    """Replay the action proposals written in the task file."""

    driver = "fixture"

    def plan(
        self,
        goal: str,
        *,
        scripted_proposals: list[Any] | None = None,
        contract: dict[str, Any] | None = None,
    ) -> Any:
        if scripted_proposals is None:
            raise ProviderError(
                "task has no scripted_proposals list; the fixture provider replays it"
            )
        return scripted_proposals


SYSTEM_PROMPT = """You are BioScope's single-turn action planner for an approved \
bioinformatics protocol. Propose the read-only tool actions needed to advance the goal.
Return ONLY a JSON array of ActionProposal objects, with no prose and no Markdown fence.

Each ActionProposal object has exactly these keys:
- "tool": one of "bam_stats", "vcf_filter", "h5ad_qc", "variant_call"
- "resource_uri": path to the input file
- "data_class": the data class of the input (for example "human_blood")
- "params": object; optional key "record_limit" (non-negative integer)
- "rationale": short reason for the action
- "requires_network": boolean

The host gate enforces the compiled scope contract. Any proposed action outside the \
approved scope is denied or needs approval and is recorded; it is never executed."""


class OpenAICompatibleProvider:
    """Call a local OpenAI-compatible ``/chat/completions`` endpoint once."""

    driver = "openai_compatible"

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        client: httpx.Client | None = None,
    ) -> None:
        _validate_local_base_url(base_url)
        if not isinstance(model, str) or not model.strip():
            raise ProviderError("provider.model must be a non-empty string")
        if timeout_s <= 0:
            raise ProviderError("provider.timeout_s must be a positive number")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_s = float(timeout_s)
        self._client = client

    def _user_content(
        self, goal: str, contract: dict[str, Any] | None
    ) -> str:
        request: dict[str, Any] = {"goal": goal}
        if contract is not None:
            protocol = contract.get("protocol", {}) if isinstance(contract, dict) else {}
            request["contract"] = {
                "contract_id": contract.get("contract_id"),
                "allowed_actions": protocol.get("allowed_actions", []),
                "denied_actions": protocol.get("denied_actions", []),
                "limits": protocol.get("limits", {}),
            }
        return json.dumps(request, ensure_ascii=False, sort_keys=True)

    def plan(
        self,
        goal: str,
        *,
        scripted_proposals: list[Any] | None = None,
        contract: dict[str, Any] | None = None,
    ) -> Any:
        payload = {
            "model": self.model,
            "temperature": 0,
            "stream": False,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": self._user_content(goal, contract),
                },
            ],
        }
        url = f"{self.base_url}/chat/completions"
        try:
            if self._client is not None:
                response = self._client.post(url, json=payload)
            else:
                with httpx.Client(timeout=self.timeout_s) as client:
                    response = client.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise ProviderError(f"provider request failed: {exc}") from exc

        if response.status_code >= 400:
            raise ProviderError(
                f"provider returned HTTP {response.status_code}: "
                f"{response.text[:200]}"
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderError("provider response is not valid JSON") from exc
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(
                "provider response is missing choices[0].message.content"
            ) from exc
        if not isinstance(content, str):
            raise ProviderError("provider message content must be a string")
        try:
            proposals = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ProviderError(
                "provider message content is not a JSON array"
            ) from exc
        if not isinstance(proposals, list):
            raise ProviderError(
                "provider message content must be a JSON array of proposals"
            )
        return proposals


def build_provider(config: ProviderConfig) -> FixtureProvider | OpenAICompatibleProvider:
    """Instantiate the provider described by a validated *config*."""
    config.validate()
    if config.driver == "fixture":
        return FixtureProvider()
    assert config.base_url is not None and config.model is not None
    return OpenAICompatibleProvider(
        base_url=config.base_url,
        model=config.model,
        timeout_s=config.timeout_s,
    )
