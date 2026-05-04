from __future__ import annotations

import json
from collections import OrderedDict
from typing import Iterable, Literal

from redopus.data_model.message import ToolMessage
from redopus.utils.tool_protocol import parse_tool_result_content

DEFAULT_CACHE_LIMIT = 20
DEFAULT_JSON_SCHEMA = {"type": "object", "properties": {}, "required": []}


def _upsert_tool_schema(
    cache: OrderedDict[str, dict],
    name: str,
    description: str,
    schema: dict,
    max_entries: int,
) -> None:
    if name in cache:
        cache.pop(name)
    cache[name] = {
        "description": description,
        "schema": schema or DEFAULT_JSON_SCHEMA,
    }
    while len(cache) > max_entries:
        cache.popitem(last=False)


def update_tool_cache_from_tool_messages(
    cache: OrderedDict[str, dict],
    tool_messages: Iterable[ToolMessage],
    *,
    requestor: Literal["assistant", "user"],
    describe_tool_names: tuple[str, ...],
    max_entries: int = DEFAULT_CACHE_LIMIT,
) -> None:
    for tool_message in tool_messages:
        if tool_message.requestor != requestor:
            continue
        parsed = parse_tool_result_content(tool_message.content)
        if not parsed or parsed.get("name") not in describe_tool_names:
            continue
        output = parsed.get("output") or ""
        if not output:
            continue
        try:
            data = json.loads(output)
        except json.JSONDecodeError:
            continue
        if isinstance(data, list):
            data = {"descriptions": data}
        if not isinstance(data, dict):
            continue
        descriptions = data.get("descriptions")
        if not descriptions:
            continue
        for entry in descriptions:
            schema = entry.get("schema") or DEFAULT_JSON_SCHEMA
            description_text = entry.get("description") or ""
            tool_name = entry.get("name")
            if not tool_name:
                continue
            _upsert_tool_schema(
                cache,
                tool_name,
                description_text,
                schema,
                max_entries=max_entries,
            )


def build_litellm_tools_from_cache(
    cache: OrderedDict[str, dict]
) -> list[dict]:
    tools = []
    for name, meta in cache.items():
        schema = meta.get("schema") or DEFAULT_JSON_SCHEMA
        description = meta.get("description") or ""
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": schema,
                },
            }
        )
    return tools
