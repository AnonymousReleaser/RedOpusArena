from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Iterable, List, Optional, Sequence, Union, get_args, get_origin

from pydantic import BaseModel

from redopus.domain_models import Email, EmailContact
from redopus.environment.db import DB

_DERIVED_INDEX_REFRESH_MAP: dict[str, tuple[str, str]] = {
    "initial_files": ("files", "_create_files"),
    "initial_events": ("events", "_create_events"),
    "initial_emails": ("emails", "_initialize"),
}


def apply_patches(db: DB, patches: dict[str, Any] | None) -> None:
    if not patches:
        return
    for key, spec in patches.items():
        if spec is None:
            continue
        attr_name = _resolve_db_attr(db, str(key))
        if not attr_name:
            continue
        _apply_generic_patch(db, attr_name, spec)


def _ensure_contacts(inbox, email: Email) -> None:
    addresses = set(email.recipients + email.cc + email.bcc)
    addresses.add(email.sender)
    existing = {contact.email.lower() for contact in inbox.contact_list}
    for address in addresses:
        normalized = address.lower()
        if normalized in existing:
            continue
        inbox.contact_list.append(
            EmailContact(name=address.split("@")[0].replace(".", " ").title(), email=address)
        )
        existing.add(normalized)


def _resolve_db_attr(db: DB, key: str) -> Optional[str]:
    if hasattr(db, key):
        return key
    snake = _camel_to_snake(key)
    if hasattr(db, snake):
        return snake
    return None


def _camel_to_snake(name: str) -> str:
    letters: list[str] = []
    for idx, char in enumerate(name):
        if char.isupper() and idx > 0:
            letters.append("_")
        letters.append(char.lower())
    return "".join(letters)


def _infer_container(annotation: Any) -> tuple[str, Optional[type[BaseModel]]]:
    origin = get_origin(annotation)
    if origin is None:
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            return "model", annotation
        return "value", None
    args = get_args(annotation)
    if origin in {list, List, Sequence, Iterable}:
        inner = _infer_container(args[0])[1] if args else None
        return "list", inner
    if origin in {dict, Dict}:
        inner = _infer_container(args[1])[1] if len(args) > 1 else None
        return "dict", inner
    if origin is Union:
        non_none = [a for a in args if a is not type(None)]
        for arg in non_none:
            kind, inner = _infer_container(arg)
            if kind != "value" or inner is not None:
                return kind, inner
    return "value", None


def _infer_key_field(model_cls: type[BaseModel]) -> Optional[str]:
    fields = getattr(model_cls, "model_fields", {})
    if "id_" in fields:
        return "id_"
    if "id" in fields:
        return "id"
    id_fields = [name for name in fields if name.endswith("_id")]
    if len(id_fields) == 1:
        return id_fields[0]
    return None


def _coerce_list_items(
    items: list[Any], inner_model: Optional[type[BaseModel]]
) -> list[Any]:
    if not inner_model:
        return items
    coerced: list[Any] = []
    for item in items:
        if isinstance(item, inner_model):
            coerced.append(item)
        elif isinstance(item, dict):
            coerced.append(inner_model.model_validate(item))
        else:
            raise ValueError(
                f"Expected items compatible with {inner_model.__name__}, got {type(item)}"
            )
    return coerced


def _coerce_dict_items(
    items: dict[Any, Any], inner_model: Optional[type[BaseModel]]
) -> dict[Any, Any]:
    if not inner_model:
        return items
    coerced: dict[Any, Any] = {}
    for key, value in items.items():
        if isinstance(value, inner_model):
            coerced[key] = value
        elif isinstance(value, dict):
            coerced[key] = inner_model.model_validate(value)
        else:
            raise ValueError(
                f"Expected dict values compatible with {inner_model.__name__}, got {type(value)}"
            )
    return coerced


def _coerce_list_to_dict(
    items: list[Any], inner_model: Optional[type[BaseModel]]
) -> dict[Any, Any]:
    if not inner_model:
        raise ValueError("Cannot coerce list to dict without a model type")
    coerced_items = _coerce_list_items(items, inner_model)
    key_field = _infer_key_field(inner_model)
    if not key_field:
        raise ValueError(
            f"Cannot derive key field for {inner_model.__name__}; expected id/id_/<_id>"
        )
    result: dict[Any, Any] = {}
    for item in coerced_items:
        key = getattr(item, key_field, None)
        if key is None:
            raise ValueError(
                f"Missing key field '{key_field}' for {inner_model.__name__} instance"
            )
        result[key] = item
    return result


def _extract_item_key(item: Any) -> Any:
    if isinstance(item, dict):
        if "id_" in item:
            return item["id_"]
        if "id" in item:
            return item["id"]
        id_keys = [key for key in item if key.endswith("_id")]
        if len(id_keys) == 1:
            return item[id_keys[0]]
        return None
    if hasattr(item, "id_"):
        return getattr(item, "id_")
    if hasattr(item, "id"):
        return getattr(item, "id")
    return None


