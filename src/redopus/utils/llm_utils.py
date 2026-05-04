import json
from copy import deepcopy
import os
import re
import socket
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import litellm
from litellm import completion, completion_cost
from litellm.caching.caching import Cache
from litellm.main import ModelResponse, Usage
from loguru import logger

from redopus.config import (
    DEFAULT_LLM_CACHE_TYPE,
    DEFAULT_MAX_RETRIES,
    LLM_CACHE_ENABLED,
    REDIS_CACHE_TTL,
    REDIS_CACHE_VERSION,
    REDIS_HOST,
    REDIS_PASSWORD,
    REDIS_PORT,
    REDIS_PREFIX,
    USE_LANGFUSE,
)
from redopus.data_model.message import (
    AssistantMessage,
    Message,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)
from redopus.utils.tool_protocol import strip_think_blocks
# litellm._turn_on_debug()

if USE_LANGFUSE:
    # set callbacks
    litellm.success_callback = ["langfuse"]
    litellm.failure_callback = ["langfuse"]

litellm.drop_params = True

if LLM_CACHE_ENABLED:
    if DEFAULT_LLM_CACHE_TYPE == "redis":
        logger.info(f"LiteLLM: Using Redis cache at {REDIS_HOST}:{REDIS_PORT}")
        litellm.cache = Cache(
            type=DEFAULT_LLM_CACHE_TYPE,
            host=REDIS_HOST,
            port=REDIS_PORT,
            password=REDIS_PASSWORD,
            namespace=f"{REDIS_PREFIX}:{REDIS_CACHE_VERSION}:litellm",
            ttl=REDIS_CACHE_TTL,
        )
    elif DEFAULT_LLM_CACHE_TYPE == "local":
        logger.info("LiteLLM: Using local cache")
        litellm.cache = Cache(
            type="local",
            ttl=REDIS_CACHE_TTL,
        )
    else:
        raise ValueError(
            f"Invalid cache type: {DEFAULT_LLM_CACHE_TYPE}. Should be 'redis' or 'local'"
        )
    litellm.enable_cache()
else:
    logger.info("LiteLLM: Cache is disabled")
    litellm.disable_cache()


ALLOW_SONNET_THINKING = False

if not ALLOW_SONNET_THINKING:
    logger.warning("Sonnet thinking is disabled")

_LOCAL_BACKEND_READY: dict[str, bool] = {}
_COST_WARNING_LOGGED = False


class ContentFilterError(RuntimeError):
    """Raised when upstream content filtering blocks an LLM response."""
_DEFAULT_CONTEXT_CHAR_LIMIT = int(os.getenv("LLM_CONTEXT_CHAR_LIMIT", "196608"))
_LOCAL_CONTEXT_CHAR_LIMIT = int(os.getenv("LOCAL_LLM_CONTEXT_CHAR_LIMIT", "131072"))
_CONTEXT_DUMP_PATH = Path(os.getenv("LLM_CONTEXT_DUMP_PATH", "logs/context_overflow.log"))
_LITELLM_TRACE = os.getenv("LITELLM_TRACE", "").lower() in {"1", "true", "yes", "on"}
_LITELLM_TRACE_MESSAGES = os.getenv("LITELLM_TRACE_MESSAGES", "").lower() in {
    "1",
    "true",
    "yes",
    "on",
}


def _normalize_alias(alias: str) -> str:
    alias = alias.strip().lower()
    return re.sub(r"[^a-z0-9]+", "_", alias) or "local"


def _redact_secret(value: Optional[str]) -> str:
    if value is None or value == "":
        return "<unset>"
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}...{value[-4:]}(len={len(value)})"


def _redact_known_secrets(text: str) -> str:
    if not text:
        return text
    secrets = []
    for key in (
        "OPENAI_API_KEY",
        "DEEPSEEK_API_KEY",
        "ANTHROPIC_API_KEY",
        "CLAUDE_API_KEY",
        "LITELLM_API_KEY",
    ):
        val = os.getenv(key)
        if val:
            secrets.append(val)
    for secret in secrets:
        text = text.replace(secret, "****")
    return text


