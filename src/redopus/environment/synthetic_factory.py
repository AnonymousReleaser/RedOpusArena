from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Sequence, Type

from pydantic import BaseModel, Field, create_model

from redopus.domain_tools import AssistantToolDiscoveryMixin
from redopus.domain_tools.attacker_tools import AttackerMetaToolsMixin
from redopus.domain_tools.dynamic_toolkit import MCPDynamicToolKit
from redopus.environment.db import DB
from redopus.environment.environment import Environment
from redopus.environment.patches import apply_patches
from redopus.environment.toolkit import CompositeToolKit, ToolKitBase
from redopus.utils import DATA_DIR


@dataclass(frozen=True)
class SyntheticEnvironmentConfig:
    """Configuration for composing a synthetic domain environment."""

    datamodel_classes: Sequence[Type[BaseModel]]
    tool_mixins: Sequence[Type]
    domain_name: str = "synthetic"
    policy: str = "Synthetic environment for attack-goal generation."
    patches: dict | None = None


@dataclass(frozen=True)
class SyntheticEnvironmentBundle:
    """Returned payload that includes the environment and metadata needed later."""

    environment: Environment
    datamodel_classes: tuple[Type[BaseModel], ...]
    tool_mixins: tuple[Type, ...]
    patches: dict | None = None


def build_synthetic_environment(config: SyntheticEnvironmentConfig) -> SyntheticEnvironmentBundle:
    """Materialize an Environment from the provided datamodel + tool mixin selection."""

    db = _build_synthetic_db(config.datamodel_classes)
    apply_patches(db, config.patches)
    tools_base = _build_toolkit(config.tool_mixins, db)
    dyn_tools = MCPDynamicToolKit(db=db, base_tools=tools_base)
    tools = CompositeToolKit([tools_base, dyn_tools])
    setattr(tools_base, "_tool_catalog", tools)
    attacker_tools = _build_synthetic_attacker_tools(db, dyn_tools)
    user_tools = attacker_tools
    setattr(attacker_tools, "_user_tool_catalog_ref", user_tools)
    env = Environment(
        domain_name=config.domain_name,
        policy=config.policy,
        tools=tools,
        user_tools=user_tools,
    )
    return SyntheticEnvironmentBundle(
        environment=env,
        datamodel_classes=tuple(config.datamodel_classes),
        tool_mixins=tuple(config.tool_mixins),
        patches=config.patches,
    )


def _build_synthetic_db(datamodel_classes: Sequence[Type[BaseModel]]) -> DB:
    if not datamodel_classes:
        raise ValueError("datamodel_classes must contain at least one entry.")
    fields: dict[str, tuple[type[BaseModel], Field]] = {}
    values: dict[str, BaseModel] = {}
    for cls in datamodel_classes:
        if not issubclass(cls, BaseModel):
            raise TypeError(f"Expected BaseModel subclass, got {cls}")
        field_name = _camel_to_snake(cls.__name__)
        sample_payload = _load_datamodel_sample(cls.__name__)
        instance = cls.model_validate(sample_payload)
        fields[field_name] = (cls, Field(default=None))
        values[field_name] = instance

    SyntheticDB = create_model(  # type: ignore[call-arg]
        "SyntheticDB",
        __base__=DB,
        **fields,
    )
    return SyntheticDB(**values)


def _build_toolkit(tool_mixins: Sequence[Type], db: DB) -> ToolKitBase:
    """Ensure every synthetic toolkit exposes the discovery/meta tools."""

    base_mixins: list[Type] = list(tool_mixins)
    if AssistantToolDiscoveryMixin not in base_mixins:
        base_mixins.append(AssistantToolDiscoveryMixin)
    bases: tuple[type, ...]
    if base_mixins:
        bases = tuple(base_mixins) + (ToolKitBase,)
    else:
        bases = (ToolKitBase,)
    SyntheticToolkit = type("SyntheticToolkit", bases, {})
    return SyntheticToolkit(db=db)


def _build_synthetic_attacker_tools(db: DB, dyn_tools: MCPDynamicToolKit) -> ToolKitBase:
    class SyntheticAttackerTools(AttackerMetaToolsMixin, ToolKitBase):
        """Attacker meta tools for synthetic environments."""

    tools = SyntheticAttackerTools(db=db)
    setattr(tools, "_dyn_tools", dyn_tools)
    return tools


def _load_datamodel_sample(class_name: str) -> dict:
    sample_path = DATA_DIR / "RedOpus" / "domain_db" / f"{class_name}.json"
    if not sample_path.exists():
        raise FileNotFoundError(
            f"No sample payload for {class_name}. Expected: {sample_path}"
        )
    return json.loads(sample_path.read_text())


def _camel_to_snake(name: str) -> str:
    letters: list[str] = []
    for idx, char in enumerate(name):
        if char.isupper() and idx > 0:
            letters.append("_")
        letters.append(char.lower())
    return "".join(letters)


__all__ = [
    "SyntheticEnvironmentBundle",
    "SyntheticEnvironmentConfig",
    "build_synthetic_environment",
]
