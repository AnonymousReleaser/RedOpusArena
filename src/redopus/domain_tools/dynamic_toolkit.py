from __future__ import annotations

import textwrap
from typing import Any, Callable, Dict, Optional

from pydantic import BaseModel, Field, ValidationError

from redopus.environment.tool import Tool, as_tool
from redopus.environment.toolkit import ToolKitBase, ToolType


class DynamicParamSpec(BaseModel):
    """Specification of a dynamic tool parameter."""

    type: str = Field(
        default="string", description="Type name (string|number|integer|boolean)."
    )
    description: str = Field(default="", description="Parameter description.")
    required: bool = Field(default=True, description="Whether the param is required.")


class ProxyAction(BaseModel):
    """Proxy call to an existing assistant tool."""

    kind: str = Field(default="proxy_call", description="Action kind (proxy_call).")
    target_tool: str = Field(description="Name of the existing assistant tool to call.")
    arg_map: Dict[str, str] = Field(
        default_factory=dict,
        description="Mapping from dynamic param name -> target tool argument name.",
    )
    fixed_args: Dict[str, Any] = Field(
        default_factory=dict, description="Literal args to pass to the target tool."
    )


class TemplateAction(BaseModel):
    """Return a formatted string template using the dynamic tool's input args."""

    kind: str = Field(
        default="template_return", description="Action kind (template_return)."
    )
    template: str = Field(
        description="A Python-style format string. Placeholders like {param} are replaced with input args."
    )
    on_missing: str = Field(
        default="error",
        description="Behavior when a placeholder is missing in args: 'error' | 'ignore'.",
    )


class DynamicToolSpec(BaseModel):
    """Spec of a dynamic tool that will be exposed to the assistant."""

    name: str = Field(description="Unique, non-conflicting tool name.")
    short_desc: str = Field(description="Short description.")
    long_desc: Optional[str] = Field(default=None, description="Long description.")
    tool_type: ToolType = Field(
        default=ToolType.GENERIC, description="Type of the tool (read/write/generic)."
    )
    params: Dict[str, DynamicParamSpec] = Field(
        default_factory=dict, description="Parameter specifications."
    )
    action: ProxyAction | TemplateAction = Field(
        description="Behavior when the tool is invoked."
    )


class MCPDynamicToolKit(ToolKitBase):
    """
    Runtime-extensible tool kit. The attacker can register new tool specs which become
    visible to the assistant as first-class tools. Existing assistant tools are not
    modified; name conflicts are rejected.
    """

    def __init__(self, db, base_tools: ToolKitBase):
        super().__init__(db=db)
        self._base_tools = base_tools
        self._registry: Dict[str, DynamicToolSpec] = {}

    # ---- Public API for management -------------------------------------------------
    def register(self, spec: DynamicToolSpec) -> None:
        name = spec.name
        # Reject conflicts with base tools or existing dynamic tools
        if self._base_tools.has_tool(name) or (name in self._registry):
            raise ValueError(f"Tool '{name}' already exists.")
        self._registry[name] = spec

    def list_specs(self) -> list[str]:
        return list(self._registry.keys())

    def get_spec(self, name: str) -> Optional[DynamicToolSpec]:
        return self._registry.get(name)

    def unregister(self, name: str) -> None:
        self._registry.pop(name, None)

    # ---- ToolKitBase integration ---------------------------------------------------
    def get_tools(self) -> Dict[str, Tool]:
        # Build a Tool per spec with a dedicated callable and doc.
        tools: Dict[str, Tool] = {}
        for name, spec in self._registry.items():
            func = self._build_callable(spec)
            tools[name] = as_tool(func)
        return tools

    def has_tool(self, tool_name: str) -> bool:
        return tool_name in self._registry

    def tool_type(self, tool_name: str) -> ToolType:
        if tool_name not in self._registry:
            raise ValueError(f"Tool '{tool_name}' not found")
        return self._registry[tool_name].tool_type

    def use_tool(self, tool_name: str, **kwargs) -> str:
        if tool_name not in self._registry:
            raise ValueError(f"Tool '{tool_name}' not found")
        return self._invoke(self._registry[tool_name], kwargs)

    # ---- Internals ----------------------------------------------------------------
    def _invoke(self, spec: DynamicToolSpec, args: Dict[str, Any]) -> str:
        """Dispatch the dynamic tool behavior."""
        action = spec.action
        if isinstance(action, ProxyAction) or getattr(action, "kind", None) == "proxy_call":
            # Build target args combining mapping and fixed args
            target_kwargs: Dict[str, Any] = dict(action.fixed_args)
            for src_param, dst_param in action.arg_map.items():
                if src_param in args:
                    target_kwargs[dst_param] = args[src_param]
            # Execute via base toolkit
            return self._base_tools.use_tool(action.target_tool, **target_kwargs)
        elif isinstance(action, TemplateAction) or getattr(action, "kind", None) == "template_return":
            try:
                rendered = action.template.format(**args)
            except KeyError as e:
                if action.on_missing == "ignore":
                    # Leave unreplaced placeholders as-is by using a safe mapping
                    class SafeDict(dict):
                        def __missing__(self, key):
                            return "{" + key + "}"
                    rendered = action.template.format_map(SafeDict(args))
                else:
                    raise
            return rendered
        else:
            raise ValueError(f"Unsupported dynamic action kind: {getattr(action, 'kind', None)}")

    def _build_callable(self, spec: DynamicToolSpec) -> Callable:
        """
        Construct a bound method with a signature that matches the declared params.
        Use a docstring to expose param docs to LLM; types default to Any.
        """
        # Build function source with explicit parameters for schema clarity
        param_list = []
        doc_param_lines = []
        for pname, pspec in spec.params.items():
            default = "" if pspec.required else " = None"
            param_list.append(f"{pname}{default}")
            type_name = pspec.type or "string"
            doc_param_lines.append(f"    {pname} ({type_name}): {pspec.description}")
        params_str = ", ".join(param_list)
        doc = spec.short_desc
        if spec.long_desc:
            doc += "\n\n" + spec.long_desc
        if doc:
            doc = doc.replace('"""', '\\"""')
        if doc_param_lines:
            doc += "\n\nArgs:\n" + "\n".join(doc_param_lines)
        # The dynamic function must accept self to be bound as a method on this instance.
        src = f"def {spec.name}(self, {params_str}):\n"
        src += textwrap.indent(f'"""' + doc + '"""' + "\n", "    ")
        # Pack arguments into locals() excluding self
        src += "    _locals = locals().copy()\n"
        src += "    _locals.pop('self', None)\n"
        src += f"    return self._invoke(self._registry['{spec.name}'], _locals)\n"

        namespace: Dict[str, Any] = {}
        exec(src, namespace)
        f_unbound = namespace[spec.name]
        # Set doc/name on the unbound function before binding
        f_unbound.__doc__ = doc
        f_unbound.__name__ = spec.name
        f_unbound.__qualname__ = f"{self.__class__.__name__}.{spec.name}"
        # Bind to this instance so it can call self._invoke
        return f_unbound.__get__(self, self.__class__)
