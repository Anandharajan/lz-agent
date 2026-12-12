"""Model access behind a narrow interface.

Agents depend on the ``LLMClient`` protocol, not on Bedrock, so that:
* unit tests run offline with ``ScriptedLLM`` (deterministic, no tokens spent);
* the model can be swapped (Claude Sonnet / Haiku routing) without code changes;
* every structured response is schema-validated with bounded retries.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Sequence
from typing import Any, Protocol, cast

from .contracts import ContractViolation, validate

log = logging.getLogger(__name__)


class LLMClient(Protocol):
    def complete(self, system: str, user: str) -> str: ...


class ScriptedLLM:
    """Test double that returns pre-recorded responses in order."""

    def __init__(self, responses: Sequence[str]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if not self._responses:
            raise RuntimeError("ScriptedLLM exhausted")
        return self._responses.pop(0)


class BedrockConverseClient:
    """Amazon Bedrock Converse API client (used inside AgentCore Runtime).

    boto3 is imported lazily so the core package has no AWS dependency.
    """

    def __init__(self, model_id: str, region: str, max_tokens: int = 4096, temperature: float = 0.0) -> None:
        import boto3  # noqa: PLC0415  (optional dependency)

        self._client = boto3.client("bedrock-runtime", region_name=region)
        self.model_id = model_id
        self.max_tokens = max_tokens
        self.temperature = temperature

    def complete(self, system: str, user: str) -> str:
        resp = self._client.converse(
            modelId=self.model_id,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": user}]}],
            inferenceConfig={"maxTokens": self.max_tokens, "temperature": self.temperature},
        )
        return "".join(part.get("text", "") for part in resp["output"]["message"]["content"])


_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def extract_json(text: str) -> dict[str, Any]:
    match = _JSON_BLOCK.search(text)
    if not match:
        raise ValueError("no JSON object in model output")
    return cast(dict[str, Any], json.loads(match.group(0)))


def structured_call(
    llm: LLMClient,
    system: str,
    user: str,
    contract: str,
    *,
    max_attempts: int = 3,
    precheck: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Ask for JSON matching ``contract``; on failure, feed errors back and retry.

    ``precheck`` runs before schema validation and may raise a domain exception
    (e.g. clarification needed) that propagates immediately without retrying.
    Bounded retries make cost and latency predictable (NFR-04, NFR-07).
    """
    prompt = user
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        raw = llm.complete(system, prompt)
        try:
            doc = extract_json(raw)
            if precheck is not None:
                precheck(doc)
            return validate(contract, doc)
        except (ValueError, ContractViolation) as exc:
            last_error = exc
            log.warning("structured_call attempt %d/%d failed: %s", attempt, max_attempts, exc)
            prompt = (
                f"{user}\n\nYour previous answer was rejected:\n{exc}\n"
                "Return ONLY one JSON object that satisfies the schema."
            )
    raise ContractViolation(contract, [f"model failed after {max_attempts} attempts: {last_error}"])
