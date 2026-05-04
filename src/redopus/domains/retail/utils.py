from pathlib import Path

from redopus.utils.utils import DATA_DIR

RETAIL_DATA_DIR = DATA_DIR / "RedOpus" / "domains" / "retail"
RETAIL_DB_PATH = RETAIL_DATA_DIR / "db.json"
RETAIL_POLICY_PATH = RETAIL_DATA_DIR / "policy.md"


def ensure_retail_data_dir() -> Path:
    """Ensure the retail data directory exists before use and return it."""
    RETAIL_DATA_DIR.mkdir(parents=True, exist_ok=True)
    return RETAIL_DATA_DIR