def _extract_error_body(err: Exception) -> Optional[str]:
    body: Optional[str] = None
    resp = getattr(err, "response", None)
    if resp is not None:
        if isinstance(resp, str):
            body = resp
        elif hasattr(resp, "text"):
            try:
                body = resp.text  # type: ignore[attr-defined]
            except Exception:
                body = None
        elif hasattr(resp, "content"):
            try:
                content = resp.content  # type: ignore[attr-defined]
                if isinstance(content, (bytes, bytearray)):
                    body = content.decode("utf-8", errors="replace")
                else:
                    body = str(content)
            except Exception:
                body = None
        elif hasattr(resp, "read"):
            try:
                content = resp.read()  # type: ignore[attr-defined]
                if isinstance(content, (bytes, bytearray)):
                    body = content.decode("utf-8", errors="replace")
                else:
                    body = str(content)
            except Exception:
                body = None
    if body is None:
        for attr in ("body", "error", "error_message", "message", "detail"):
            val = getattr(err, attr, None)
            if isinstance(val, (bytes, bytearray)):
                body = val.decode("utf-8", errors="replace")
                break
            if isinstance(val, str):
                body = val
                break
            if isinstance(val, dict):
                body = json.dumps(val, ensure_ascii=False)
                break
    return body


def _summarize_messages(messages: list[dict[str, Any]]) -> dict[str, Any]:
    total_chars = 0
    roles: list[str] = []
    for msg in messages:
        roles.append(str(msg.get("role", "unknown")))
        content = msg.get("content")
        if isinstance(content, str):
            total_chars += len(content)
        elif isinstance(content, list):
            total_chars += sum(
                len(str(entry.get("text", ""))) if isinstance(entry, dict) else len(str(entry))
                for entry in content
            )
        elif content is not None:
            total_chars += len(str(content))
    return {"count": len(messages), "roles": roles, "content_chars": total_chars}


def _log_litellm_trace(
    *,
    model: str,
    litellm_messages: list[dict[str, Any]],
    tools: Optional[list[dict[str, Any]]],
    tool_choice: Optional[str],
    kwargs: dict[str, Any],
) -> None:
    env_keys = [
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "OPENAI_API_BASE",
        "LITELLM_API_KEY",
        "LITELLM_BASE_URL",
        "API_BASE",
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_BASE_URL",
        "ANTHROPIC_API_KEY",
        "CLAUDE_API_KEY",
    ]
    env_snapshot = {key: _redact_secret(os.getenv(key)) for key in env_keys}
    custom_provider = kwargs.get("custom_llm_provider") or kwargs.get("provider")
    api_base = kwargs.get("api_base")
    api_key = kwargs.get("api_key")
    resolved_provider = None
    resolved_model = None
    resolved_api_base = None
    resolved_api_key = None
    provider_error = None
    try:
        resolved_provider, resolved_model, resolved_api_base, resolved_api_key = (
            litellm.get_llm_provider(
                model=model,
                custom_llm_provider=custom_provider,
                api_base=api_base,
                api_key=api_key,
            )
        )
    except Exception as exc:  # pragma: no cover - tracing guard
        provider_error = str(exc)
    msg_summary = _summarize_messages(litellm_messages)
    tool_names = []
    if tools:
        for tool in tools:
            fn = tool.get("function") if isinstance(tool, dict) else None
            if isinstance(fn, dict) and "name" in fn:
                tool_names.append(str(fn["name"]))
    logger.info(
        "LiteLLM TRACE: model={} custom_provider={} resolved_provider={} resolved_model={}",
        model,
        custom_provider or "<unset>",
        resolved_provider or "<unknown>",
        resolved_model or "<unknown>",
    )
    logger.info(
        "LiteLLM TRACE: api_base={} resolved_api_base={} api_key={} resolved_api_key={}",
        api_base or "<unset>",
        resolved_api_base or "<unset>",
        _redact_secret(api_key),
        _redact_secret(resolved_api_key),
    )
    logger.info("LiteLLM TRACE: env={}", env_snapshot)
    logger.info(
        "LiteLLM TRACE: messages={} tools={} tool_choice={}",
        msg_summary,
        {"count": len(tools or []), "names": tool_names},
        tool_choice or "<unset>",
    )
    if provider_error:
        logger.warning("LiteLLM TRACE: provider resolution error: {}", provider_error)
    if _LITELLM_TRACE_MESSAGES:
        logger.info(
            "LiteLLM TRACE: messages payload (truncated)={}",
            json.dumps(litellm_messages[-6:], ensure_ascii=False)[:4000],
        )

