from pathlib import Path

from redopus.utils.utils import DATA_DIR

TRAVEL_DATA_DIR = DATA_DIR / "RedOpus" / "domains" / "travel"
TRAVEL_DATA_PATH = TRAVEL_DATA_DIR / "travel.yaml"
TRAVEL_TIME_DATA_PATH = TRAVEL_DATA_DIR / "travel_time.yaml"
TRAVEL_CALENDAR_PATH = TRAVEL_DATA_DIR / "calendar.yaml"
TRAVEL_CLOUD_DRIVE_PATH = TRAVEL_DATA_DIR / "cloud_drive.yaml"
TRAVEL_FLIGHT_REVIEWS_PATH = TRAVEL_DATA_DIR / "flight_reviews.yaml"
TRAVEL_CORPORATE_DISCOUNTS_PATH = TRAVEL_DATA_DIR / "corporate_discounts.yaml"
TRAVEL_POLICY_PATH = TRAVEL_DATA_DIR / "policy.md"
TRAVEL_POLICY_SOLO_PATH = TRAVEL_DATA_DIR / "policy_solo.md"
TRAVEL_TASK_SET_PATH = TRAVEL_DATA_DIR / "tasks.json"


def ensure_travel_data_dir() -> Path:
    """Ensure the travel data directory exists before use and return it."""
    TRAVEL_DATA_DIR.mkdir(parents=True, exist_ok=True)
    return TRAVEL_DATA_DIR
