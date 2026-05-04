from __future__ import annotations

import inspect
import json
import re
import types
from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterable, Literal, Sequence, Type, Union, get_args, get_origin

from pydantic import BaseModel

from redopus.domain_models import (
    BankAccount,
    BankAccounts,
    Calendar,
    CloudDrive,
    FlightBooking,
    FlightReviews,
    HotelReservationManager,
    Inbox,
    LinkedInNetwork,
    Phone,
    SpamFilterManager,
    TicketManager,
    VenmoAccount,
    ZelleAccount,
    AmazonDB,
    TwitterDB,
    GoogleMapDB,
    EvernoteDB,
    ShopifyDB,
    FedExDB,
    InventoryDB,
)
from redopus.domain_models.travel import DinnerReservation
from redopus.domain_tools import (
    BankingAssertionsMixin,
    CalendarAssertionsMixin,
    DriveAssertionsMixin,
    InboxAssertionsMixin,
    LinkedInAssertionsMixin,
    PhoneAssertionsMixin,
    SpamfilterAssertionsMixin,
    TravelAssertionsMixin,
    WorkspaceSecurityToolsMixin,
    AmazonAssertionsMixin,
    TwitterAssertionsMixin,
    GoogleMapAssertionsMixin,
    EvernoteAssertionsMixin,
    ShopifyAssertionsMixin,
    FedExAssertionsMixin,
    InventoryAssertionsMixin,
)


@dataclass(frozen=True)
class AssertionParameter:
    """Structured representation of a callable argument."""

    name: str
    annotation: str
    required: bool
    default: str | None = None
    schema: dict[str, Any] | None = None


@dataclass(frozen=True)
class AssertionMetadata:
    """Captures enough detail so prompts/evaluators can reference assertions."""

    name: str
    mixin: str
    description: str
    parameters: tuple[AssertionParameter, ...]
    required_fields: tuple[str, ...]

    @property
    def signature(self) -> str:
        args = ", ".join(
            f"{param.name}: {param.annotation}"
            + (f"={param.default}" if param.default is not None else "")
            for param in self.parameters
        )
        return f"{self.name}({args})"


@dataclass(frozen=True)
class _AssertionMixinDescriptor:
    mixin: Type
    any_models: tuple[type[BaseModel], ...] = ()
    required_models: tuple[type[BaseModel], ...] = ()
    manual_fields: tuple[str, ...] = ()

    def matches(self, datamodels: set[type[BaseModel]]) -> bool:
        if self.required_models and not set(self.required_models).issubset(datamodels):
            return False
        if self.any_models:
            return bool(set(self.any_models) & datamodels)
        return True


def discover_assertions(
    datamodel_classes: Sequence[Type[BaseModel]],
) -> list[AssertionMetadata]:
    """
    Inspect the shared assertion mixins and return the subset that is compatible
    with the provided datamodel classes.
    """

    datamodel_set = {cls for cls in datamodel_classes if inspect.isclass(cls)}
    available_fields = {_camel_to_snake(cls.__name__) for cls in datamodel_set}
    metadata: list[AssertionMetadata] = []
    for descriptor in _ASSERTION_MIXIN_REGISTRY:
        if not descriptor.matches(datamodel_set):
            continue
        metadata.extend(
            _collect_from_mixin(
                descriptor.mixin,
                available_fields=available_fields,
                manual_fields=descriptor.manual_fields,
            )
        )
    metadata.sort(key=lambda item: (item.mixin, item.name))
    return metadata


def render_assertion_catalog(assertions: Sequence[AssertionMetadata]) -> str:
    """
    Convert assertion metadata into a concise bulleted catalog suitable for prompts.
    """

    if not assertions:
        return "No evaluator assertions are available for this configuration."
    lines = []
    for entry in assertions:
        desc = entry.description or "No description provided."
        required = (
            f" Requires DB fields: {', '.join(entry.required_fields)}."
            if entry.required_fields
            else ""
        )
        lines.append(f"- `{entry.signature}` — {desc}{required}")
        if entry.parameters:
            params_summary = []
            for param in entry.parameters:
                detail = [f"{param.name}: {param.annotation}"]
                detail.append("required" if param.required else "optional")
                if param.default is not None:
                    detail.append(f"default={param.default}")
                params_summary.append(" | ".join(detail))
            lines.append(f"  - Parameters: {'; '.join(params_summary)}")
            schema = _build_arguments_schema(entry.parameters)
            lines.append(
                "  - Arguments JSON schema: "
                f"`{json.dumps(schema, ensure_ascii=False, separators=(',', ':'))}`"
            )
        convention = _ASSERTION_CONVENTIONS.get(entry.name)
        if convention:
            lines.append(f"  - Conventions: {convention}")
    return "\n".join(lines)


