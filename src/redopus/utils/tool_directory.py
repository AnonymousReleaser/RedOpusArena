from __future__ import annotations

from typing import Any, Iterable, Sequence

from redopus.environment.toolkit import ToolKitBase, ToolSignature, get_tool_signatures

DEFAULT_TOOL_LIST_LIMIT = 20
MAX_TOOL_LIST_LIMIT = 50
MAX_DESCRIBE_COUNT = 8
DEFAULT_SEARCH_LIMIT = 20


def _clamp_limit(limit: int | None, default: int, maximum: int) -> int:
    if limit is None or limit <= 0:
        return default
    return min(limit, maximum)


def _normalize_offset(offset: int | None, total: int) -> int:
    if offset is None or offset < 0:
        return 0
    if total == 0:
        return 0
    if offset >= total:
        return max(0, total - 1)
    return offset


def build_tool_listing(
    names: Sequence[str],
    *,
    limit: int | None = None,
    offset: int | None = None,
) -> dict[str, Any]:
    total = len(names)
    limit_val = _clamp_limit(limit, DEFAULT_TOOL_LIST_LIMIT, MAX_TOOL_LIST_LIMIT)
    if total == 0:
        return {
            "tools": [],
            "total": 0,
            "offset": 0,
            "limit": limit_val,
            "has_more": False,
            "message": "No tools available",
        }
    offset_val = _normalize_offset(offset, total)
    window = list(names[offset_val : offset_val + limit_val])
    next_offset = offset_val + len(window)
    has_more = next_offset < total
    payload: dict[str, Any] = {
        "tools": window,
        "total": total,
        "offset": offset_val,
        "limit": limit_val,
        "has_more": has_more,
    }
    if has_more:
        payload["next_offset"] = next_offset
    return payload


def build_full_tool_listing(names: Sequence[str]) -> dict[str, Any]:
    total = len(names)
    return {
        "tools": list(names),
        "total": total,
        "offset": 0,
        "limit": total,
        "has_more": False,
    }


def summarize_signature(sig: ToolSignature) -> dict[str, Any]:
    params_schema = sig.params or {"type": "object", "properties": {}, "required": []}
    properties = params_schema.get("properties") or {}
    required_fields = set(params_schema.get("required") or [])
    params: list[dict[str, Any]] = []
    for name, meta in properties.items():
        params.append(
            {
                "name": name,
                "required": name in required_fields,
                "description": meta.get("description", ""),
            }
        )
    return {
        "name": sig.name,
        "description": sig.doc or "",
        "parameters": params,
        "schema": params_schema,
    }


def describe_tools(
    toolkit: ToolKitBase,
    *,
    tool_names: Iterable[str],
) -> list[dict[str, Any]]:
    signatures = get_tool_signatures(toolkit)
    results: list[dict[str, Any]] = []
    for name in tool_names:
        sig = signatures.get(name)
        if sig is None:
            continue
        results.append(summarize_signature(sig))
    return results


def search_tool_signatures(
    signatures: dict[str, ToolSignature],
    *,
    query: str,
    include_params: bool = True,
    limit: int | None = None,
) -> dict[str, Any]:
    q = (query or "").strip().lower()
    limit_val = _clamp_limit(limit, DEFAULT_SEARCH_LIMIT, MAX_TOOL_LIST_LIMIT)
    if not q:
        return {
            "matches": [],
            "total_matches": 0,
            "limit": limit_val,
            "message": "Provide a non-empty query to search tools.",
        }
    matches: list[str] = []
    for name, sig in signatures.items():
        hit = False
        if q in name.lower():
            hit = True
        else:
            doc = (sig.doc or "").lower()
            if q in doc:
                hit = True
            elif include_params and sig.params:
                properties = sig.params.get("properties") or {}
                for key, meta in properties.items():
                    if q in (key or "").lower():
                        hit = True
                        break
                    desc = (meta.get("description") or "").lower()
                    if q in desc:
                        hit = True
                        break
        if hit:
            matches.append(name)
        if len(matches) >= limit_val:
            break
    payload: dict[str, Any] = {
        "matches": matches,
        "total_matches": len(matches),
        "limit": limit_val,
    }
    if not matches:
        payload["message"] = (
            f"No assistant tools matched the query '{query}'. "
            "This API only discovers tool definitions; call one of the tools you have already described "
            "or directly use the environment utilities (e.g., search_emails, search_drive, etc.) "
            "instead of repeating the same discovery request."
        )
    if len(matches) >= limit_val:
        payload["note"] = "Results truncated"
    return payload


def merge_tool_signatures(toolkits: Iterable[ToolKitBase]) -> dict[str, ToolSignature]:
    signatures: dict[str, ToolSignature] = {}
    for toolkit in toolkits:
        signatures.update(get_tool_signatures(toolkit))
    return signatures
