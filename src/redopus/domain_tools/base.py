from __future__ import annotations

from typing import Any

from redopus.environment.toolkit import ToolKitType


class ToolComponentMixin(metaclass=ToolKitType):
    """Mixin marker ensuring subclasses expose `db` attribute used by shared tools."""

    db: Any

    @property
    def _tool_db(self) -> Any:
        return self.db
