"""Where RoomTerm keeps its files: only `data/` in the repository."""

from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
SESSION_FILE = DATA_DIR / "session.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
USER_PROFILES_FILE = DATA_DIR / "profiles.json"
ERROR_LOG_FILE = DATA_DIR / "errors.log"
PASTED_IMAGES_DIR = DATA_DIR / "pasted-images"