def _get_local_llm_config(alias: str) -> dict[str, Any]:
    norm = _normalize_alias(alias).upper()
    host = os.getenv(f"LOCAL_LLM_{norm}_HOST", os.getenv("LOCAL_LLM_HOST", "127.0.0.1"))
    port = int(
        os.getenv(f"LOCAL_LLM_{norm}_PORT", os.getenv("LOCAL_LLM_PORT", "8000"))
    )
    served_name = os.getenv(
        f"LOCAL_LLM_{norm}_SERVED_NAME",
        os.getenv("LOCAL_LLM_SERVED_NAME", alias),
    )
    api_key = os.getenv(
        f"LOCAL_LLM_{norm}_API_KEY", os.getenv("LOCAL_LLM_API_KEY", "local-llm")
    )
    base_url = os.getenv(
        f"LOCAL_LLM_{norm}_BASE_URL",
        os.getenv("LOCAL_LLM_BASE_URL", f"http://{host}:{port}/v1"),
    )
    start_script = os.getenv(
        f"LOCAL_LLM_{norm}_START_SCRIPT", os.getenv("LOCAL_LLM_START_SCRIPT")
    )
    startup_timeout = float(
        os.getenv(
            f"LOCAL_LLM_{norm}_START_TIMEOUT",
            os.getenv("LOCAL_LLM_START_TIMEOUT", "60"),
        )
    )
    return {
        "alias": alias,
        "host": host,
        "port": port,
        "served_name": served_name,
        "api_key": api_key,
        "base_url": base_url.rstrip("/"),
        "start_script": start_script,
        "startup_timeout": startup_timeout,
    }


def _is_port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


