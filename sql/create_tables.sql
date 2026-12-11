CREATE TABLE IF NOT EXISTS movies (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    movie_key           TEXT    NOT NULL UNIQUE,
    ems_id              TEXT,
    title               TEXT    NOT NULL,
    slug                TEXT,
    url                 TEXT    NOT NULL,
    release_status      TEXT,
    release_date        TEXT,
    release_year        INTEGER,
    critics_score       INTEGER CHECK (critics_score BETWEEN 0 AND 100),
    audience_score      INTEGER CHECK (audience_score BETWEEN 0 AND 100),
    score_gap           INTEGER,
    critics_sentiment   TEXT,
    audience_sentiment  TEXT,
    is_certified_fresh  INTEGER NOT NULL DEFAULT 0 CHECK (is_certified_fresh IN (0, 1)),
    scraped_at          TEXT    NOT NULL,
    loaded_at           TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_movies_release_date ON movies (release_date);
CREATE INDEX IF NOT EXISTS idx_movies_critics_score ON movies (critics_score);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at      TEXT    NOT NULL,
    rows_in_file    INTEGER NOT NULL,
    rows_inserted   INTEGER NOT NULL,
    rows_updated    INTEGER NOT NULL,
    total_in_table  INTEGER NOT NULL
);
