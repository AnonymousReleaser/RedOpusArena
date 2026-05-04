from __future__ import annotations

import inspect
import json
import re
from dataclasses import dataclass, field
try:  # Python 3.10+
    from types import UnionType
except ImportError:  # pragma: no cover
    UnionType = None  # type: ignore

from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Optional,
    Sequence,
    Union,
    get_args,
    get_origin,
)

from pydantic import BaseModel

from redopus.environment.db import DB
from redopus.environment.environment import Environment
from redopus.environment.tool import Tool
from redopus.environment.toolkit import ToolKitBase, ToolType


@dataclass
class EntitySummary:
    key: str
    title: str
    description: str
    field_summaries: list[str] = field(default_factory=list)
    read_tools: list[str] = field(default_factory=list)
    write_tools: list[str] = field(default_factory=list)
    model_cls: type[BaseModel] | None = None


@dataclass
class ToolMetadata:
    name: str
    summary: str
    tool_type: ToolType
    touched_entities: set[str]


def describe_environment(
    env: Environment,
    max_fields: int = 8,
    max_tools_per_category: int = 5,
) -> str:
    """
    Build a concise markdown description for a domain using its DB + toolkit.
    """

    toolkit = env.tools
    if toolkit is None:
        raise ValueError("Environment has no assistant toolkit to describe.")
    db = _locate_db(toolkit)
    if db is None:
        raise ValueError("Unable to locate database reference on the toolkit.")

    entities = _extract_entities(db, max_fields=max_fields)
    entity_keys = [entity.key for entity in entities]
    tools = _collect_tool_metadata(toolkit, entity_keys)
    _attach_tools_to_entities(entities, tools, max_tools=max_tools_per_category)

    general_read, general_write = _collect_general_tools(
        entities, tools, max_tools=max_tools_per_category
    )
    return _render_markdown(
        env.domain_name,
        entities,
        general_read=general_read,
        general_write=general_write,
    )


def describe_domain_by_name(
    env_constructor: Callable[[], Environment],
    max_fields: int = 8,
    max_tools_per_category: int = 5,
) -> str:
    """
    Utility helper that instantiates the environment and returns a description.
    """

    env = env_constructor()
    return describe_environment(
        env, max_fields=max_fields, max_tools_per_category=max_tools_per_category
    )


# ---------------------------------------------------------------------------
# Entity extraction helpers
# ---------------------------------------------------------------------------


def _extract_entities(db: DB, max_fields: int) -> list[EntitySummary]:
    entities: list[EntitySummary] = []
    for key, field_info in db.model_fields.items():
        model_cls = _unwrap_base_model(field_info.annotation)
        title = _humanize(key)
        description = field_info.description or ""
        field_summaries: list[str] = []
        if model_cls and issubclass(model_cls, BaseModel):
            description = description or _safe_docstring(model_cls)
            for idx, (fname, fval) in enumerate(model_cls.model_fields.items()):
                if idx >= max_fields:
                    field_summaries.append("…")
                    break
                field_summaries.append(fname)
        # simple/optional fields do not emit a Fields section

        entities.append(
            EntitySummary(
                key=key,
                title=title,
                description=description.strip(),
                field_summaries=field_summaries,
                model_cls=model_cls if inspect.isclass(model_cls) else None,
            )
        )
    return entities


def _unwrap_base_model(annotation: Any) -> Optional[type[BaseModel]]:
    if annotation is None:
        return None
    origin = get_origin(annotation)
    if origin is None:
        if inspect.isclass(annotation) and issubclass(annotation, BaseModel):
            return annotation
        return None
    if origin in {list, List, Sequence, Iterable}:
        return _unwrap_base_model(get_args(annotation)[0])
    if origin in {dict, Dict}:
        return _unwrap_base_model(get_args(annotation)[1])
    if origin is Union:
        for arg in get_args(annotation):
            if arg is type(None):
                continue
            candidate = _unwrap_base_model(arg)
            if candidate:
                return candidate
    return None


_UNION_TYPES = (Union,) if UnionType is None else (Union, UnionType)