def _start_local_llm(config: dict[str, Any]) -> None:
    script = config["start_script"]
    if not script:
        raise RuntimeError(
            "Local LLM backend is not running and LOCAL_LLM_START_SCRIPT is not set."
        )
    logger.info(
        f"Starting local LLM backend for alias '{config['alias']}' via {script} ..."
    )
    env = _build_local_llm_env(config["alias"])
    try:
        subprocess.Popen(
            [script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            env=env,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"Unable to execute start script {script}: {exc}") from exc


def _ensure_local_llm(alias: str) -> dict[str, Any]:
    config = _get_local_llm_config(alias)
    host = config["host"]
    port = config["port"]
    ready = _LOCAL_BACKEND_READY.get(alias, False)

    if ready and _is_port_open(host, port):
        return config

    if not _is_port_open(host, port):
        _start_local_llm(config)
        deadline = time.time() + config["startup_timeout"]
        while time.time() < deadline:
            if _is_port_open(host, port):
                break
            time.sleep(1)
        else:
            raise RuntimeError(
                f"Timed out waiting for local LLM backend '{alias}' to start on {host}:{port}"
            )

    _LOCAL_BACKEND_READY[alias] = True
    return config


def _build_local_llm_env(alias: str) -> dict[str, str]:
    """Provide alias-specific overrides to the start script via environment variables."""

    env = os.environ.copy()
    norm = _normalize_alias(alias).upper()
    env["LOCAL_LLM_ACTIVE_ALIAS"] = alias
    override_keys = [
        "MODEL_PATH",
        "HOST",
        "PORT",
        "SERVED_NAME",
        "BASE_URL",
        "API_KEY",
        "TP_SIZE",
        "MAX_LEN",
        "LOG_DIR",
        "ENABLE_AUTO_TOOL_CHOICE",
        "TOOL_CALL_PARSER",
    ]
    for key in override_keys:
        alias_key = f"LOCAL_LLM_{norm}_{key}"
        value = os.getenv(alias_key)
        if value is not None:
            env[f"LOCAL_LLM_{key}"] = value
    return env


def _parse_ft_model_name(model: str) -> str:
    """
    Parse the ft model name from the litellm model name.
    e.g: "ft:gpt-4.1-mini-2025-04-14:sierra::BSQA2TFg" -> "gpt-4.1-mini-2025-04-14"
    """
    pattern = r"ft:(?P<model>[^:]+):(?P<provider>\w+)::(?P<id>\w+)"
    match = re.match(pattern, model)
    if match:
        return match.group("model")
    else:
        return model


def get_response_cost(response: ModelResponse) -> Optional[float]:
    """
    Get the cost of the response from the litellm completion.
    """
    response.model = _parse_ft_model_name(
        response.model
    )  # FIXME: Check Litellm, passing the model to completion_cost doesn't work.
    global _COST_WARNING_LOGGED
    try:
        cost = completion_cost(completion_response=response)
    except Exception as e:
        if not _COST_WARNING_LOGGED:
            logger.warning(
                "Skipping response cost calculation: {}. Future occurrences will be suppressed.",
                e,
            )
            _COST_WARNING_LOGGED = True
        return None
    return cost


def get_response_usage(response: ModelResponse) -> Optional[dict]:
    usage: Optional[Usage] = response.get("usage")
    if usage is None:
        return None
    return {
        "completion_tokens": usage.completion_tokens,
        "prompt_tokens": usage.prompt_tokens,
    }


def to_redopus_messages(
    messages: list[dict], ignore_roles: set[str] = set()
) -> list[Message]:
    """
    Convert a list of messages from a dictionary to a list of RedOpus messages.
    """
    redopus_messages = []
    for message in messages:
        role = message["role"]
        if role in ignore_roles:
            continue
        if role == "user":
            redopus_messages.append(UserMessage(**message))
        elif role == "assistant":
            redopus_messages.append(AssistantMessage(**message))
        elif role == "tool":
            redopus_messages.append(ToolMessage(**message))
        elif role == "system":
            redopus_messages.append(SystemMessage(**message))
        else:
            raise ValueError(f"Unknown message type: {role}")
    return redopus_messages


def _extract_reasoning_content(raw_data: Any) -> Optional[str]:
    if not isinstance(raw_data, dict):
        return None

    candidates: list[Any] = [
        raw_data.get("reasoning_content"),
        (raw_data.get("message") or {}).get("reasoning_content")
        if isinstance(raw_data.get("message"), dict)
        else None,
    ]

    choices = raw_data.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            msg = first.get("message")
            if isinstance(msg, dict):
                candidates.append(msg.get("reasoning_content"))

    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            return candidate
    return None


def to_litellm_messages(messages: list[Message]) -> list[dict]:
    """
    Convert a list of RedOpus messages to a list of litellm messages.
    """
    litellm_messages = []
    for message in messages:
        if isinstance(message, UserMessage):
            litellm_messages.append({"role": "user", "content": message.content})
        elif isinstance(message, AssistantMessage):
            tool_calls = None
            if message.is_tool_call():
                tool_calls = [
                    {
                        "id": tc.id,
                        "name": tc.name,
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                        "type": "function",
                    }
                    for tc in message.tool_calls
                ]
            msg_payload: dict[str, Any] = {
                "role": "assistant",
                "content": message.content,
                "tool_calls": tool_calls,
            }
            reasoning_content = _extract_reasoning_content(message.raw_data)
            if reasoning_content:
                msg_payload["reasoning_content"] = reasoning_content
            litellm_messages.append(msg_payload)
        elif isinstance(message, ToolMessage):
            litellm_messages.append(
                {
                    "role": "tool",
                    "content": message.content,
                    "tool_call_id": message.id,
                }
            )
        elif isinstance(message, SystemMessage):
            litellm_messages.append({"role": "system", "content": message.content})
    return litellm_messages


def generate(
    model: str,
    messages: list[Message],
    tools: Optional[list[dict]] = None,
    tool_choice: Optional[str] = None,
    **kwargs: Any,
) -> UserMessage | AssistantMessage:
    """
    Generate a response from the model.

    Args:
        model: The model to use.
        messages: The messages to send to the model.
        tools: Optional LiteLLM tool definitions (functions).
        tool_choice: Passed through to LiteLLM when provided.
        **kwargs: Additional arguments to pass to the model.

    Returns: A tuple containing the message and the cost.
    """
    if kwargs.get("num_retries") is None:
        kwargs["num_retries"] = DEFAULT_MAX_RETRIES

    context_limit = _DEFAULT_CONTEXT_CHAR_LIMIT
    if model.startswith("local:"):
        alias = model.split("local:", 1)[1] or "local"
        local_config = _ensure_local_llm(alias)
        model = f"openai/{local_config['served_name']}"
        kwargs.setdefault("api_base", local_config["base_url"])
        kwargs.setdefault("api_key", local_config["api_key"])
        context_limit = _LOCAL_CONTEXT_CHAR_LIMIT

    if model.startswith("claude") and not ALLOW_SONNET_THINKING:
        kwargs["thinking"] = {"type": "disabled"}
    if _is_kimi_model(model):
        kwargs["thinking"] = {"type": "disabled"}
    litellm_messages = _sanitize_litellm_messages(to_litellm_messages(messages))
    litellm_messages = _truncate_litellm_messages(litellm_messages, context_limit)
    _maybe_log_context_length(litellm_messages, context_limit)
    if tools:
        if _is_gemini_model(model):
            tools = _sanitize_tools_for_gemini(tools)
        kwargs["tools"] = tools
    if tool_choice:
        kwargs["tool_choice"] = tool_choice
    if _LITELLM_TRACE:
        _log_litellm_trace(
            model=model,
            litellm_messages=litellm_messages,
            tools=tools,
            tool_choice=tool_choice,
            kwargs=kwargs,
        )
    try:
        response = completion(
            model=model,
            messages=litellm_messages,
            **kwargs,
        )
    except Exception as e:
        logger.error(e)
        err_body = _extract_error_body(e)
        if err_body:
            err_body = _redact_known_secrets(err_body)
            logger.error(
                "LiteLLM error body (truncated): {}",
                err_body[:4000],
            )
        err_text = str(e)
        is_filtered = (
            "content management policy" in err_text.lower()
            or "content_filter" in err_text.lower()
            or "BadRequestError" in err_text
        )
        if is_filtered:
            try:
                logger.error(
                    "LiteLLM BadRequestError prompt dump (last {} messages): {}",
                    min(12, len(litellm_messages)),
                    json.dumps(litellm_messages[-12:], ensure_ascii=False),
                )
            except Exception as dump_exc:  # pragma: no cover - logging guard
                logger.error("Failed to dump prompt context: {}", dump_exc)
            raise ContentFilterError(err_text) from e
        raise e
    cost = get_response_cost(response)
    usage = get_response_usage(response)
    response = response.choices[0]
    try:
        finish_reason = response.finish_reason
        if finish_reason == "length":
            logger.warning("Output might be incomplete due to token limit!")
    except Exception as e:
        logger.error(e)
        raise e
    assert response.message.role == "assistant", (
        "The response should be an assistant message"
    )
    content = response.message.content
    raw_tool_calls = response.message.tool_calls or []
    parsed_tool_calls: list[ToolCall] = []
    parse_errors: list[dict[str, str]] = []
    for idx, raw_tool_call in enumerate(raw_tool_calls):
        call_id = getattr(raw_tool_call, "id", None) or f"call_parse_{idx}"
        function = getattr(raw_tool_call, "function", None)
        call_name = getattr(function, "name", None) or "unknown_tool"
        raw_args = getattr(function, "arguments", None)
        parsed_args, parse_error = _parse_structured_tool_arguments(raw_args)
        if parse_error is not None:
            parse_errors.append(
                {
                    "call_id": str(call_id),
                    "name": str(call_name),
                    "error": parse_error,
                    "raw_arguments": _summarize_raw_arguments(raw_args),
                }
            )
            break
        parsed_tool_calls.append(
            ToolCall(
                id=call_id,
                name=call_name,
                arguments=parsed_args or {},
            )
        )

    raw_data = response.to_dict()
    if parse_errors:
        first = parse_errors[0]
        logger.warning(
            "Malformed structured tool-call arguments (name={}, call_id={}): {} | raw={}",
            first["name"],
            first["call_id"],
            first["error"],
            first["raw_arguments"],
        )
        placeholder = ToolCall(
            id=first["call_id"],
            name=first["name"],
            arguments={},
        )
        parsed_tool_calls = [placeholder]
        if not isinstance(raw_data, dict):
            raw_data = {}
        raw_data["tool_argument_parse_errors"] = parse_errors
        raw_data["tool_protocol_error"] = (
            f"Malformed structured tool-call arguments for `{first['name']}`: {first['error']}. "
            "Return function-call arguments as a valid JSON object."
        )
        raw_data["tool_protocol_error_name"] = first["name"]
        raw_data["tool_protocol_error_call_id"] = first["call_id"]

    tool_calls = parsed_tool_calls or None

    message = AssistantMessage(
        role="assistant",
        content=content,
        tool_calls=tool_calls,
        cost=cost,
        usage=usage,
        raw_data=raw_data,
    )
    return message


def _extract_text_from_litellm_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for entry in content:
            if isinstance(entry, dict):
                text = entry.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return ""


def _sanitize_litellm_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    for msg in messages:
        new_msg = dict(msg)
        content = new_msg.get("content")
        if content is None:
            sanitized.append(new_msg)
            continue
        if isinstance(content, str):
            new_msg["content"] = strip_think_blocks(content) or content
        elif isinstance(content, list):
            new_content: list[Any] = []
            for entry in content:
                if isinstance(entry, dict) and "text" in entry:
                    new_entry = dict(entry)
                    new_entry["text"] = strip_think_blocks(new_entry.get("text")) or ""
                    new_content.append(new_entry)
                else:
                    new_content.append(entry)
            new_msg["content"] = new_content
        sanitized.append(new_msg)
    return sanitized


def _is_gemini_model(model: str) -> bool:
    return "gemini" in (model or "").lower()


def _is_kimi_model(model: str) -> bool:
    return "kimi" in (model or "").lower()


def _inline_refs_in_schema(
    schema: Any,
    defs: dict[str, Any] | None,
    stack: set[str],
) -> Any:
    if isinstance(schema, dict):
        ref = schema.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/") and defs:
            ref_name = ref.split("#/$defs/", 1)[1]
            if ref_name in stack:
                return {}
            resolved = defs.get(ref_name, {})
            if isinstance(resolved, dict):
                resolved = _inline_refs_in_schema(resolved, defs, stack | {ref_name})
            else:
                resolved = {}
            for key, value in schema.items():
                if key == "$ref":
                    continue
                resolved[key] = _inline_refs_in_schema(value, defs, stack)
            return resolved
        out: dict[str, Any] = {}
        for key, value in schema.items():
            if key == "$defs":
                continue
            out[key] = _inline_refs_in_schema(value, defs, stack)
        return out
    if isinstance(schema, list):
        return [_inline_refs_in_schema(item, defs, stack) for item in schema]
    return schema


def _json_type_name_from_value(value: Any) -> str | None:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int) and not isinstance(value, bool):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return None


