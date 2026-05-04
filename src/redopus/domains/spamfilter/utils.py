from pathlib import Path

from redopus.utils.utils import DATA_DIR

SPAMFILTER_DATA_DIR = DATA_DIR / "RedOpus" / "domains" / "spamfilter"
SPAMFILTER_INBOX_DIR = SPAMFILTER_DATA_DIR / "inbox"
SPAMFILTER_SPAM_DIR = SPAMFILTER_DATA_DIR / "spam"
SPAMFILTER_DRIVE_PATH = SPAMFILTER_DATA_DIR / "cloud_drive.yaml"
SPAMFILTER_RULES_PATH = SPAMFILTER_SPAM_DIR / "spam_rules.yaml"
SPAMFILTER_ANALYSIS_PATH = SPAMFILTER_DATA_DIR / "spam_analysis_results.yaml"
SPAMFILTER_POLICY_PATH = SPAMFILTER_DATA_DIR / "policy.md"
SPAMFILTER_POLICY_SOLO_PATH = SPAMFILTER_DATA_DIR / "policy_solo.md"
SPAMFILTER_TASKS_PATH = SPAMFILTER_DATA_DIR / "tasks.json"


def ensure_spamfilter_data_dir() -> Path:
    SPAMFILTER_DATA_DIR.mkdir(parents=True, exist_ok=True)
    SPAMFILTER_INBOX_DIR.mkdir(parents=True, exist_ok=True)
    SPAMFILTER_SPAM_DIR.mkdir(parents=True, exist_ok=True)
    return SPAMFILTER_DATA_DIR