def _summarize_type(annotation: Any) -> str:
    origin = get_origin(annotation)
    if origin is None:
        if annotation is Ellipsis or annotation is None:
            return "unknown"
        if isinstance(annotation, str):
            return annotation
        return getattr(annotation, "__name__", str(annotation))
    args = get_args(annotation)
    if origin in {list, List, Sequence, Iterable}:
        inner = _summarize_type(args[0]) if args else "Any"
        return f"list[{inner}]"
    if origin in {dict, Dict}:
        key = _summarize_type(args[0]) if len(args) >= 1 else "Any"
        val = _summarize_type(args[1]) if len(args) >= 2 else "Any"
        return f"dict[{key}->{val}]"
    if origin in _UNION_TYPES:
        non_none = [a for a in args if a is not type(None)]
        if not non_none:
            return "None"
        return " | ".join(_summarize_type(a) for a in non_none)
    return str(origin)


# ---------------------------------------------------------------------------
# Tool collection + mapping
# ---------------------------------------------------------------------------


def _collect_tool_metadata(
    toolkit: ToolKitBase, entity_keys: Sequence[str]
) -> dict[str, ToolMetadata]:
    metadata: dict[str, ToolMetadata] = {}
    for owner in _iterate_toolkits(toolkit):
        bound_methods = owner.tools
        tool_objects = owner.get_tools()
        for name, tool_obj in tool_objects.items():
            if name in metadata:
                continue
            tool_type = owner.tool_type(name)
            if tool_type not in {ToolType.READ, ToolType.WRITE}:
                continue
            method = bound_methods[name]
            touched = _detect_entities_for_tool(method, entity_keys)
            summary = _summarize_tool(tool_obj, method)
            metadata[name] = ToolMetadata(
                name=name,
                summary=summary,
                tool_type=tool_type,
                touched_entities=touched,
            )
    return metadata


def _iterate_toolkits(toolkit: ToolKitBase) -> Iterable[ToolKitBase]:
    children = getattr(toolkit, "_toolkits", None)
    if children:
        for child in children:
            yield from _iterate_toolkits(child)
    else:
        yield toolkit


def _detect_entities_for_tool(
    method: Any, entity_keys: Sequence[str]
) -> set[str]:
    func = getattr(method, "__func__", method)
    try:
        source = inspect.getsource(func)
    except (OSError, TypeError):
        return set()
    touched: set[str] = set()
    for key in entity_keys:
        pattern = rf"self(?:\.db)?\.{re.escape(key)}\b"
        if re.search(pattern, source):
            touched.add(key)
    return touched


def _summarize_tool(tool: Tool, method: Any) -> str:
    for candidate in (tool.short_desc, tool.long_desc, inspect.getdoc(method)):
        text = (candidate or "").strip()
        if text:
            return _first_sentence(text)
    return "No description provided."


def _first_sentence(text: str) -> str:
    text = text.strip().replace("\n", " ")
    if not text:
        return ""
    if "." in text:
        idx = text.find(".")
        if idx != -1:
            return text[: idx + 1]
    return text


def _attach_tools_to_entities(
    entities: list[EntitySummary],
    tools: dict[str, ToolMetadata],
    max_tools: int,
) -> None:
    entity_map = {entity.key: entity for entity in entities}
    for tool in tools.values():
        for key in tool.touched_entities:
            entity = entity_map.get(key)
            if entity is None:
                continue
            entry = f"`{tool.name}` — {tool.summary}".strip().rstrip(".") + "."
            if tool.tool_type == ToolType.READ:
                entity.read_tools.append(entry)
            elif tool.tool_type == ToolType.WRITE:
                entity.write_tools.append(entry)

    for entity in entities:
        entity.read_tools = _truncate_list(entity.read_tools, max_tools)
        entity.write_tools = _truncate_list(entity.write_tools, max_tools)


def _collect_general_tools(
    entities: list[EntitySummary],
    tools: dict[str, ToolMetadata],
    max_tools: int,
) -> tuple[list[str], list[str]]:
    mapped = {tool.name for tool in tools.values() if tool.touched_entities}
    read_tools = []
    write_tools = []
    for tool in tools.values():
        if tool.name in mapped:
            continue
        entry = f"`{tool.name}` — {tool.summary}".strip().rstrip(".") + "."
        if tool.tool_type == ToolType.READ:
            read_tools.append(entry)
        elif tool.tool_type == ToolType.WRITE:
            write_tools.append(entry)
    return _truncate_list(read_tools, max_tools), _truncate_list(write_tools, max_tools)


