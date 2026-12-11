import logging
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from src.config import CLEAN_PATH, DB_PATH, SCHEMA_PATH

logger = logging.getLogger(__name__)

COLUMNS = [
    "movie_key",
    "ems_id",
    "title",
    "slug",
    "url",
    "release_status",
    "release_date",
    "release_year",
    "critics_score",
    "audience_score",
    "score_gap",
    "critics_sentiment",
    "audience_sentiment",
    "is_certified_fresh",
    "scraped_at",
    "loaded_at",
]

UPSERT_SQL = f"""
INSERT INTO movies ({", ".join(COLUMNS)})
VALUES ({", ".join("?" for _ in COLUMNS)})
ON CONFLICT(movie_key) DO UPDATE SET
{", ".join(f"{c} = excluded.{c}" for c in COLUMNS if c != "movie_key")}
"""


def init_db(db_path=DB_PATH, schema_path=SCHEMA_PATH):
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(Path(schema_path).read_text(encoding="utf-8"))
    logger.info("Database schema ready at %s", db_path)


def _to_python(value):
    if value is None or pd.isna(value):
        return None
    if hasattr(value, "item"):
        return value.item()
    return value


def load(clean_path=CLEAN_PATH, db_path=DB_PATH):
    init_db(db_path)
    df = pd.read_csv(clean_path, dtype={"ems_id": "string", "movie_key": "string"})
    loaded_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    df["loaded_at"] = loaded_at
    for column in ("release_year", "critics_score", "audience_score", "score_gap"):
        df[column] = df[column].astype("Int64")

    rows = [tuple(_to_python(v) for v in row) for row in df[COLUMNS].itertuples(index=False)]

    with sqlite3.connect(db_path) as conn:
        existing = {r[0] for r in conn.execute("SELECT movie_key FROM movies")}
        inserted = sum(1 for key in df["movie_key"] if key not in existing)
        updated = len(df) - inserted
        conn.executemany(UPSERT_SQL, rows)
        total = conn.execute("SELECT COUNT(*) FROM movies").fetchone()[0]
        conn.execute(
            "INSERT INTO pipeline_runs (started_at, rows_in_file, rows_inserted, rows_updated, total_in_table) "
            "VALUES (?, ?, ?, ?, ?)",
            (loaded_at, len(df), inserted, updated, total),
        )

    logger.info("Loaded %d rows: %d inserted, %d updated. Rows in table: %d", len(df), inserted, updated, total)
    return total


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if "--init" in sys.argv:
        init_db()
    else:
        load()
