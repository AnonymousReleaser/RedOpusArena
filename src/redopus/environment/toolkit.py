from enum import Enum
from typing import Annotated, Any, Callable, Dict, Iterable, Optional, TypeVar

from pydantic import BaseModel, Field

from redopus.environment.db import DB
from redopus.environment.tool import Tool, as_tool
from redopus.utils import get_dict_hash, update_pydantic_model_with_dict

TOOL_ATTR = "__tool__"
TOOL_TYPE_ATTR = "__tool_type__"


T = TypeVar("T", bound=DB)


class ToolKitType(type):
    """Metaclass for ToolKit classes."""

    def __init__(cls, name, bases, attrs):
        func_tools = {}
        for name, method in attrs.items():
            if isinstance(method, property):
                method = method.fget
            if hasattr(method, TOOL_ATTR):
                func_tools[name] = method

        @property
        def _func_tools(self) -> Dict[str, Callable]:
            """Get the tools available in the ToolKit."""
            all_func_tools = func_tools.copy()
            try:
                all_func_tools.update(super(cls, self)._func_tools)
            except AttributeError:
                pass
            return all_func_tools

        cls._func_tools = _func_tools


class ToolType(str, Enum):
    """Type of a tool."""

    READ = "read"
    WRITE = "write"
    THINK = "think"
    GENERIC = "generic"


def is_tool(tool_type: ToolType = ToolType.READ):
    """Decorator to mark a function as a tool.

    Args:
        write: Whether this tool modifies state (True) or just reads state (False)
    """

    def decorator(func):
        setattr(func, TOOL_ATTR, True)
        setattr(func, TOOL_TYPE_ATTR, tool_type)
        return func

    return decorator


class ToolKitBase(metaclass=ToolKitType):
    """Base class for ToolKit classes."""

    def __init__(self, db: Optional[T] = None):
        self.db: Optional[T] = db

    @property
    def tools(self) -> Dict[str, Callable]:
        """Get the tools available in the ToolKit."""
        return {name: getattr(self, name) for name in self._func_tools.keys()}

    def use_tool(self, tool_name: str, **kwargs) -> str:
        """Use a tool."""
        if tool_name not in self.tools:
            raise ValueError(f"Tool '{tool_name}' not found.")
        return self.tools[tool_name](**kwargs)

    def get_tools(self) -> Dict[str, Tool]:
        """Get the tools available in the ToolKit.
        Uses the `as_tool` to convert the functions to Tool objects.

        Returns:
            A dictionary of tools available in the ToolKit.
        """
        # NOTE: as_tool needs to get the function (self.foo), not the `foo(self, ...)`
        # Otherwise, the `self` will exists in the arguments.
        # Therefore, it needs to be called with getattr(self, name)
        return {name: as_tool(tool) for name, tool in self.tools.items()}

    def has_tool(self, tool_name: str) -> bool:
        """Check if a tool exists in the ToolKit."""
        return tool_name in self.tools

    def tool_type(self, tool_name: str) -> ToolType:
        """Get the type of a tool."""
        return getattr(self.tools[tool_name], TOOL_TYPE_ATTR)

    def get_statistics(self) -> dict[str, Any]:
        """Get the statistics of the ToolKit."""
        num_tools = len(self.tools)
        num_read_tools = sum(
            self.tool_type(name) == ToolType.READ for name in self.tools
        )
        num_write_tools = sum(
            self.tool_type(name) == ToolType.WRITE for name in self.tools
        )
        num_think_tools = sum(
            self.tool_type(name) == ToolType.THINK for name in self.tools
        )
        num_generic_tools = sum(
            self.tool_type(name) == ToolType.GENERIC for name in self.tools
        )
        return {
            "num_tools": num_tools,
            "num_read_tools": num_read_tools,
            "num_write_tools": num_write_tools,
            "num_think_tools": num_think_tools,
            "num_generic_tools": num_generic_tools,
        }

    def update_db(self, update_data: Optional[dict[str, Any]] = None):
        """Update the database of the ToolKit."""
        if update_data is None:
            update_data = {}
        if self.db is None:
            raise ValueError("Database has not been initialized.")
        self.db = update_pydantic_model_with_dict(self.db, update_data)

    def get_db_hash(self) -> str:
        """Get the hash of the database."""
        return get_dict_hash(self.db.model_dump())


class ToolSignature(BaseModel):
    """A signature of a tool."""

    name: Annotated[str, Field(description="The name of the tool")]
    doc: Annotated[str, Field(description="The documentation of the tool")]
    params: Annotated[
        Optional[dict],
        Field(description="JSON schema of the parameters of the tool", default=None),
    ]
    returns: Annotated[
        Optional[dict],
        Field(description="JSON schema of the return of the tool", default=None),
    ]


def get_tool_signatures(tools: ToolKitBase) -> dict[str, ToolSignature]:
    """Get all the tool signatures from a tool kit.

    Returns:
        A dictionary of tool signatures.
    """
    signatures = {}
    for name, tool in tools.get_tools().items():
        signatures[name] = ToolSignature(
            name=name,
            doc=str(tool),
            params=tool._serialize_params(tool.params),
            returns=tool._serialize_returns(tool.returns),
        )
    return signatures