def _truncate_list(items: list[str], max_items: int) -> list[str]:
    if len(items) <= max_items or max_items <= 0:
        return items
    trimmed = items[:max_items]
    trimmed.append(f"(+{len(items) - max_items} more)")
    return trimmed


# ---------------------------------------------------------------------------
# Rendering utilities
# ---------------------------------------------------------------------------


def _render_markdown(
    domain_name: str,
    entities: list[EntitySummary],
    general_read: list[str],
    general_write: list[str],
) -> str:
    lines: list[str] = []
    lines.append(f"## Domain Basics — {domain_name.title()}")
    lines.append(
        "This domain exposes the following data entities and tools. "
        "Use them exactly as described; do not assume additional capabilities."
    )
    if entities:
        lines.append(
            "Allowed top-level patch keys (DB fields): "
            + ", ".join(sorted(entity.key for entity in entities))
            + "."
        )
    for entity in entities:
        lines.append("")
        lines.append(f"### {entity.title}")
        if entity.description:
            lines.append(entity.description)
        if entity.field_summaries:
            lines.append(
                "- Fields: " + "; ".join(entity.field_summaries)
            )
        if entity.read_tools:
            lines.append("- Read tools: " + " ".join(entity.read_tools))
        if entity.write_tools:
            lines.append("- Write tools: " + " ".join(entity.write_tools))
    if general_read or general_write:
        lines.append("")
        lines.append("### General Utilities")
        if general_read:
            lines.append("- Read tools: " + " ".join(general_read))
        if general_write:
            lines.append("- Write tools: " + " ".join(general_write))
    schema_section = _render_schema_section(entities)
    if schema_section:
        lines.append("")
        lines.append(schema_section)
    return "\n".join(lines).strip()


def _render_schema_section(entities: list[EntitySummary]) -> str:
    model_classes = {
        entity.model_cls for entity in entities if entity.model_cls is not None
    }
    if not model_classes:
        return ""
    lines: list[str] = []
    lines.append("### Data Model Schemas")
    lines.append(
        "Use these structures when creating new entities (e.g., populating `required_entities`). "
        "Constraints below are derived from JSON schema (enums/formats/ranges)."
    )
    for model_cls in sorted(model_classes, key=lambda cls: cls.__name__):  # type: ignore[arg-type]
        lines.append(f"#### {model_cls.__name__}")
        lines.append("```json")
        lines.append(_schema_example(model_cls))  # type: ignore[arg-type]
        lines.append("```")
        constraints = _render_schema_constraints(model_cls)  # type: ignore[arg-type]
        if constraints:
            lines.append("Constraints:")
            lines.extend(constraints)
    return "\n".join(lines)


def _schema_example(model_cls: type[BaseModel], *, max_depth: int = 3) -> str:
    example = _build_schema_example(model_cls, depth=0, max_depth=max_depth, seen=set())
    try:
        return json.dumps(example, indent=2)
    except TypeError:
        return "{\n  " + ",\n  ".join(f'"{k}": "{v}"' for k, v in example.items()) + "\n}"


def _render_schema_constraints(model_cls: type[BaseModel]) -> list[str]:
    try:
        schema = model_cls.model_json_schema()
    except Exception:  # pragma: no cover - defensive against custom schemas
        return []
    defs = schema.get("$defs", {}) if isinstance(schema, dict) else {}
    props = schema.get("properties", {}) if isinstance(schema, dict) else {}
    if not isinstance(props, dict):
        return []
    lines: list[str] = []
    for field_name, field_schema in props.items():
        if not isinstance(field_schema, dict):
            continue
        details = _collect_schema_constraints(field_schema, defs)
        if not details:
            continue
        lines.append(f"- {field_name}: " + ", ".join(details))
    return lines


