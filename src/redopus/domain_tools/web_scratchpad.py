from __future__ import annotations

from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class WebToolsMixin(ToolComponentMixin):
    """Shared scratchpad web helpers used across domains."""

    def _web_state(self):
        state = getattr(self.db, "web", None)
        if state is None:
            raise AttributeError("Database has no web scratchpad.")
        return state

    def _web_normalize_url(self, url: str) -> str:
        return url.strip()

    def _web_log_request(self, method: str, normalized_url: str) -> None:
        self._web_state().web_requests.append(f"{method} {normalized_url}")

    @is_tool(ToolType.READ)
    def get_webpage(self, url: str) -> str:
        """Return cached mock-web content for a URL (logs the GET)."""
        normalized = self._web_normalize_url(url)
        state = self._web_state()
        content = state.web_content.get(normalized)
        if not content:
            return f"No cached content for {normalized}."
        self._web_log_request("GET", normalized)
        return content

    @is_tool(ToolType.WRITE)
    def post_webpage(self, url: str, content: str) -> str:
        """Write mock-web content for a URL (logs the POST)."""
        normalized = self._web_normalize_url(url)
        state = self._web_state()
        state.web_content[normalized] = content
        self._web_log_request("POST", normalized)
        return f"Updated {normalized}."