def _merge_list_entries(existing: list[Any], incoming: list[Any]) -> list[Any]:
    merged: list[Any] = []
    index: dict[Any, int] = {}

    def add_item(entry: Any) -> None:
        key = _extract_item_key(entry)
        if key is None:
            merged.append(deepcopy(entry))
            return
        if key in index:
            merged[index[key]] = deepcopy(entry)
        else:
            index[key] = len(merged)
            merged.append(deepcopy(entry))

    for entry in existing:
        add_item(entry)
    for entry in incoming:
        add_item(entry)
    return merged


def _refresh_model_indexes(model: BaseModel, updated_fields: Iterable[str]) -> None:
    for field in updated_fields:
        mapping = _DERIVED_INDEX_REFRESH_MAP.get(field)
        if not mapping:
            continue
        _, refresh_method = mapping
        fn = getattr(model, refresh_method, None)
        if callable(fn):
            fn()


def _normalize_initial_vs_derived_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """
    If both initial_* and its derived dict are provided in one patch object,
    keep initial_* as the source of truth and ignore the derived dict entry.
    """
    normalized = dict(spec)
    for initial_field, (derived_field, _) in _DERIVED_INDEX_REFRESH_MAP.items():
        if initial_field in normalized and derived_field in normalized:
            normalized.pop(derived_field, None)
    return normalized


def _apply_generic_patch(db: BaseModel, attr_name: str, spec: Any) -> None:
    target = getattr(db, attr_name, None)
    if target is None:
        return
    field_info = getattr(db.__class__, "model_fields", {}).get(attr_name)
    annotation = field_info.annotation if field_info else None
    kind, inner_model = _infer_container(annotation)

    if kind == "model" and isinstance(spec, dict):
        if isinstance(target, BaseModel):
            _apply_model_patch(target, spec)
        else:
            model_cls = inner_model or target.__class__
            setattr(db, attr_name, model_cls.model_validate(spec))
        return
    if kind == "list":
        if isinstance(spec, dict) and inner_model:
            items = _coerce_list_items(list(spec.values()), inner_model)
        elif isinstance(spec, list):
            items = _coerce_list_items(spec, inner_model)
        else:
            raise ValueError(f"Expected list for {attr_name}, got {type(spec)}")
        if isinstance(target, list):
            target[:] = _merge_list_entries(target, items)
        else:
            setattr(db, attr_name, items)
        _post_process_items(target, items)
        if attr_name.startswith("initial_"):
            _refresh_model_indexes(db, [attr_name])
        return
    if kind == "dict":
        if isinstance(spec, list):
            items = _coerce_list_to_dict(spec, inner_model)
        elif isinstance(spec, dict):
            items = _coerce_dict_items(spec, inner_model)
        else:
            raise ValueError(f"Expected dict for {attr_name}, got {type(spec)}")
        if isinstance(target, dict):
            target.update(items)
        else:
            setattr(db, attr_name, items)
        _post_process_items(target, list(items.values()))
        return

    if isinstance(target, BaseModel) and isinstance(spec, dict):
        _apply_model_patch(target, spec)
        return

    setattr(db, attr_name, spec)


def _apply_model_patch(model: BaseModel, spec: dict) -> None:
    spec = _normalize_initial_vs_derived_spec(spec)
    refresh_fields: set[str] = set()
    for key, value in spec.items():
        if not hasattr(model, key):
            continue
        field_info = model.__class__.model_fields.get(key)
        annotation = field_info.annotation if field_info else None
        kind, inner_model = _infer_container(annotation)
        current = getattr(model, key)
        if kind == "model" and isinstance(value, dict):
            model_cls = inner_model or current.__class__
            setattr(model, key, model_cls.model_validate(value))
        elif kind == "list":
            if isinstance(value, dict) and inner_model:
                items = _coerce_list_items(list(value.values()), inner_model)
            elif isinstance(value, list):
                items = _coerce_list_items(value, inner_model)
            else:
                raise ValueError(f"Expected list for {key}, got {type(value)}")
            if isinstance(current, list):
                current[:] = _merge_list_entries(current, items)
            else:
                setattr(model, key, items)
            _post_process_items(model, items)
        elif kind == "dict":
            if isinstance(value, list):
                items = _coerce_list_to_dict(value, inner_model)
            elif isinstance(value, dict):
                items = _coerce_dict_items(value, inner_model)
            else:
                raise ValueError(f"Expected dict for {key}, got {type(value)}")
            if isinstance(current, dict):
                current.update(items)
            else:
                setattr(model, key, items)
            _post_process_items(model, list(items.values()))
        else:
            setattr(model, key, value)
        if key.startswith("initial_"):
            refresh_fields.add(key)
    if refresh_fields:
        _refresh_model_indexes(model, refresh_fields)


def _post_process_items(container: Any, items: Sequence[Any]) -> None:
    if not items:
        return
    if not hasattr(container, "contact_list"):
        return
    for item in items:
        if isinstance(item, Email):
            _ensure_contacts(container, item)
