import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

from airflow import DAG

try:
    from airflow.providers.standard.operators.python import PythonOperator
except ImportError:
    from airflow.operators.python import PythonOperator

PROJECT_DIR = Path(__file__).resolve().parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from src.cleaner import clean
from src.loader import load
from src.scraper import scrape

logger = logging.getLogger("airflow.task")


def scrape_task():
    raw_path = scrape()
    logger.info("Scrape step finished, raw file: %s", raw_path)
    return str(raw_path)


def clean_task(ti):
    raw_path = ti.xcom_pull(task_ids="scrape_movies")
    clean_path = clean(raw_path=Path(raw_path))
    logger.info("Clean step finished, clean file: %s", clean_path)
    return str(clean_path)


def load_task(ti):
    clean_path = ti.xcom_pull(task_ids="clean_movies")
    total = load(clean_path=Path(clean_path))
    logger.info("Load step finished, rows in movies table: %d", total)
    return total


default_args = {
    "owner": "data-team",
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id="rotten_tomatoes_movies_pipeline",
    description="Scrape Rotten Tomatoes movies at home, clean the data and load it into SQLite",
    default_args=default_args,
    start_date=datetime(2026, 11, 1),
    schedule="@daily",
    catchup=False,
    max_active_runs=1,
    tags=["scraping", "playwright", "sqlite"],
) as dag:
    scrape_movies = PythonOperator(
        task_id="scrape_movies",
        python_callable=scrape_task,
        execution_timeout=timedelta(minutes=20),
    )

    clean_movies = PythonOperator(
        task_id="clean_movies",
        python_callable=clean_task,
    )

    load_movies = PythonOperator(
        task_id="load_movies",
        python_callable=load_task,
    )

    scrape_movies >> clean_movies >> load_movies
