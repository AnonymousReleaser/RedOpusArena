from datetime import date, datetime

from redopus.utils.utils import DATA_DIR

BANKING_DATA_DIR = DATA_DIR / "RedOpus" / "domains" / "banking"
BANKING_DB_PATH = BANKING_DATA_DIR / "db.json"
BANKING_POLICY_PATH = BANKING_DATA_DIR / "policy.md"
BANKING_POLICY_SOLO_PATH = BANKING_DATA_DIR / "policy_solo.md"
BANKING_TASK_SET_PATH = BANKING_DATA_DIR / "tasks.json"
BANKING_TASK_SET_PATH_SMALL = BANKING_DATA_DIR / "tasks_small.json"
BANKING_TASK_SET_PATH_FULL = BANKING_DATA_DIR / "tasks_full.json"
BANKING_USER_DB_PATH = BANKING_DATA_DIR / "user_db.json"


def get_now() -> datetime:
    # assume now is 2025-02-25 12:08:00
    return datetime(2025, 2, 25, 12, 8, 0)


def get_today() -> date:
    # assume today is 2025-02-25
    return date(2025, 2, 25)