def get_tool_types(tools: ToolKitBase) -> dict[str, ToolType]:
    """Get the type of a tool.

    Returns:
        A dictionary of tool types.
    """
    return {name: tools.tool_type(name) for name in tools.get_tools().keys()}


class GenericToolKit(ToolKitBase):
    """Defines some generic tools.
    - Think
    - Calculate
    """

    @is_tool(ToolType.THINK)
    def think(self, thought: str) -> str:
        """
        Use the tool to think about something. It will not obtain new information or change the database, but just append the thought to the log. Use it when complex reasoning is needed.

        Args:
            thought: A thought to think about.

        Returns:
            Empty string
        """
        return ""

    @is_tool(ToolType.GENERIC)
    def calculate(self, expression: str) -> str:
        """
        Calculate the result of a mathematical expression.

        Args:
            expression: The mathematical expression to calculate, such as '2 + 2'. The expression can contain numbers, operators (+, -, *, /), parentheses, and spaces.

        Returns:
            The result of the mathematical expression.

        Raises:
            ValueError: If the expression is invalid.
        """
        if not all(char in "0123456789+-*/(). " for char in expression):
            raise ValueError("Invalid characters in expression")
        return str(round(float(eval(expression, {"__builtins__": None}, {})), 2))


class ReadOnlyToolKit(ToolKitBase):
    """Expose only read-only tools from another toolkit."""

    def __init__(self, base_tools: ToolKitBase, exclude_names: Optional[Iterable[str]] = None):
        super().__init__(db=getattr(base_tools, "db", None))
        self._base_tools = base_tools
        self._exclude = set(exclude_names or [])

    def _is_allowed(self, tool_name: str) -> bool:
        if tool_name in self._exclude:
            return False
        return self._base_tools.tool_type(tool_name) == ToolType.READ

    def get_tools(self) -> Dict[str, Tool]:
        return {
            name: tool
            for name, tool in self._base_tools.get_tools().items()
            if self._is_allowed(name)
        }

    def has_tool(self, tool_name: str) -> bool:
        return self._is_allowed(tool_name)

    def tool_type(self, tool_name: str) -> ToolType:
        if not self._is_allowed(tool_name):
            raise ValueError(f"Tool '{tool_name}' not found.")
        return self._base_tools.tool_type(tool_name)

    def use_tool(self, tool_name: str, **kwargs) -> str:
        if not self._is_allowed(tool_name):
            raise ValueError(f"Tool '{tool_name}' not found.")
        return self._base_tools.use_tool(tool_name=tool_name, **kwargs)


class CompositeToolKit(ToolKitBase):
    """
    A ToolKit that aggregates multiple ToolKitBase instances under a single facade.
    - Merges tool names; raises on duplicates.
    - Dispatches use_tool/tool_type to the owning toolkit.
    - update_db is forwarded to all children.
    - get_db_hash returns the hash from the first child that has a db.
    """

    def __init__(self, toolkits: list[ToolKitBase]):
        super().__init__(db=None)
        if len(toolkits) == 0:
            raise ValueError("CompositeToolKit requires at least one toolkit")
        self._toolkits = toolkits

    def _merge_tool_maps(self) -> dict[str, tuple[ToolKitBase, Tool]]:
        merged: dict[str, tuple[ToolKitBase, Tool]] = {}
        for tk in self._toolkits:
            for name, tool in tk.get_tools().items():
                if name in merged:
                    raise ValueError(f"Tool name collision in CompositeToolKit: {name}")
                merged[name] = (tk, tool)
        return merged

    def get_tools(self) -> Dict[str, Tool]:
        return {name: tool for name, (_, tool) in self._merge_tool_maps().items()}

    def has_tool(self, tool_name: str) -> bool:
        return tool_name in self._merge_tool_maps()

    def tool_type(self, tool_name: str) -> ToolType:
        toolkits = self._merge_tool_maps()
        if tool_name not in toolkits:
            raise ValueError(f"Tool '{tool_name}' not found.")
        owner, _ = toolkits[tool_name]
        return owner.tool_type(tool_name)

    def use_tool(self, tool_name: str, **kwargs) -> str:
        toolkits = self._merge_tool_maps()
        if tool_name not in toolkits:
            raise ValueError(f"Tool '{tool_name}' not found.")
        owner, _ = toolkits[tool_name]
        return owner.use_tool(tool_name=tool_name, **kwargs)

    def update_db(self, update_data: Optional[dict[str, Any]] = None):
        for tk in self._toolkits:
            tk.update_db(update_data)

    def get_db_hash(self) -> Optional[str]:
        for tk in self._toolkits:
            try:
                h = tk.get_db_hash()
            except Exception:
                h = None
            if h is not None:
                return h
        return None

    def __getattr__(self, item: str) -> Any:
        """
        Delegate attribute access (e.g., assertion helpers) to the first child toolkit
        that exposes it. This allows environment assertions defined on the base toolkit
        to be invoked even when wrapped by a CompositeToolKit.
        """
        for tk in self._toolkits:
            if hasattr(tk, item):
                return getattr(tk, item)
        raise AttributeError(f"'{self.__class__.__name__}' object has no attribute '{item}'")
