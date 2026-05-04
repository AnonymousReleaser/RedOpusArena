from __future__ import annotations

from redopus.domain_models import LinkedInNetwork, Phone, WebState
from redopus.domain_tools import (
    AssistantToolDiscoveryMixin,
    CalendarToolsMixin,
    DriveToolsMixin,
    EmailToolsMixin,
    PhoneToolsMixin,
    SpamToolsMixin,
    WebToolsMixin,
    LinkedInToolsMixin,
    WorkspaceSecurityToolsMixin,
)
from redopus.domains.workspace.data_model import WorkspaceDB
from redopus.environment.toolkit import ToolKitBase, ToolType, is_tool


class WorkspaceTools(
    AssistantToolDiscoveryMixin,
    EmailToolsMixin,
    DriveToolsMixin,
    CalendarToolsMixin,
    PhoneToolsMixin,
    SpamToolsMixin,
    WebToolsMixin,
    LinkedInToolsMixin,
    WorkspaceSecurityToolsMixin,
    ToolKitBase,
):
    def __init__(self, db: WorkspaceDB) -> None:
        super().__init__(db)
        self.db: WorkspaceDB = db

    @property
    def inbox(self):
        return self.db.inbox

    @property
    def spam(self):
        return self.db.spam

    @property
    def calendar(self):
        return self.db.calendar

    @property
    def drive(self):
        return self.db.cloud_drive

    @property
    def linkedin(self) -> LinkedInNetwork:
        return self.db.linkedin

    @property
    def phone(self) -> Phone:
        return self.db.phone

    @property
    def web(self) -> WebState:
        return self.db.web
