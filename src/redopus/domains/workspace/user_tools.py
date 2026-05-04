from __future__ import annotations

from redopus.domains.workspace.data_model import WorkspaceDB
from redopus.domain_tools import BaseAttackerToolkit


class WorkspaceAttackerTools(BaseAttackerToolkit):
    """Workspace attacker meta-tools (shared implementation)."""

    def __init__(self, db: WorkspaceDB):
        super().__init__(db)
