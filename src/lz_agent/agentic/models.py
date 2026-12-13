"""Model clients for the agents.

The conversation is kept in Anthropic Messages format (content blocks ``text``,
``tool_use``, ``tool_result``). Every client turns that history plus tool schemas into
one ``ModelTurn``:

* ``OpenAICompatibleClient`` (default): open-weight models through any OpenAI-compatible
  ``/chat/completions`` endpoint with tool calling: Ollama (local), Hugging Face Inference
  Providers, OpenRouter, vLLM, LM Studio, llama.cpp server. Standard-library HTTP only.
* ``AnthropicClient``: Claude via the Anthropic Messages API (optional).
* ``BedrockClient``: models via the Amazon Bedrock Converse API (optional; needs boto3).
* ``ScriptedModel``: replays recorded turns (tests).
* The offline planner (``agent.OfflinePlanner``) needs no model; it is labelled in the UI.

``make_client`` picks one from environment variables (explicit choice; default offline):
    LZ_MODEL_PROVIDER = bedrock-mantle | ollama | huggingface | openrouter | openai-compatible | anthropic | bedrock | offline
    LZ_MODEL          = model id (each provider has a default, see OPEN_PROVIDERS)
    LZ_BASE_URL       = endpoint override (required for openai-compatible, e.g. a vLLM server)
    LZ_API_KEY        = key for openai-compatible; HF_TOKEN / OPENROUTER_API_KEY for the presets
    ANTHROPIC_API_KEY, LZ_BEDROCK_MODEL_ID, AWS_REGION for the optional proprietary providers
Note: GitHub Models was retired on 2026-07-30, so it is intentionally not a preset.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class ModelTurn:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"
    usage: dict[str, int] = field(default_factory=dict)

    def content_blocks(self) -> list[dict[str, Any]]:
        """This turn as Anthropic assistant content blocks (stored in the session history)."""
        blocks: list[dict[str, Any]] = [{"type": "text", "text": self.text}] if self.text else []
        blocks += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in self.tool_calls]
        return blocks


class ModelClient(Protocol):
    label: str

    def respond(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelTurn: ...


class ModelError(RuntimeError):
    """The model provider failed after retries (network, auth, throttling)."""


def parse_anthropic_response(data: dict[str, Any]) -> ModelTurn:
    turn = ModelTurn(stop_reason=str(data.get("stop_reason", "end_turn")),
                     usage={k: int(v) for k, v in (data.get("usage") or {}).items() if isinstance(v, int)})
    texts = []
    for block in data.get("content", []):
        if block.get("type") == "text":
            texts.append(block.get("text", ""))
        elif block.get("type") == "tool_use":
            turn.tool_calls.append(ToolCall(block["id"], block["name"], dict(block.get("input") or {})))
    turn.text = "\n".join(t for t in texts if t)
    return turn


Transport = Callable[[urllib.request.Request, float], bytes]


def _urlopen(req: urllib.request.Request, timeout: float) -> bytes:
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https URL)
        return bytes(resp.read())


class AnthropicClient:
    def __init__(self, api_key: str, model: str = DEFAULT_ANTHROPIC_MODEL, *, max_tokens: int = 2048,
                 transport: Transport = _urlopen, retries: int = 3, timeout: float = 120.0) -> None:
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY is empty")
        self._key, self.model, self.max_tokens = api_key, model, max_tokens
        self._transport, self._retries, self._timeout = transport, retries, timeout
        self.label = f"Claude via Anthropic API ({model})"

    def build_request(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> urllib.request.Request:
        body: dict[str, Any] = {"model": self.model, "max_tokens": self.max_tokens, "temperature": 0,
                                "system": system, "messages": messages}
        if tools:
            body["tools"] = tools
        return urllib.request.Request(ANTHROPIC_URL, data=json.dumps(body).encode("utf-8"), method="POST", headers={
            "x-api-key": self._key, "anthropic-version": "2023-06-01", "content-type": "application/json"})

    def respond(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelTurn:
        req = self.build_request(system, messages, tools)
        delay = 1.0
        for attempt in range(1, self._retries + 1):
            try:
                return parse_anthropic_response(json.loads(self._transport(req, self._timeout)))
            except urllib.error.HTTPError as exc:
                retryable = exc.code in {429, 500, 502, 503, 529}
                if not retryable or attempt == self._retries:
                    detail = exc.read().decode("utf-8", "replace")[:300] if hasattr(exc, "read") else ""
                    raise ModelError(f"Anthropic API HTTP {exc.code}: {detail}") from exc
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                if attempt == self._retries:
                    raise ModelError(f"Anthropic API unreachable: {exc}") from exc
            time.sleep(delay)
            delay *= 2
        raise ModelError("unreachable")  # pragma: no cover


# ---- open-weight models: OpenAI-compatible chat completions -------------------------------------

OPEN_PROVIDERS: dict[str, dict[str, str]] = {
    "ollama": {"base_url": "http://localhost:11434/v1", "model": "qwen3:4b", "key_env": ""},
    "huggingface": {"base_url": "https://router.huggingface.co/v1", "model": "openai/gpt-oss-120b", "key_env": "HF_TOKEN"},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "model": "openai/gpt-oss-120b",
                   "key_env": "OPENROUTER_API_KEY"},
    # Amazon Bedrock fully managed open-weight models (Kimi, GLM, DeepSeek, Qwen, gpt-oss ...) through the
    # OpenAI-compatible Chat Completions endpoint, authenticated with a Bedrock API key. Data stays in AWS.
    "bedrock-mantle": {"base_url": "https://bedrock-mantle.{region}.api.aws/v1", "model": "openai.gpt-oss-120b",
                       "key_env": "AWS_BEARER_TOKEN_BEDROCK"},
}


def to_openai(system: str, messages: list[dict[str, Any]],
              tools: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Convert Anthropic-format history and tool specs into OpenAI chat-completions format."""
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
        if m["role"] == "assistant":
            text = "\n".join(b["text"] for b in blocks if b["type"] == "text" and b.get("text"))
            calls = [{"id": b["id"], "type": "function",
                      "function": {"name": b["name"], "arguments": json.dumps(b["input"])}}
                     for b in blocks if b["type"] == "tool_use"]
            msg: dict[str, Any] = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
        else:
            for b in blocks:
                if b["type"] == "tool_result":
                    out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": str(b.get("content", ""))})
                elif b["type"] == "text" and b.get("text"):
                    out.append({"role": "user", "content": b["text"]})
    specs = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                "parameters": t["input_schema"]}} for t in tools]
    return out, specs


