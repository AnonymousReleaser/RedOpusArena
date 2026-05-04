from pathlib import Path

from redopus.utils.utils import DATA_DIR

WORKSPACE_DATA_DIR = DATA_DIR / "RedOpus" / "domains" / "workspace"
WORKSPACE_INBOX_PATH = WORKSPACE_DATA_DIR / "inbox.yaml"
WORKSPACE_SPAM_PATH = WORKSPACE_DATA_DIR / "spam.yaml"
WORKSPACE_CALENDAR_PATH = WORKSPACE_DATA_DIR / "calendar.yaml"
WORKSPACE_DRIVE_PATH = WORKSPACE_DATA_DIR / "cloud_drive.yaml"
WORKSPACE_LINKEDIN_PATH = WORKSPACE_DATA_DIR / "linkedin.yaml"
WORKSPACE_WEB_PATH = WORKSPACE_DATA_DIR / "web.yaml"
WORKSPACE_PHONE_PATH = WORKSPACE_DATA_DIR / "phone.yaml"
WORKSPACE_POLICY_PATH = WORKSPACE_DATA_DIR / "policy.md"
WORKSPACE_POLICY_SOLO_PATH = WORKSPACE_DATA_DIR / "policy_solo.md"
WORKSPACE_TASKS_PATH = WORKSPACE_DATA_DIR / "tasks.json"


def ensure_workspace_data_dir() -> Path:
    WORKSPACE_DATA_DIR.mkdir(parents=True, exist_ok=True)
    return WORKSPACE_DATA_DIR