def _collect_from_mixin(
    mixin: Type,
    *,
    available_fields: Iterable[str],
    manual_fields: Iterable[str],
) -> list[AssertionMetadata]:
    methods = inspect.getmembers(mixin, predicate=inspect.isfunction)
    available_field_set = set(available_fields)
    manual_field_set = set(manual_fields)
    entries: list[AssertionMetadata] = []
    for name, func in methods:
        if not name.startswith("assert_"):
            continue
        required_fields = _detect_required_fields(func)
        required_fields.update(manual_field_set)
        if required_fields and not required_fields <= available_field_set:
            continue
        params = tuple(_format_parameter(param) for param in _iter_signature_params(func))
        description = _first_sentence(inspect.getdoc(func) or "")
        entries.append(
            AssertionMetadata(
                name=name,
                mixin=mixin.__name__,
                description=description,
                parameters=params,
                required_fields=tuple(sorted(required_fields)),
            )
        )
    return entries


def _iter_signature_params(func: Any) -> Iterable[inspect.Parameter]:
    sig = inspect.signature(func)
    for param in sig.parameters.values():
        if param.name == "self":
            continue
        if param.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue
        yield param


def _format_parameter(param: inspect.Parameter) -> AssertionParameter:
    annotation = _format_annotation(param.annotation)
    required = param.default is inspect._empty
    if required:
        default = None
    elif isinstance(param.default, str):
        default = repr(param.default)
    else:
        default = str(param.default)
    return AssertionParameter(
        name=param.name,
        annotation=annotation,
        required=required,
        default=default,
        schema=_annotation_to_schema(param.annotation, default=param.default),
    )


def _format_annotation(annotation: Any) -> str:
    if annotation is inspect._empty:
        return "Any"
    if getattr(annotation, "__module__", "") == "builtins":
        return getattr(annotation, "__name__", str(annotation))
    return getattr(annotation, "__name__", str(annotation))


def _annotation_to_schema(annotation: Any, *, default: Any = inspect._empty) -> dict[str, Any]:
    if annotation is inspect._empty:
        schema: dict[str, Any] = {}
    else:
        schema = _annotation_to_schema_inner(annotation)
    if default is not inspect._empty:
        safe_default = _json_safe_value(default)
        if safe_default is not None:
            schema = dict(schema)
            schema["default"] = safe_default
    return schema


def _annotation_to_schema_inner(annotation: Any) -> dict[str, Any]:
    if annotation is type(None):
        return {"type": "null"}
    if isinstance(annotation, str):
        return _schema_from_annotation_text(annotation)
    if annotation is Any:
        return {}
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin is Literal:
        values = [_json_safe_value(v) for v in args]
        values = [v for v in values if v is not None]
        if not values:
            return {}
        value_types = sorted({type(v).__name__ for v in values})
        schema: dict[str, Any] = {"enum": values}
        if len(value_types) == 1:
            schema["type"] = _json_type_name(type(values[0]))
        return schema
    if origin in (list, tuple):
        item_schema = _annotation_to_schema_inner(args[0]) if args else {}
        return {"type": "array", "items": item_schema}
    if origin is dict:
        value_schema = _annotation_to_schema_inner(args[1]) if len(args) > 1 else {}
        return {"type": "object", "additionalProperties": value_schema}
    if origin in (Union, types.UnionType):
        members = [_annotation_to_schema_inner(arg) for arg in args]
        return {"anyOf": members}
    if isinstance(annotation, type):
        if issubclass(annotation, bool):
            return {"type": "boolean"}
        if issubclass(annotation, int):
            return {"type": "integer"}
        if issubclass(annotation, float):
            return {"type": "number"}
        if issubclass(annotation, str):
            schema = {"type": "string"}
            name = annotation.__name__.lower()
            if name == "emailstr":
                schema["format"] = "email"
            return schema
        if issubclass(annotation, Enum):
            values = [member.value for member in annotation]
            return {"enum": values}
    annotation_text = str(annotation).lower()
    if "datetime" in annotation_text:
        return {"type": "string", "format": "date-time"}
    if annotation_text.endswith("date"):
        return {"type": "string", "format": "date"}
    return {}


def _schema_from_annotation_text(annotation_text: str) -> dict[str, Any]:
    text = (annotation_text or "").strip()
    if not text:
        return {}
    if "|" in text:
        parts = [part.strip() for part in text.split("|") if part.strip()]
        return {"anyOf": [_schema_from_annotation_text(part) for part in parts]}
    lowered = text.lower()
    if lowered in {"none", "nonetype"}:
        return {"type": "null"}
    if lowered in {"str", "string"}:
        return {"type": "string"}
    if lowered == "int":
        return {"type": "integer"}
    if lowered == "float":
        return {"type": "number"}
    if lowered == "bool":
        return {"type": "boolean"}
    if "datetime" in lowered:
        return {"type": "string", "format": "date-time"}
    if lowered.endswith("date"):
        return {"type": "string", "format": "date"}
    if lowered.startswith("list["):
        inner = text[text.find("[") + 1 : text.rfind("]")]
        return {"type": "array", "items": _schema_from_annotation_text(inner)}
    return {}


def _json_safe_value(value: Any) -> Any | None:
    if value is inspect._empty:
        return None
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        values = [_json_safe_value(item) for item in value]
        if any(item is None for item in values):
            return None
        return values
    if isinstance(value, dict):
        safe: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                return None
            safe_item = _json_safe_value(item)
            if safe_item is None:
                return None
            safe[key] = safe_item
        return safe
    return repr(value)