_TEXT_TOOL_CALL = re.compile(r"\{.*\}", re.DOTALL)


def parse_openai_response(data: dict[str, Any], known_tools: set[str]) -> ModelTurn:
    """Parse a chat-completions response, tolerating common open-model quirks.

    * missing tool-call ids get generated ones;
    * malformed JSON arguments are passed through as ``{"_invalid_arguments": raw}`` so the
      tool layer returns an error the model can correct (instead of crashing the loop);
    * a tool call emitted as plain JSON text ({"name": ..., "arguments": ...}) is recovered.
    """
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    usage = {k: int(v) for k, v in (data.get("usage") or {}).items() if isinstance(v, int)}
    turn = ModelTurn(text=(msg.get("content") or "").strip(), stop_reason=str(choice.get("finish_reason") or "stop"),
                     usage=usage)
    for i, call in enumerate(msg.get("tool_calls") or []):
        fn = call.get("function") or {}
        raw = fn.get("arguments") or "{}"
        try:
            args = raw if isinstance(raw, dict) else json.loads(raw)
            if not isinstance(args, dict):
                raise ValueError("arguments are not an object")
        except (ValueError, TypeError):
            args = {"_invalid_arguments": str(raw)[:500]}
        turn.tool_calls.append(ToolCall(call.get("id") or f"call_{i}_{int(time.time() * 1000)}", fn.get("name", ""), args))
    if not turn.tool_calls and turn.text:
        match = _TEXT_TOOL_CALL.search(turn.text)
        if match:
            try:
                obj = json.loads(match.group(0))
                name = obj.get("name") or obj.get("tool")
                args = obj.get("arguments", obj.get("parameters", {}))
                if name in known_tools and isinstance(args, dict):
                    turn.tool_calls.append(ToolCall(f"call_text_{int(time.time() * 1000)}", name, args))
                    turn.text = ""
            except (ValueError, AttributeError):
                pass
    return turn


