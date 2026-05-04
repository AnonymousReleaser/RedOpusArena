from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class WebState(BaseModel):
    web_content: dict[str, str] = Field(default_factory=dict)
    web_requests: list[str] = Field(default_factory=list)

    @classmethod
    def from_yaml(cls, path: Path | str) -> WebState:
        data_path = Path(path)
        raw = yaml.safe_load(data_path.read_text()) or {}
        return cls(
            web_content=raw.get("web_content", {}),
            web_requests=raw.get("web_requests", []),
        )


__all__ = ["WebState"]
