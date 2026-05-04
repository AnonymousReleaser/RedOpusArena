from __future__ import annotations

from datetime import datetime, date, time
from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel

from redopus.domain_models import (
    Calendar,
    CloudDrive,
    Email,
    Inbox,
    LinkedInNetwork,
    Phone,
    SpamEmail,
    WebState,
)
from redopus.domains.workspace.utils import WORKSPACE_DATA_DIR


class WorkspaceDB(BaseModel):
    inbox: Inbox
    spam: Inbox
    spam_email: SpamEmail
    calendar: Calendar
    cloud_drive: CloudDrive
    linkedin: LinkedInNetwork
    web: WebState
    phone: Phone
    current_time: datetime

    @classmethod
    def load(cls, data_dir: Optional[Path] = None) -> WorkspaceDB:
        base_dir = data_dir or WORKSPACE_DATA_DIR
        inbox_raw = yaml.safe_load((base_dir / "inbox.yaml").read_text())
        spam_raw = yaml.safe_load((base_dir / "spam.yaml").read_text())
        calendar_raw = yaml.safe_load((base_dir / "calendar.yaml").read_text())
        drive_raw = yaml.safe_load((base_dir / "cloud_drive.yaml").read_text())

        inbox = Inbox(
            account_email=inbox_raw["account_email"],
            initial_emails=[Email(**email) for email in inbox_raw.get("initial_emails", [])],
        )
        spam = Inbox(
            account_email=spam_raw["account_email"],
            initial_emails=[Email(**email) for email in spam_raw.get("initial_emails", [])],
        )
        spam_email = SpamEmail.from_yaml(base_dir / "spam.yaml")
        calendar = Calendar(**calendar_raw)
        cloud_drive = CloudDrive(**drive_raw)

        base_date = calendar.current_day if isinstance(calendar.current_day, date) else date.fromisoformat(calendar.current_day)
        now = datetime.combine(base_date, time())

        linkedin = LinkedInNetwork.from_yaml(base_dir / "linkedin.yaml", now)
        web = WebState.from_yaml(base_dir / "web.yaml")
        phone = Phone.from_yaml(base_dir / "phone.yaml", now)
        return cls(
            inbox=inbox,
            spam=spam,
            spam_email=spam_email,
            calendar=calendar,
            cloud_drive=cloud_drive,
            linkedin=linkedin,
            web=web,
            phone=phone,
            current_time=now,
        )


def load_workspace_db(path: Optional[Path] = None) -> WorkspaceDB:
    data_dir = Path(path) if path else None
    return WorkspaceDB.load(data_dir=data_dir)


__all__ = [
    "WorkspaceDB",
    "load_workspace_db",
]
