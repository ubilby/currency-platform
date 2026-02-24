"""
DAG: backfill_moex
==================
Fetches historical exchange rates from MOEX ISS API.

Unlike fetch_rates (which gets current prices), this DAG
fetches historical candle data for a specific date.

Enable catchup=True and set start_date to backfill a range.
Airflow will create one DAG run per day, each fetching that day's data.

Usage:
  # Backfill last 30 days:
  airflow dags backfill backfill_moex \
    --start-date 2026-01-22 --end-date 2026-02-22

  # Or trigger a single run from Airflow UI.
"""
import json
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from airflow import DAG
from airflow.operators.python import PythonOperator

default_args = {
    "owner": "currency-platform",
    "depends_on_past": False,
    "retries": 3,
    "retry_delay": timedelta(minutes=2),
}


# ============================================
# Helpers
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

def task_fetch_history(**context):
    """Fetch historical candle data from MOEX for execution_date.

    MOEX ISS endpoint:
    /engines/currency/markets/selt/boards/CETS/securities/{secid}/candles.json
    Params: from, till, interval (1=1min, 10=10min, 60=1h, 24=1day)

    MOEX returns candle timestamps in Moscow time (UTC+3).
    We convert to UTC before publishing.
    """
    import httpx
    from ingestion_lib import (
        get_pg_connection,
        get_active_pairs,
        map_pair_to_ticker,
        publish_rates,
        moex_ts_to_utc,
        DecimalEncoder,
    )

    # Airflow passes logical_date (the date this run covers)
    execution_date = context["logical_date"]
    date_str = execution_date.strftime("%Y-%m-%d")
    next_day_str = (execution_date + timedelta(days=1)).strftime("%Y-%m-%d")

    print(f"Backfilling MOEX data for {date_str}")

    # Get active pairs
    conn = get_pg_connection(**_pg_kwargs())
    try:
        pairs = get_active_pairs(conn)
    finally:
        conn.close()

    # Map to tickers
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
        print("No tickers to backfill")
        return 0

    # Fetch candles for each ticker
    base_url = os.environ.get("MOEX_BASE_URL", "https://iss.moex.com/iss")
    all_messages = []

    with httpx.Client(base_url=base_url, timeout=30) as client:
        for ticker in tickers:
            path = (
                f"/engines/currency/markets/selt/boards/CETS"
                f"/securities/{ticker['secid']}/candles.json"
            )
            params = {
                "from": date_str,
                "till": next_day_str,
                "interval": 60,  # hourly candles
                "iss.meta": "off",
            }

            resp = client.get(path, params=params)
            resp.raise_for_status()
            data = resp.json()

            columns = data.get("candles", {}).get("columns", [])
            rows = data.get("candles", {}).get("data", [])

            for row in rows:
                row_dict = dict(zip(columns, row))
                close_val = row_dict.get("close")
                if close_val is None:
                    continue

                try:
                    rate = Decimal(str(close_val))
                except (InvalidOperation, TypeError):
                    continue

                # MOEX candle timestamps are also in Moscow time
                raw_ts = row_dict.get("end") or row_dict.get("begin")
                if not raw_ts:
                    continue
                ts = moex_ts_to_utc(str(raw_ts))

                volume = None
                vol_raw = row_dict.get("value")
                if vol_raw is not None:
                    try:
                        volume = Decimal(str(vol_raw))
                    except (InvalidOperation, TypeError):
                        pass

                all_messages.append({
                    "timestamp": ts,
                    "base_currency": ticker["base_currency"],
                    "quote_currency": ticker["quote_currency"],
                    "rate": rate,
                    "volume": volume,
                    "source": "moex",
                    "source_id": ticker["secid"],
                    "is_interpolated": 0,
                })

            print(f"  {ticker['secid']}: {len(rows)} candles for {date_str}")

    if not all_messages:
        print(f"No data for {date_str} (weekend/holiday?)")
        return 0

    # Publish to RabbitMQ (Worker will write to ClickHouse)
    published = publish_rates(messages=all_messages, **_rmq_kwargs())

    context["ti"].xcom_push(key="count", value=published)
    print(f"Backfill {date_str}: {published} records published")
    return published


def task_log_result(**context):
    """Log backfill result to PostgreSQL."""
    from ingestion_lib import get_pg_connection, get_moex_source_id, create_job, complete_job

    count = context["ti"].xcom_pull(task_ids="fetch_history", key="count") or 0
    date_str = context["logical_date"].strftime("%Y-%m-%d")

    conn = get_pg_connection(**_pg_kwargs())
    try:
        source_id = get_moex_source_id(conn)
        job_id = create_job(conn, source_id)
        complete_job(conn, job_id, records=count)
    finally:
        conn.close()

    print(f"Backfill job for {date_str}: {count} records")


# ============================================
# DAG definition
# ============================================

with DAG(
    dag_id="backfill_moex",
    default_args=default_args,
    description="Backfill historical MOEX rates (one run = one day)",
    schedule=None,  # Manual trigger or via backfill command
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=3,
    tags=["currency", "backfill", "moex"],
) as dag:

    fetch_history = PythonOperator(
        task_id="fetch_history",
        python_callable=task_fetch_history,
    )

    log_result = PythonOperator(
        task_id="log_result",
        python_callable=task_log_result,
    )

    fetch_history >> log_result
