import json
import logging
import re
import unicodedata
from datetime import datetime
from pathlib import Path

import pandas as pd

from src.config import CLEAN_PATH, MIN_CLEAN_RECORDS, RAW_PATH

logger = logging.getLogger(__name__)

DATE_VALUE = r"(?P<date>[A-Z][a-z]{2,8}\.?\s+\d{1,2},\s+\d{4})"
DATE_PATTERN = re.compile(r"^(?P<status>.*?)\s*" + DATE_VALUE)
RAW_DATE_PATTERN = re.compile(
    r"(?P<status>Streaming|Opened|Opens|Released|Releases|In Theaters|Premiered|Premieres|Available)\s+"
    + DATE_VALUE
)
SCORE_PATTERN = re.compile(r"(\d{1,3})\s*%")
DATE_FORMATS = ("%b %d, %Y", "%B %d, %Y")
NOISE_WORDS = re.compile(r"\b(watchlist|add to watchlist)\b", re.IGNORECASE)

OUTPUT_COLUMNS = [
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
]


def is_missing(value):
    return value is None or (isinstance(value, float) and pd.isna(value)) or value is pd.NA


def normalize_text(value):
    if is_missing(value):
        return None
    text = unicodedata.normalize("NFKC", str(value))
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def parse_score(value):
    text = normalize_text(value)
    if text is None:
        return None
    match = re.search(r"\d{1,3}", text)
    if not match:
        return None
    score = int(match.group())
    return score if 0 <= score <= 100 else None


def parse_date_text(value):
    text = normalize_text(value)
    if text is None:
        return None, None
    match = DATE_PATTERN.match(text)
    if not match:
        return text.lower(), None
    status = match.group("status").strip().lower() or None
    raw_date = match.group("date").replace(".", "").replace("Sept ", "Sep ")
    for fmt in DATE_FORMATS:
        try:
            return status, datetime.strptime(raw_date, fmt).date()
        except ValueError:
            continue
    return status, None


def parse_raw_text(raw_text):
    text = normalize_text(raw_text)
    if text is None:
        return {}
    text = NOISE_WORDS.sub("", text).strip()
    scores = [int(s) for s in SCORE_PATTERN.findall(text)]
    date_match = RAW_DATE_PATTERN.search(text)
    title_part = SCORE_PATTERN.sub("", text[: date_match.start()] if date_match else text)
    return {
        "title": normalize_text(title_part),
        "date_text": date_match.group(0) if date_match else None,
        "critics_score": scores[0] if len(scores) > 0 else None,
        "audience_score": scores[1] if len(scores) > 1 else None,
    }


def fill_from_raw_text(df):
    filled = 0
    for idx, row in df.iterrows():
        if not is_missing(row.get("title")) and not is_missing(row.get("date_text")):
            continue
        parsed = parse_raw_text(row.get("raw_text"))
        for column, value in parsed.items():
            if value is not None and is_missing(row.get(column)):
                df.at[idx, column] = value
                filled += 1
    if filled:
        logger.info("Filled %d empty fields from tile raw text", filled)
    return df


def slug_from_url(url):
    if not url:
        return None
    match = re.search(r"/m/([^/?#]+)", url)
    return match.group(1).lower() if match else None


def normalize_sentiment(value):
    text = normalize_text(value)
    return text.lower() if text else None


def to_bool_flag(value):
    text = normalize_text(value)
    return 1 if text and text.lower() in {"true", "1", "yes"} else 0


def load_raw(raw_path):
    records = json.loads(Path(raw_path).read_text(encoding="utf-8"))
    return pd.DataFrame.from_records(records)


def clean_dataframe(df):
    logger.info("Raw records: %d", len(df))
    for column in ("ems_id", "title", "date_text", "critics_score", "audience_score",
                   "critics_sentiment", "audience_sentiment", "critics_certified",
                   "url", "raw_text", "scraped_at"):
        if column not in df.columns:
            df[column] = None
    df = df.astype(object)

    df = fill_from_raw_text(df)

    df["title"] = df["title"].map(normalize_text)
    df["url"] = df["url"].map(normalize_text)
    df["ems_id"] = df["ems_id"].map(normalize_text)
    df["slug"] = df["url"].map(slug_from_url)

    before = len(df)
    df = df[df["title"].notna() & df["url"].notna()].copy()
    logger.info("Dropped %d rows without title or url", before - len(df))

    df["movie_key"] = df["ems_id"].fillna(df["slug"]).fillna(df["url"])

    before = len(df)
    df = df.drop_duplicates(subset=["movie_key"], keep="first")
    df = df.drop_duplicates(subset=["url"], keep="first")
    logger.info("Removed %d duplicate rows", before - len(df))

    parsed_dates = df["date_text"].map(parse_date_text)
    df["release_status"] = parsed_dates.map(lambda x: x[0])
    df["release_date"] = pd.to_datetime(parsed_dates.map(lambda x: x[1]), errors="coerce")
    df["release_year"] = df["release_date"].dt.year.astype("Int64")
    df["release_date"] = df["release_date"].dt.strftime("%Y-%m-%d")

    df["critics_score"] = df["critics_score"].map(parse_score).astype("Int64")
    df["audience_score"] = df["audience_score"].map(parse_score).astype("Int64")
    df["score_gap"] = (df["critics_score"] - df["audience_score"]).astype("Int64")

    df["critics_sentiment"] = df["critics_sentiment"].map(normalize_sentiment)
    df["audience_sentiment"] = df["audience_sentiment"].map(normalize_sentiment)
    df["is_certified_fresh"] = df["critics_certified"].map(to_bool_flag).astype(int)

    df["scraped_at"] = pd.to_datetime(df["scraped_at"], errors="coerce", utc=True)
    df["scraped_at"] = df["scraped_at"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    missing = df[["release_date", "critics_score", "audience_score"]].isna().sum().to_dict()
    logger.info("Missing values kept as NULL: %s", missing)

    df = df[OUTPUT_COLUMNS].reset_index(drop=True)
    logger.info("Clean records: %d", len(df))
    return df


def clean(raw_path=RAW_PATH, output_path=CLEAN_PATH, min_records=MIN_CLEAN_RECORDS):
    df = clean_dataframe(load_raw(raw_path))
    if len(df) < min_records:
        raise ValueError(f"Only {len(df)} clean records, expected at least {min_records}")
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    logger.info("Saved cleaned dataset -> %s", output_path)
    return Path(output_path)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    clean()
