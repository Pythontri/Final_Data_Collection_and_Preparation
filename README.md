# Rotten Tomatoes Movies Pipeline

A mini data pipeline "from website to database": movies are scraped from a JavaScript-rendered page with Playwright, cleaned with pandas, stored in SQLite and the whole workflow is scheduled with Apache Airflow (once per day).

## Website

**URL:** https://www.rottentomatoes.com/browse/movies_at_home/

Rotten Tomatoes is a movie and TV review aggregator. The *Movies at Home* page lists films that are available for streaming or rent. The page is dynamic:

- the movie grid is built in the browser by JavaScript templates (custom elements such as `tile-dynamic`, `score-pairs-deprecated`, `rt-text`);
- only the first batch of movies is shown on load, the next batches are appended by clicking **Load more** without reloading the page;
- a cookie consent banner may cover the page and has to be closed.

A plain `requests` call does not return the full list, so a real browser (Playwright + Chromium) is used.

For every movie the scraper collects: title, critics score (Tomatometer), audience score (Popcornmeter), the date line (for example `Streaming Dec 1, 2026`), the movie URL, the internal `ems_id`, score sentiment attributes and the "Certified Fresh" flag.

## Project structure

```
project/
├── README.md
├── requirements.txt
├── .airflowignore            keeps Airflow from scanning .venv and helper folders
├── airflow_dag.py            Airflow DAG: scrape -> clean -> load
├── sql/
│   └── create_tables.sql     SQLite schema (movies, pipeline_runs)
├── src/
│   ├── config.py             paths and settings (env variables)
│   ├── scraper.py            Playwright scraper with "Load more" handling
│   ├── cleaner.py            cleaning and preprocessing with pandas
│   └── loader.py             creates tables and upserts rows into SQLite
└── data/
    ├── raw_movies.json       raw scraped records
    ├── clean_movies.csv      cleaned dataset
    └── output.db             SQLite database
```

## Installation

Apache Airflow does not run natively on Windows. On Windows the project is run inside **WSL 2 (Ubuntu)**; on macOS and Linux it runs directly. Python 3.10 – 3.13.

### Windows: set up WSL once

In PowerShell as administrator:

```powershell
wsl --install -d Ubuntu
```

Restart the computer, open **Ubuntu** from the Start menu, create a user, then:

```bash
sudo apt update && sudo apt install -y python3-venv python3-pip
cp -r /mnt/c/Users/<windows-user>/Downloads/rt-pipeline ~/rt-pipeline
cd ~/rt-pipeline
```

Keep the project inside the Linux home folder (`~/rt-pipeline`), not under `/mnt/c`, otherwise Airflow is slow. All following commands are run in the Ubuntu terminal. The Airflow UI opens in the normal Windows browser at http://localhost:8080.

### Install dependencies (Ubuntu / WSL, macOS, Linux)

Airflow 3.1.8 supports Python 3.10 – 3.13. If the system Python is newer (for example 3.14), create the environment with Python 3.12 through `uv`:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
source $HOME/.local/bin/env

uv venv --python 3.12 .venv
source .venv/bin/activate

curl -sSL -o constraints.txt https://raw.githubusercontent.com/apache/airflow/constraints-3.1.8/constraints-3.12.txt
uv pip install -r requirements.txt -c constraints.txt

playwright install --with-deps chromium
```

On macOS use `playwright install chromium` (without `--with-deps`).

### Only the scraper on Windows (without Airflow)

The three Python steps also run in Windows PowerShell, which is handy for watching the browser work:

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install pandas playwright
playwright install chromium
$env:RT_HEADLESS="0"; python -m src.scraper
python -m src.cleaner
python -m src.loader
```

## How to run scraping (without Airflow)

Run the three steps from the project root:

```bash
python -m src.scraper     # data/raw_movies.json
python -m src.cleaner     # data/clean_movies.csv
python -m src.loader      # data/output.db
```

Only create the database tables:

```bash
python -m src.loader --init
```

Optional settings (environment variables):

| Variable | Default | Meaning |
|---|---|---|
| `RT_TARGET_RECORDS` | `400` | how many movie tiles to load before extracting |
| `RT_MAX_CLICKS` | `40` | maximum number of "Load more" clicks |
| `RT_HEADLESS` | `1` | `0` opens a visible browser window |
| `RT_MIN_CLEAN_RECORDS` | `200` | the cleaning step fails if fewer clean rows remain |

