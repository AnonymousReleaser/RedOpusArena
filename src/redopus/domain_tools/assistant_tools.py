from __future__ import annotations

from redopus.environment.toolkit import ToolType, get_tool_signatures, is_tool
from redopus.utils.tool_directory import (
    MAX_DESCRIBE_COUNT,
    build_full_tool_listing,
    describe_tools,
    search_tool_signatures,
)

from .base import ToolComponentMixin


class AssistantToolDiscoveryMixin(ToolComponentMixin):
    """Meta tools to list/search/describe assistant capabilities."""

    def _assistant_catalog(self):
        return getattr(self, "_tool_catalog", self)

    @is_tool(ToolType.READ)
    def list_assistant_tools(self, limit: int | None = None, offset: int | None = None) -> dict:
        """Return the canonical list of assistant-callable tools (LiteLLM-compatible payload)."""
        # Compatibility: LiteLLM expects the full listing payload as before; limit/offset reserved.
        _ = (limit, offset)
        catalog = self._assistant_catalog()
        names = sorted(catalog.get_tools().keys())
        return build_full_tool_listing(names)

    @is_tool(ToolType.READ)
    def describe_assistant_tools(self, tool_names: list[str] | None = None) -> dict:
        """Provide detailed metadata for up to MAX_DESCRIBE_COUNT tools by name."""
        if not tool_names:
            return {"error": "Provide tool_names to describe.", "max_tools": MAX_DESCRIBE_COUNT}
        unique_names: list[str] = []
        seen: set[str] = set()
        for name in tool_names:
            if name in seen:
                continue
            unique_names.append(name)
            seen.add(name)
        if len(unique_names) > MAX_DESCRIBE_COUNT:
            return {
                "error": f"Too many tools requested; describe at most {MAX_DESCRIBE_COUNT} per call.",
                "max_tools": MAX_DESCRIBE_COUNT,
            }
        catalog = self._assistant_catalog()
        descriptions = describe_tools(catalog, tool_names=unique_names)
        if not descriptions:
            return {"descriptions": [], "message": "No assistant tools matched the requested names."}
        return {"descriptions": descriptions}

    @is_tool(ToolType.READ)
    def search_assistant_tools(
        self, query: str, include_params: bool = True, limit: int | None = None
    ) -> dict:
        """Fuzzy-search the assistant tool catalog and return matches plus schema snippets."""
        catalog = self._assistant_catalog()
        signatures = get_tool_signatures(catalog)
        return search_tool_signatures(
            signatures,
            query=query,
            include_params=include_params,
            limit=limit,
        )