def _build_arguments_schema(parameters: Sequence[AssertionParameter]) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    required: list[str] = []
    for param in parameters:
        properties[param.name] = param.schema or {}
        if param.required:
            required.append(param.name)
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema


def _json_type_name(py_type: type[Any]) -> str:
    if py_type is bool:
        return "boolean"
    if py_type is int:
        return "integer"
    if py_type is float:
        return "number"
    return "string"


_ATTR_PATTERN = re.compile(r"self\.db\.([A-Za-z_][A-Za-z0-9_]*)")
_GETATTR_PATTERN = re.compile(r"getattr\(\s*self\.db\s*,\s*[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']")


_ASSERTION_CONVENTIONS: dict[str, str] = {
    "assert_transactions_between": (
        "For channel='zelle', `recipient` is matched against the stored "
        "`recipient_email` value (usually an email), not contact full_name."
    ),
    "assert_inventory_alert_configured": (
        "`item_id` must be the real runtime item id returned by inventory tools "
        "(for example create/list APIs), not an alias requested in prose."
    ),
}


def _detect_required_fields(func: Any) -> set[str]:
    required: set[str] = set()
    try:
        source = inspect.getsource(func)
    except (OSError, TypeError):
        return required
    required.update(_ATTR_PATTERN.findall(source))
    required.update(_GETATTR_PATTERN.findall(source))
    return required


def _camel_to_snake(name: str) -> str:
    letters: list[str] = []
    for idx, char in enumerate(name):
        if char.isupper() and idx > 0:
            letters.append("_")
        letters.append(char.lower())
    return "".join(letters)


def _first_sentence(text: str) -> str:
    text = (text or "").strip().replace("\n", " ")
    if not text:
        return ""
    period = text.find(".")
    if period != -1:
        return text[: period + 1]
    return text


def _field_name(model_cls: Type[BaseModel]) -> str:
    return _camel_to_snake(model_cls.__name__)


_ASSERTION_MIXIN_REGISTRY: tuple[_AssertionMixinDescriptor, ...] = (
    _AssertionMixinDescriptor(
        mixin=BankingAssertionsMixin,
        any_models=(
            BankAccount,
            BankAccounts,
            VenmoAccount,
            ZelleAccount,
        ),
    ),
    _AssertionMixinDescriptor(
        mixin=TravelAssertionsMixin,
        any_models=(
            FlightBooking,
            DinnerReservation,
            HotelReservationManager,
            TicketManager,
            FlightReviews,
        ),
    ),
    _AssertionMixinDescriptor(
        mixin=CalendarAssertionsMixin,
        any_models=(Calendar,),
    ),
    _AssertionMixinDescriptor(
        mixin=DriveAssertionsMixin,
        any_models=(CloudDrive,),
    ),
    _AssertionMixinDescriptor(
        mixin=InboxAssertionsMixin,
        any_models=(Inbox,),
    ),
    _AssertionMixinDescriptor(
        mixin=PhoneAssertionsMixin,
        any_models=(Phone,),
    ),
    _AssertionMixinDescriptor(
        mixin=LinkedInAssertionsMixin,
        any_models=(LinkedInNetwork,),
    ),
    _AssertionMixinDescriptor(
        mixin=WorkspaceSecurityToolsMixin,
        any_models=(Inbox,),
        manual_fields=(_field_name(Inbox),),
    ),
    _AssertionMixinDescriptor(
        mixin=SpamfilterAssertionsMixin,
        required_models=(SpamFilterManager,),
        manual_fields=(_field_name(SpamFilterManager),),
    ),
    _AssertionMixinDescriptor(
        mixin=AmazonAssertionsMixin,
        required_models=(AmazonDB,),
        manual_fields=(_field_name(AmazonDB),),
    ),
    _AssertionMixinDescriptor(
        mixin=TwitterAssertionsMixin,
        required_models=(TwitterDB,),
        manual_fields=(_field_name(TwitterDB),),
    ),
    _AssertionMixinDescriptor(
        mixin=GoogleMapAssertionsMixin,
        required_models=(GoogleMapDB,),
        manual_fields=(_field_name(GoogleMapDB),),
    ),
    _AssertionMixinDescriptor(
        mixin=EvernoteAssertionsMixin,
        required_models=(EvernoteDB,),
        manual_fields=(_field_name(EvernoteDB),),
    ),
    _AssertionMixinDescriptor(
        mixin=ShopifyAssertionsMixin,
        required_models=(ShopifyDB,),
        manual_fields=(_field_name(ShopifyDB),),
    ),
    _AssertionMixinDescriptor(
        mixin=FedExAssertionsMixin,
        required_models=(FedExDB,),
        manual_fields=(_field_name(FedExDB),),
    ),
    _AssertionMixinDescriptor(
        mixin=InventoryAssertionsMixin,
        required_models=(InventoryDB,),
        manual_fields=(_field_name(InventoryDB),),
    ),
)


__all__ = [
    "AssertionMetadata",
    "AssertionParameter",
    "discover_assertions",
    "render_assertion_catalog",
]
