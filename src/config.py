import os
from pathlib import Path

PROJECT_DIR = Path(os.getenv("RT_PROJECT_DIR", Path(__file__).resolve().parent.parent))
DATA_DIR = PROJECT_DIR / "data"
SQL_DIR = PROJECT_DIR / "sql"

RAW_PATH = DATA_DIR / "raw_movies.json"
CLEAN_PATH = DATA_DIR / "clean_movies.csv"
DB_PATH = DATA_DIR / "output.db"
SCHEMA_PATH = SQL_DIR / "create_tables.sql"

START_URL = os.getenv("RT_START_URL", "https://www.rottentomatoes.com/browse/movies_at_home/")
TARGET_RECORDS = int(os.getenv("RT_TARGET_RECORDS", "400"))
MAX_LOAD_MORE_CLICKS = int(os.getenv("RT_MAX_CLICKS", "40"))
HEADLESS = os.getenv("RT_HEADLESS", "1") != "0"
BROWSER_CHANNEL = os.getenv("RT_BROWSER_CHANNEL") or None
MIN_CLEAN_RECORDS = int(os.getenv("RT_MIN_CLEAN_RECORDS", "200"))
