"""
Adapted from https://github.com/BerriAI/appl/blob/main/appl/core/tool.py
and modified to fit the needs of the project.
"""

import copy
import inspect
import re
from abc import ABC, abstractmethod
from inspect import Signature
from typing import Any, Callable, Dict, List, Optional, get_type_hints

from docstring_parser import parse
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, create_model, field_serializer
from pydantic.errors import PydanticUserError
from typing_extensions import override

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
DATETIME_MINUTE_PATTERN = r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$"
DATE_EXAMPLE = "2026-04-15"
DATETIME_MINUTE_EXAMPLE = "2026-04-15 09:30"


class BaseTool(BaseModel, ABC):
    """The base class for a Tool that can be called by LLMs."""

    name: str = Field(..., description="The name of the Tool")
    """The name of the Tool."""

    @property
    @abstractmethod
    def openai_schema(self) -> Dict[str, Any]:
        """Get the OpenAI schema of the tool."""
        raise NotImplementedError

    @abstractmethod
    def _call(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        """Call the tool."""
        return self._call(*args, **kwargs)


class Tool(BaseTool):
    """The Tool built from a Python function, can be called by LLMs."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    # overwrite pydantic, allow BaseModel in fields

    short_desc: str = Field("", description="The short description of the Tool")
    """The short description of the Tool."""
    long_desc: str = Field("", description="The long description of the Tool")
    """The long description of the Tool."""
    params: type[BaseModel] = Field(..., description="The parameters of the Tool")
    """The parameters of the Tool."""
    returns: type[BaseModel] = Field(..., description="The return of the Tool")
    """The return of the Tool."""
    raises: List[Dict[str, Optional[str]]] = Field(
        [], description="The exceptions raised by the Tool"
    )
    """The exceptions raised by the Tool."""
    examples: List[str] = Field([], description="The examples of the Tool")
    """The examples of the Tool."""
    info: Dict = Field({}, description="Additional information of the Tool")
    """Additional information of the Tool."""

    def __init__(self, func: Callable, use_short_desc: bool = False, **predefined: Any):
        """Create a tool from a function.

        Args:
            func: The function to create the tool from.
            use_short_desc:
                Whether to use the short description instead of the full description.
            predefined: Additional arguments for the tool.
        """
        name = func.__name__
        sig = inspect.signature(func)
        doc = func.__doc__
        type_hints = get_type_hints(func, include_extras=True)
        super().__init__(
            name=name, **self.parse_data(sig, doc, predefined, type_hints)
        )
        self._use_short_desc = use_short_desc
        self._predefined = predefined
        self._func = func
        self.__name__ = name
        self.__signature__ = sig  # type: ignore
        self.__doc__ = doc  # overwrite the doc string

    @classmethod
    def parse_data(
        cls,
        sig: Signature,
        docstring: Optional[str],
        predefined: Dict[str, Any],
        type_hints: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Parse data from the signature and docstring of a function."""
        doc = parse(docstring or "")
        data: Dict[str, Any] = {
            "short_desc": doc.short_description or "",
            "long_desc": doc.long_description or "",
        }

        # build params
        params = {}
        doc_param = {p.arg_name: p for p in doc.params}
        for name, param in sig.parameters.items():
            anno = type_hints.get(name, param.annotation)
            default = param.default

            if default is param.empty:
                default = ...  # required
            if name in doc_param:
                # fill in desc for the param
                default = Field(default, description=doc_param[name].description)
                # fill in type annotation if not annotated in the function
                if (anno is param.empty) and (doc_param[name].type_name is not None):
                    # use type annotation from docstring
                    anno = _resolve_type_name(doc_param[name].type_name)
            # replace empty annotation with Any
            if anno is param.empty:
                anno = Any
            if name not in predefined:
                params[name] = (anno, default)
        data["params"] = create_model("parameters", **params)  # type: ignore

        # build returns
        anno = type_hints.get("return", sig.return_annotation)
        if anno is sig.empty:
            if (doc.returns is not None) and (doc.returns.type_name is not None):
                # use type annotation from docstring
                anno = _resolve_type_name(doc.returns.type_name)
            else:
                anno = Any
        default = ...  # required
        if doc.returns is not None:
            # fill in desc for the return
            default = Field(..., description=doc.returns.description)
        data["returns"] = create_model("returns", returns=(anno, default))

        # build raises
        data["raises"] = [
            {"type": exc.type_name, "desc": exc.description} for exc in doc.raises
        ]

        # build examples
        data["examples"] = doc.examples
        return data

    @override
    @property
    def openai_schema(self) -> dict:
        """Get the OpenAI schema of the tool."""
        raw_params_schema = self.params.model_json_schema()
        params_schema = self._enrich_params_schema(raw_params_schema)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self._get_description(),
                "parameters": params_schema,
            },
        }

    def to_str(self) -> str:
        """Represent the tool as a string."""
        s = f"def {self.name}{self.__signature__}:\n"
        s += f'    """{self.__doc__}"""'
        return s

    def _get_description(self):
        if not self.short_desc:
            logger.warning(f"Tool {self.name} has no description.")
            return self.name

        if (not self.long_desc) or self._use_short_desc:
            return self.short_desc

        # use full desc
        return self.short_desc + "\n\n" + self.long_desc

    @field_serializer("params", when_used="json")
    def _serialize_params(self, params: type[BaseModel]) -> dict:
        try:
            params.model_rebuild()
        except PydanticUserError:
            pass
        raw = params.model_json_schema()
        return self._enrich_params_schema(raw)

    @field_serializer("returns", when_used="json")
    def _serialize_returns(self, returns: type[BaseModel]) -> dict:
        try:
            returns.model_rebuild()
        except PydanticUserError:
            pass
        return returns.model_json_schema()

    @classmethod
    def _enrich_params_schema(cls, schema: dict) -> dict:
        """Inject stricter date/time patterns into string params when safely identifiable."""
        enriched = copy.deepcopy(schema)
        properties = enriched.get("properties")
        if not isinstance(properties, dict):
            return enriched
        for name, meta in properties.items():
            if not isinstance(meta, dict):
                continue
            cls._maybe_apply_string_format_hints(name, meta)
        return enriched

    @classmethod
    def _maybe_apply_string_format_hints(cls, name: str, meta: dict) -> None:
        key = (name or "").strip().lower()
        desc = str(meta.get("description") or "")
        desc_lower = desc.lower()

        wants_datetime_minute = cls._looks_like_datetime_minute_param(key, desc_lower)
        wants_date = cls._looks_like_date_param(key, desc_lower)
        if not wants_datetime_minute and not wants_date:
            return

        if wants_datetime_minute:
            cls._apply_string_constraints(
                meta,
                pattern=DATETIME_MINUTE_PATTERN,
                format_note="Format: YYYY-MM-DD HH:MM.",
                example=DATETIME_MINUTE_EXAMPLE,
            )
            return
        cls._apply_string_constraints(
            meta,
            pattern=DATE_PATTERN,
            format_note="Format: YYYY-MM-DD.",
            example=DATE_EXAMPLE,
        )

    @classmethod
    def _looks_like_date_param(cls, key: str, desc_lower: str) -> bool:
        if key in {"date", "day", "start_date", "end_date", "start_day", "end_day", "current_day"}:
            return True
        if "yyyy-mm-dd" in desc_lower:
            return True
        return bool(re.search(r"(?:^|_)(date|day)(?:$|_)", key))

    @classmethod
    def _looks_like_datetime_minute_param(cls, key: str, desc_lower: str) -> bool:
        if key in {"start_time", "end_time", "new_start_time", "new_end_time"}:
            return True
        if "yyyy-mm-dd hh:mm" in desc_lower:
            return True
        if "datetime" in desc_lower and "minute" in desc_lower:
            return True
        return bool(re.search(r"(?:^|_)(start_time|end_time)(?:$|_)", key))

    @classmethod
    def _apply_string_constraints(
        cls,
        meta: dict,
        *,
        pattern: str,
        format_note: str,
        example: str,
    ) -> None:
        if meta.get("type") == "string":
            if not meta.get("pattern"):
                meta["pattern"] = pattern
            cls._append_format_note(meta, format_note)
            cls._add_example(meta, example)
            return

        any_of = meta.get("anyOf")
        if isinstance(any_of, list):
            for option in any_of:
                if isinstance(option, dict) and option.get("type") == "string":
                    if not option.get("pattern"):
                        option["pattern"] = pattern
                    cls._add_example(option, example)
            cls._append_format_note(meta, format_note)

    @staticmethod
    def _append_format_note(meta: dict, note: str) -> None:
        desc = str(meta.get("description") or "").strip()
        if note.lower() in desc.lower():
            return
        if desc:
            meta["description"] = f"{desc} {note}"
        else:
            meta["description"] = note

    @staticmethod
    def _add_example(meta: dict, example: str) -> None:
        examples = meta.get("examples")
        if isinstance(examples, list):
            if example not in examples:
                examples.append(example)
            return
        meta["examples"] = [example]

    def __str__(self) -> str:
        return self.to_str()

    @override
    def _call(self, *args: Any, **kwargs: Any) -> Any:
        kwargs.update(self._predefined)  # use predefined kwargs
        return self._func(*args, **kwargs)