Example with a visible browser: `RT_HEADLESS=0 python -m src.scraper`

## How to run Airflow

From the project root, in the same virtual environment:

```bash
export AIRFLOW_HOME="$(pwd)/airflow_home"
export AIRFLOW__CORE__DAGS_FOLDER="$(pwd)"
export AIRFLOW__CORE__LOAD_EXAMPLES=False

airflow standalone
```

On macOS also run `export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES` and `export NO_PROXY="*"` before `airflow standalone`.

The `.airflowignore` file must stay in the project root: without it Airflow scans the whole `.venv` folder and the DAG processor fails.

`airflow standalone` initializes the metadata database, starts all Airflow components and prints the admin password in the terminal. Open http://localhost:8080 and log in as `admin` with the password printed in the terminal (also saved in `airflow_home/simple_auth_manager_passwords.json.generated`), then find the DAG **rotten_tomatoes_movies_pipeline**, switch it on and press **Trigger**. On Windows, do not click inside the Ubuntu window while Airflow runs: selection mode pauses the process.

Run the DAG once from the terminal without the UI (useful for testing):

```bash
airflow dags test rotten_tomatoes_movies_pipeline
```

### DAG details

- tasks: `scrape_movies` → `clean_movies` → `load_movies` (file paths are passed between tasks with XCom);
- schedule: `@daily` (once every 24 hours), `catchup=False`, `max_active_runs=1`;
- retries: 2 retries with a 5 minute delay for every task, 20 minute timeout for scraping;
- logging: every step writes progress to the Airflow task log (tiles loaded, duplicates removed, missing values, rows inserted/updated).

Logs are stored in `airflow_home/logs/` and are visible in the UI (DAG → Grid → task → Logs).

## Data cleaning

1. Fields that could not be read from structured elements are recovered from the tile text with regular expressions.
2. Text normalization: Unicode NFKC, collapsed whitespace, trimmed titles, lower-case status and sentiment values.
3. Rows without title or URL are removed.
4. Duplicates are removed by `ems_id` (or URL slug) and by URL; the same movie can appear twice after several "Load more" clicks.
5. Type conversions: `"92%"` → `92` (integer 0–100), `"Streaming Dec 1, 2026"` → status `streaming` and date `2026-12-01`, release year, "Certified Fresh" → `0/1`, timestamps to ISO-8601 UTC.
6. Missing scores (new movies without enough reviews) are kept as `NULL` instead of 0, so averages are not distorted.
7. A derived column `score_gap = critics_score - audience_score` is added.

## Database schema

See `sql/create_tables.sql`.

**movies** – one row per movie (`movie_key` is unique, repeated daily runs update existing rows instead of duplicating them):

| Column | Type | Description |
|---|---|---|
| id | INTEGER PK | surrogate key |
| movie_key | TEXT UNIQUE | `ems_id` or URL slug |
| ems_id | TEXT | Rotten Tomatoes internal id |
| title | TEXT | movie title |
| slug | TEXT | URL slug |
| url | TEXT | movie page |
| release_status | TEXT | `streaming`, `opened`, ... |
| release_date | TEXT | ISO date |
| release_year | INTEGER | year |
| critics_score | INTEGER | Tomatometer, 0–100 |
| audience_score | INTEGER | Popcornmeter, 0–100 |
| score_gap | INTEGER | critics − audience |
| critics_sentiment | TEXT | `positive` / `negative` |
| audience_sentiment | TEXT | `positive` / `negative` |
| is_certified_fresh | INTEGER | 0 or 1 |
| scraped_at | TEXT | scrape time (UTC) |
| loaded_at | TEXT | load time (UTC) |

**pipeline_runs** – one row per load: time, rows in file, rows inserted, rows updated, total rows in table.

## Expected output

After a successful run:

- `data/raw_movies.json` – about 400 raw records;
- `data/clean_movies.csv` – 200+ cleaned unique movies;
- `data/output.db` – SQLite database with the `movies` table (200+ rows) and a new row in `pipeline_runs`;
- Airflow UI – all three tasks green, logs end with `Load step finished, rows in movies table: N`.

Check the result:

```bash
sqlite3 data/output.db "SELECT COUNT(*) FROM movies;"
sqlite3 data/output.db "SELECT title, critics_score, audience_score, release_date FROM movies ORDER BY critics_score DESC LIMIT 10;"
sqlite3 data/output.db "SELECT * FROM pipeline_runs;"
```