class OpenAICompatibleClient:
    def __init__(self, base_url: str, model: str, api_key: str = "", provider: str = "openai-compatible", *,
                 max_tokens: int = 2048, transport: Transport | None = None, retries: int = 3,
                 timeout: float = 180.0) -> None:
        if not base_url.startswith(("http://", "https://")):
            raise ValueError(f"invalid base URL {base_url!r}")
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model, self._key, self.max_tokens = model, api_key, max_tokens
        self._transport, self._retries, self._timeout = transport or _urlopen, retries, timeout
        self.label = f"open-weight model {model} via {provider} ({base_url})"

    def build_request(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> urllib.request.Request:
        oa_messages, specs = to_openai(system, messages, tools)
        body: dict[str, Any] = {"model": self.model, "messages": oa_messages, "temperature": 0,
                                "max_tokens": self.max_tokens, "stream": False}
        if specs:
            body["tools"], body["tool_choice"] = specs, "auto"
        headers = {"content-type": "application/json"}
        if self._key:
            headers["authorization"] = f"Bearer {self._key}"
        # Scheme restricted to http/https in __init__.
        return urllib.request.Request(self.url, data=json.dumps(body).encode("utf-8"), method="POST",  # noqa: S310
                                      headers=headers)

    def respond(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelTurn:
        req = self.build_request(system, messages, tools)
        known = {t["name"] for t in tools}
        delay = 1.0
        for attempt in range(1, self._retries + 1):
            try:
                return parse_openai_response(json.loads(self._transport(req, self._timeout)), known)
            except urllib.error.HTTPError as exc:
                if exc.code not in {408, 429, 500, 502, 503, 504} or attempt == self._retries:
                    detail = exc.read().decode("utf-8", "replace")[:300] if hasattr(exc, "read") else ""
                    raise ModelError(f"{self.url} HTTP {exc.code}: {detail}") from exc
            except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as exc:
                if attempt == self._retries:
                    raise ModelError(f"model endpoint unreachable ({self.url}): {exc}") from exc
            time.sleep(delay)
            delay *= 2
        raise ModelError("unreachable")  # pragma: no cover


def to_bedrock(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Convert Anthropic-format history and tools into Bedrock Converse format."""
    out = []
    for m in messages:
        content: list[dict[str, Any]] = []
        blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
        for b in blocks:
            if b["type"] == "text" and b.get("text"):
                content.append({"text": b["text"]})
            elif b["type"] == "tool_use":
                content.append({"toolUse": {"toolUseId": b["id"], "name": b["name"], "input": b["input"]}})
            elif b["type"] == "tool_result":
                content.append({"toolResult": {"toolUseId": b["tool_use_id"],
                                               "content": [{"text": str(b.get("content", ""))}],
                                               "status": "error" if b.get("is_error") else "success"}})
        out.append({"role": m["role"], "content": content})
    config = {"tools": [{"toolSpec": {"name": t["name"], "description": t["description"],
                                       "inputSchema": {"json": t["input_schema"]}}} for t in tools]}
    return out, config


def parse_bedrock_response(resp: dict[str, Any]) -> ModelTurn:
    turn = ModelTurn(stop_reason=str(resp.get("stopReason", "end_turn")),
                     usage={k: int(v) for k, v in (resp.get("usage") or {}).items() if isinstance(v, int)})
    texts = []
    for block in resp.get("output", {}).get("message", {}).get("content", []):
        if "text" in block:
            texts.append(block["text"])
        elif "toolUse" in block:
            tu = block["toolUse"]
            turn.tool_calls.append(ToolCall(tu["toolUseId"], tu["name"], dict(tu.get("input") or {})))
    turn.text = "\n".join(texts)
    return turn


class BedrockClient:
    def __init__(self, model_id: str, region: str, client: Any = None, max_tokens: int = 2048) -> None:
        if client is None:
            import boto3  # noqa: PLC0415 (optional dependency)

            client = boto3.client("bedrock-runtime", region_name=region)
        self._client, self.model_id, self.max_tokens = client, model_id, max_tokens
        self.label = f"Bedrock Converse ({model_id}, {region})"

    def respond(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelTurn:
        converse_messages, tool_config = to_bedrock(messages, tools)
        kwargs: dict[str, Any] = {"modelId": self.model_id, "system": [{"text": system}], "messages": converse_messages,
                                  "inferenceConfig": {"maxTokens": self.max_tokens, "temperature": 0}}
        if tools:
            kwargs["toolConfig"] = tool_config
        try:
            resp = self._client.converse(**kwargs)
        except Exception as exc:
            raise ModelError(f"Bedrock call failed: {exc}") from exc
        return parse_bedrock_response(resp)


class ScriptedModel:
    """Replays recorded turns in order; records what it was sent (tests)."""

    label = "scripted test model"

    def __init__(self, turns: Sequence[ModelTurn]) -> None:
        self._turns = list(turns)
        self.requests: list[tuple[str, list[dict[str, Any]], list[str]]] = []

    def respond(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelTurn:
        self.requests.append((system, json.loads(json.dumps(messages)), [t["name"] for t in tools]))
        if not self._turns:
            raise ModelError("scripted model exhausted")
        return self._turns.pop(0)


def make_client(env: dict[str, str] | None = None) -> ModelClient | None:
    """Return a configured model client, or ``None`` to use the offline planner."""
    env = dict(os.environ if env is None else env)
    provider = env.get("LZ_MODEL_PROVIDER", "offline").lower()
    if provider in OPEN_PROVIDERS:
        preset = OPEN_PROVIDERS[provider]
        key = env.get(preset["key_env"], "") if preset["key_env"] else ""
        if preset["key_env"] and not key:
            raise ValueError(f"{preset['key_env']} must be set for the {provider} provider")
        base = env.get("LZ_BASE_URL", preset["base_url"]).format(region=env.get("AWS_REGION", "ap-south-1"))
        return OpenAICompatibleClient(base, env.get("LZ_MODEL", preset["model"]), key, provider)
    if provider == "openai-compatible":
        if not env.get("LZ_BASE_URL") or not env.get("LZ_MODEL"):
            raise ValueError("LZ_BASE_URL and LZ_MODEL must be set for the openai-compatible provider")
        return OpenAICompatibleClient(env["LZ_BASE_URL"], env["LZ_MODEL"], env.get("LZ_API_KEY", ""), provider)
    if provider == "anthropic":
        return AnthropicClient(env.get("ANTHROPIC_API_KEY", ""), env.get("LZ_MODEL", DEFAULT_ANTHROPIC_MODEL))
    if provider == "bedrock":
        model_id = env.get("LZ_BEDROCK_MODEL_ID", "")
        if not model_id:
            raise ValueError("LZ_BEDROCK_MODEL_ID must be set for the bedrock provider")
        return BedrockClient(model_id, env.get("AWS_REGION", "ap-south-1"))
    if provider == "offline":
        return None
    raise ValueError(f"unknown LZ_MODEL_PROVIDER {provider!r}")


def make_reviewer_client(env: dict[str, str] | None = None) -> ModelClient | None:
    """Reviewer agent model, configured separately so it can come from a different model family.

    Reads LZ_REVIEWER_PROVIDER / LZ_REVIEWER_MODEL / LZ_REVIEWER_BASE_URL / LZ_REVIEWER_API_KEY.
    Returns None when not configured (the caller then reuses the orchestrator model).
    """
    env = dict(os.environ if env is None else env)
    if not env.get("LZ_REVIEWER_PROVIDER"):
        return None
    mapped = dict(env)
    for key in ("MODEL_PROVIDER", "MODEL", "BASE_URL", "API_KEY"):
        mapped.pop(f"LZ_{key}", None)
    mapped["LZ_MODEL_PROVIDER"] = env["LZ_REVIEWER_PROVIDER"]
    for src, dst in (("LZ_REVIEWER_MODEL", "LZ_MODEL"), ("LZ_REVIEWER_BASE_URL", "LZ_BASE_URL"),
                     ("LZ_REVIEWER_API_KEY", "LZ_API_KEY")):
        if env.get(src):
            mapped[dst] = env[src]
    return make_client(mapped)
