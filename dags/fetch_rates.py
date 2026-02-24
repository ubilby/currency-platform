"""
DAG: fetch_rates
================
Fetches currency exchange rates from configured sources
and publishes them to RabbitMQ for the Worker to process.

Schedule: every 5 minutes
Pipeline: get_pairs → fetch_moex → track_job

To add a new source (e.g. bestchange):
  1. Write fetch function in plugins/ingestion_lib.py
  2. Add a task below (copy fetch_moex pattern)
  3. Wire it: get_pairs >> [fetch_moex, fetch_bestchange] >> track_job
"""
import os
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator

# ============================================
# DAG configuration
# ============================================

default_args = {
    "owner": "currency-platform",
    "depends_on_past": False,
    "email_on_failure": False,
    "email_on_retry": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=1),
}


# ============================================
# Helpers: read config from environment
# ============================================

def _pg_kwargs():
    return dict(
        host=os.environ["POSTGRES_HOST"],
        port=int(os.environ["POSTGRES_PORT"]),
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        db=os.environ["POSTGRES_DB"],
    )


def _rmq_kwargs():
    return dict(
        host=os.environ["RABBITMQ_HOST"],
        port=int(os.environ["RABBITMQ_PORT"]),
        user=os.environ["RABBITMQ_DEFAULT_USER"],
        password=os.environ["RABBITMQ_DEFAULT_PASS"],
        exchange="currency.exchange",
    )


# ============================================
# Task functions
# ============================================

def task_get_pairs(**context):
    """Read active currency pairs from PostgreSQL.

    Returns list of pairs via XCom for downstream tasks.
    """
    from ingestion_lib import get_pg_connection, get_active_pairs, get_moex_source_id

    conn = get_pg_connection(**_pg_kwargs())
    try:
        pairs = get_active_pairs(conn)
        source_id = get_moex_source_id(conn)
    finally:
        conn.close()

    context["ti"].xcom_push(key="pairs", value=pairs)
    context["ti"].xcom_push(key="source_id", value=source_id)

    print(f"Active pairs: {len(pairs)}")
    return len(pairs)


def task_fetch_moex(**context):
    """Fetch rates from MOEX ISS API and publish to RabbitMQ.

    Reads pairs from XCom, maps to MOEX tickers, fetches bulk,
    and publishes each rate as a message.
    """
    from ingestion_lib import (
        map_pair_to_ticker,
        fetch_moex_rates,
        publish_rates,
    )

    ti = context["ti"]
    pairs = ti.xcom_pull(task_ids="get_pairs", key="pairs")
    if not pairs:
        print("No active pairs, skipping MOEX fetch")
        return 0

    # Map pairs to MOEX tickers
    tickers = []
    for pair in pairs:
        secid = map_pair_to_ticker(pair["base_currency"], pair["quote_currency"])
        if secid:
            tickers.append({
                "secid": secid,
                "base_currency": pair["base_currency"],
                "quote_currency": pair["quote_currency"],
            })

    if not tickers:
        print("No pairs mapped to MOEX tickers")
        return 0

    # Fetch from MOEX
    base_url = os.environ.get("MOEX_BASE_URL", "https://iss.moex.com/iss")
    messages = fetch_moex_rates(base_url, tickers)

    if not messages:
        print("No rates fetched from MOEX")
        ti.xcom_push(key="moex_count", value=0)
        return 0

    # Publish to RabbitMQ
    published = publish_rates(messages=messages, **_rmq_kwargs())
    ti.xcom_push(key="moex_count", value=published)

    print(f"MOEX: fetched {len(messages)} rates, published {published}")
    return published


def task_track_job(**context):
    """Record job result in PostgreSQL metadata.

    Aggregates counts from all fetch tasks and writes
    a single ingestion_jobs record.
    """
    from ingestion_lib import get_pg_connection, create_job, complete_job

    ti = context["ti"]
    source_id = ti.xcom_pull(task_ids="get_pairs", key="source_id")
    moex_count = ti.xcom_pull(task_ids="fetch_moex", key="moex_count") or 0
    # Future: bestchange_count = ti.xcom_pull(...) or 0

    total = moex_count

    conn = get_pg_connection(**_pg_kwargs())
    try:
        job_id = create_job(conn, source_id)
        complete_job(conn, job_id, records=total)
    finally:
        conn.close()

    print(f"Job {job_id}: {total} records (moex={moex_count})")
    return total


# ============================================
# DAG definition
# ============================================

with DAG(
    dag_id="fetch_rates",
    default_args=default_args,
    description="Fetch currency rates from MOEX and publish to RabbitMQ",
    schedule="*/5 * * * *",
    start_date=datetime(2026, 2, 22),
    catchup=False,
    max_active_runs=1,
    tags=["currency", "ingestion", "moex"],
) as dag:

    get_pairs = PythonOperator(
        task_id="get_pairs",
        python_callable=task_get_pairs,
    )

    fetch_moex = PythonOperator(
        task_id="fetch_moex",
        python_callable=task_fetch_moex,
    )

    # -------------------------------------------------------
    # To add a new source, create a task here:
    #
    # fetch_bestchange = PythonOperator(
    #     task_id="fetch_bestchange",
    #     python_callable=task_fetch_bestchange,
    # )
    # -------------------------------------------------------

    track_job = PythonOperator(
        task_id="track_job",
        python_callable=task_track_job,
    )

    # Pipeline: get_pairs → [all fetchers in parallel] → track_job
    get_pairs >> [fetch_moex] >> track_job