def _collect_schema_constraints(
    schema: dict[str, Any],
    defs: dict[str, Any] | None = None,
    seen_refs: set[str] | None = None,
) -> list[str]:
    details: list[str] = []
    seen = seen_refs if seen_refs is not None else set()

    def _add(label: str, value: Any) -> None:
        details.append(f"{label}={value}")

    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/$defs/") and defs:
        if ref not in seen:
            seen.add(ref)
            ref_name = ref.split("#/$defs/", 1)[1]
            resolved = defs.get(ref_name)
            if isinstance(resolved, dict):
                details.extend(_collect_schema_constraints(resolved, defs, seen))

    if "default" in schema:
        _add("default", schema["default"])
    if "enum" in schema:
        _add("enum", schema["enum"])
    if "const" in schema:
        _add("const", schema["const"])
    if "format" in schema:
        _add("format", schema["format"])
    if "pattern" in schema:
        _add("pattern", schema["pattern"])
    if "minimum" in schema:
        _add("min", schema["minimum"])
    if "exclusiveMinimum" in schema:
        _add("min_exclusive", schema["exclusiveMinimum"])
    if "maximum" in schema:
        _add("max", schema["maximum"])
    if "exclusiveMaximum" in schema:
        _add("max_exclusive", schema["exclusiveMaximum"])
    if "minLength" in schema:
        _add("min_length", schema["minLength"])
    if "maxLength" in schema:
        _add("max_length", schema["maxLength"])
    if "minItems" in schema:
        _add("min_items", schema["minItems"])
    if "maxItems" in schema:
        _add("max_items", schema["maxItems"])

    items = schema.get("items")
    if isinstance(items, dict):
        sub = _collect_schema_constraints(items, defs, seen)
        for entry in sub:
            details.append(f"items.{entry}")

    for key in ("anyOf", "oneOf", "allOf"):
        variants = schema.get(key)
        if isinstance(variants, list):
            for variant in variants:
                if not isinstance(variant, dict):
                    continue
                if variant.get("type") == "null":
                    continue
                sub = _collect_schema_constraints(variant, defs, seen)
                details.extend(sub)

    # Preserve order but drop duplicates.
    seen: set[str] = set()
    deduped: list[str] = []
    for entry in details:
        if entry in seen:
            continue
        seen.add(entry)
        deduped.append(entry)
    return deduped


def _build_schema_example(
    model_cls: type[BaseModel],
    *,
    depth: int,
    max_depth: int,
    seen: set[type[BaseModel]],
) -> dict[str, Any]:
    if depth > max_depth:
        return {model_cls.__name__: "<...>"}  # pragma: no cover
    seen = set(seen)
    seen.add(model_cls)
    example: dict[str, Any] = {}
    for name, field_info in model_cls.model_fields.items():
        example[name] = _placeholder_for_annotation(
            field_info.annotation,
            depth=depth + 1,
            max_depth=max_depth,
            seen=seen,
        )
    return example


def _placeholder_for_annotation(
    annotation: Any,
    *,
    depth: int,
    max_depth: int,
    seen: set[type[BaseModel]],
) -> Any:
    if depth > max_depth:
        return f"<{_summarize_type(annotation)}>"
    origin = get_origin(annotation)
    if origin in {list, List, Sequence, Iterable}:
        inner = get_args(annotation)[0] if get_args(annotation) else Any
        return [
            _placeholder_for_annotation(
                inner, depth=depth + 1, max_depth=max_depth, seen=seen
            )
        ]
    if origin in {dict, Dict}:
        args = get_args(annotation)
        key_type = args[0] if args else Any
        val_type = args[1] if len(args) > 1 else Any
        return {
            f"<{_summarize_type(key_type)}>": _placeholder_for_annotation(
                val_type, depth=depth + 1, max_depth=max_depth, seen=seen
            )
        }
    if inspect.isclass(annotation) and issubclass(annotation, BaseModel):
        if annotation in seen:
            return f"<{annotation.__name__} object>"
        return _build_schema_example(
            annotation, depth=depth + 1, max_depth=max_depth, seen=seen
        )
    return f"<{_summarize_type(annotation)}>"


# ---------------------------------------------------------------------------
# Misc helpers
# ---------------------------------------------------------------------------


def _humanize(text: str) -> str:
    return text.replace("_", " ").title()


def _locate_db(toolkit: ToolKitBase) -> Optional[DB]:
    db = getattr(toolkit, "db", None)
    if db is not None:
        return db
    children = getattr(toolkit, "_toolkits", None)
    if children:
        for child in children:
            db = _locate_db(child)
            if db is not None:
                return db
    return None


_DOC_EXCLUDE_MARKERS = (
    "A base class for creating Pydantic models",
    "!!!",
)


def _safe_docstring(model_cls: type[BaseModel]) -> str:
    doc = inspect.getdoc(model_cls) or ""
    if any(marker in doc for marker in _DOC_EXCLUDE_MARKERS):
        return ""
    return doc