def as_tool(func: Callable, **kwargs: Any) -> Tool:
    """Wrap a given function with additional predefined arguments into a Tool.

    This function allows converting a standard function into a 'Tool' by
    specifying the function and any additional arguments that should be
    pre-defined for it. These additional arguments are passed as keyword
    arguments and will be bound to the function within the Tool object,
    so that these arguments are not required when using this tool.

    Args:
        func (Callable):
            The function to be converted into a Tool.
        **kwargs:
            Keyword arguments that will be predefined for the function in
            the Tool object.

    Returns:
        Tool:
            An object encapsulating the given function and its predefined
            arguments, ready to be utilized as a Tool.

    Examples:
        Given a function `move_disk` that requires an environment and two
        pegs to move a disk from one peg to another in the Tower of Hanoi
        puzzle, one can create a tool with a predefined environment by:

        ```python
        def move_disk(env: HanoiEnv, from_peg: int, to_peg: int) -> str:
            pass

        env = HanoiEnv()
        tools = [as_tool(move_disk, env=env)]
        ```

        In this example, `move_disk` is encapsulated into a Tool with `env`
        predefined, so only `from_peg` and `to_peg` are required.
    """
    return Tool(func=func, **kwargs)
TYPE_NAME_MAPPING = {
    "string": str,
    "str": str,
    "text": str,
    "int": int,
    "integer": int,
    "float": float,
    "double": float,
    "number": float,
    "bool": bool,
    "boolean": bool,
    "dict": dict,
    "mapping": dict,
    "list": list,
    "array": list,
}


def _resolve_type_name(type_name: Optional[str]) -> Any:
    if type_name is None:
        return Any
    return TYPE_NAME_MAPPING.get(type_name.strip().lower(), Any)