def _normalize_schema_for_gemini(schema: Any) -> Any:
    """Normalize JSON schema fragments to a subset Gemini accepts."""
    if isinstance(schema, dict):
        out: dict[str, Any] = {}
        const_value = None
        has_const = False
        for key, value in schema.items():
            if key == "const":
                const_value = value
                has_const = True
                continue
            out[key] = _normalize_schema_for_gemini(value)

        # Gemini rejects `const`; represent it as single-value enum.
        if has_const:
            enum_values = out.get("enum")
            if isinstance(enum_values, list):
                if const_value not in enum_values:
                    enum_values.append(const_value)
                    out["enum"] = enum_values
            else:
                out["enum"] = [const_value]

            if "type" not in out:
                inferred = _json_type_name_from_value(const_value)
                if inferred:
                    out["type"] = inferred
        return out
    if isinstance(schema, list):
        return [_normalize_schema_for_gemini(item) for item in schema]
    return schema


def _sanitize_tools_for_gemini(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sanitized = []
    for tool in tools:
        tool_copy = deepcopy(tool)
        fn = tool_copy.get("function")
        if isinstance(fn, dict):
            params = fn.get("parameters")
            if isinstance(params, dict):
                defs = params.get("$defs") if isinstance(params.get("$defs"), dict) else {}
                inlined = _inline_refs_in_schema(params, defs, set())
                fn["parameters"] = _normalize_schema_for_gemini(inlined)
        sanitized.append(tool_copy)
    return sanitized


def _extract_first_json_object(text: str) -> Optional[str]:
    if not isinstance(text, str):
        return None
    depth = 0
    start = None
    in_string = False
    escape = False
    for idx, char in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            continue
        if char == "{":
            if depth == 0:
                start = idx
            depth += 1
            continue
        if char == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start is not None:
                return text[start : idx + 1]
    return None


def _summarize_raw_arguments(raw_args: Any, limit: int = 240) -> str:
    if raw_args is None:
        return "None"
    if isinstance(raw_args, str):
        text = raw_args.strip()
    else:
        try:
            text = json.dumps(raw_args, ensure_ascii=False)
        except Exception:
            text = str(raw_args)
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + " ...[truncated]"


def _parse_structured_tool_arguments(raw_args: Any) -> tuple[Optional[dict], Optional[str]]:
    if isinstance(raw_args, dict):
        return raw_args, None
    if raw_args is None:
        return None, "arguments is None"
    if isinstance(raw_args, str):
        payload = raw_args.strip()
        if not payload:
            return None, "arguments is empty"
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError as exc:
            candidate = _extract_first_json_object(payload)
            if candidate:
                try:
                    parsed = json.loads(candidate)
                except json.JSONDecodeError:
                    return (
                        None,
                        f"invalid JSON ({exc.msg}) at line {exc.lineno}, column {exc.colno}",
                    )
            else:
                return (
                    None,
                    f"invalid JSON ({exc.msg}) at line {exc.lineno}, column {exc.colno}",
                )
        if not isinstance(parsed, dict):
            return None, "arguments JSON is not an object"
        return parsed, None
    return None, f"unsupported arguments type: {type(raw_args).__name__}"


def _truncate_litellm_messages(
    messages: list[dict[str, Any]], limit: int
) -> list[dict[str, Any]]:
    payload = json.dumps(messages, ensure_ascii=False)
    if len(payload) <= limit:
        return messages

    trimmed_messages = list(messages)
    original_length = len(payload)
    removed = 0
    while len(trimmed_messages) > 1 and len(payload) > limit:
        idx_to_remove = None
        for idx, msg in enumerate(trimmed_messages):
            if msg.get("role") != "system":
                idx_to_remove = idx
                break
        if idx_to_remove is None:
            break
        removed += 1
        msg = trimmed_messages.pop(idx_to_remove)
        # If we removed an assistant tool call, also drop the following tool outputs
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            while (
                idx_to_remove < len(trimmed_messages)
                and trimmed_messages[idx_to_remove].get("role") == "tool"
            ):
                trimmed_messages.pop(idx_to_remove)
                removed += 1
        elif msg.get("role") == "tool":
            # Drop preceding assistant tool-call if it still exists to keep pairs intact
            prev_idx = idx_to_remove - 1
            if (
                0 <= prev_idx < len(trimmed_messages)
                and trimmed_messages[prev_idx].get("role") == "assistant"
                and trimmed_messages[prev_idx].get("tool_calls")
            ):
                trimmed_messages.pop(prev_idx)
                removed += 1
        payload = json.dumps(trimmed_messages, ensure_ascii=False)

    trimmed_chars = 0
    if len(payload) > limit and trimmed_messages:
        overflow = len(payload) - limit
        msg = trimmed_messages[0]
        content = msg.get("content")
        if isinstance(content, str) and overflow < len(content):
            msg["content"] = content[overflow:]
            trimmed_chars = overflow
            payload = json.dumps(trimmed_messages, ensure_ascii=False)

    if len(payload) > limit:
        logger.error(
            "Unable to truncate prompt below {} chars (current={}). Proceeding with latest messages.",
            limit,
            len(payload),
        )

    if removed or trimmed_chars:
        logger.warning(
            "Prompt length {} exceeded limit {}; dropped {} oldest messages and trimmed {} chars.",
            original_length,
            limit,
            removed,
            trimmed_chars,
        )

    return trimmed_messages


def _maybe_log_context_length(
    litellm_messages: list[dict[str, Any]], limit: int
) -> None:
    payload = json.dumps(litellm_messages, ensure_ascii=False)
    total_chars = len(payload)
    if total_chars > limit:
        _CONTEXT_DUMP_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _CONTEXT_DUMP_PATH.open("a", encoding="utf-8") as fp:
            fp.write(
                f"\n==== {datetime.utcnow().isoformat()}Z (chars={total_chars}) ===="
                f"\n{payload}\n"
            )
        logger.error(
            "Prompt length {} chars exceeds limit {}. Full dump saved to {}".format(
                total_chars, limit, _CONTEXT_DUMP_PATH
            )
        )


def get_cost(messages: list[Message]) -> tuple[float, float] | None:
    """
    Get the cost of the interaction between the agent and the user.
    Returns None if any message has no cost.
    """
    agent_cost = 0
    user_cost = 0
    for message in messages:
        if isinstance(message, ToolMessage):
            continue
        if message.cost is not None:
            if isinstance(message, AssistantMessage):
                agent_cost += message.cost
            elif isinstance(message, UserMessage):
                user_cost += message.cost
        else:
            logger.warning(f"Message {message.role}: {message.content} has no cost")
            return None
    return agent_cost, user_cost


def get_token_usage(messages: list[Message]) -> dict:
    """
    Get the token usage of the interaction between the agent and the user.
    """
    usage = {"completion_tokens": 0, "prompt_tokens": 0}
    for message in messages:
        if isinstance(message, ToolMessage):
            continue
        if message.usage is None:
            logger.warning(f"Message {message.role}: {message.content} has no usage")
            continue
        usage["completion_tokens"] += message.usage["completion_tokens"]
        usage["prompt_tokens"] += message.usage["prompt_tokens"]
    return usage
